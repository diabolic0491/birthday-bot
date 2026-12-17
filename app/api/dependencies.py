import asyncio
import hashlib
from dataclasses import dataclass
from functools import cached_property
from fastapi import Request
from sqlalchemy import text
from app.api.auth import authenticate, rate_limit
from app.api.idempotency import once
from app.api.auth import digest
from app.api.errors import ApiError
from app.excel import MAX_BYTES, read_employees
from app.models import Role
from app.services.access import AccessDenied
from starlette.datastructures import UploadFile
from app.services.miniapp import MiniAppService


@dataclass
class Context:
    session: object
    actor: object
    login: object
    request: Request

    @cached_property
    def service(self):
        return MiniAppService(self.session, self.actor)

    async def once(self, payload, action, *, secret=False):
        return await once(self.session, self.actor, self.request.method + ':' + self.request.url.path + ':' + str(self.actor.access_epoch),
                          self.request.headers.get('Idempotency-Key'), payload, action, secret=secret)


async def context(request: Request):
    sessions = request.app.state.sessions
    authorization = request.headers.get('Authorization')
    path = request.url.path
    preview = path == '/api/v1/staff/excel/import/preview' and request.method == 'POST'
    export = path.startswith('/api/v1/admin/excel/export/') and request.method == 'GET'
    if request.method != 'GET' or any(word in request.url.path for word in ('excel', 'employees', 'users')):
        # Release preflight connection before the independent durable rate transaction.
        # Never reserve a second pool slot while holding the access advisory lock.
        async with sessions() as preflight:
            actor, _ = await authenticate(preflight, authorization, lock=False)
            if preview and actor.role not in {Role.ADMIN, Role.MANAGER}:
                raise AccessDenied
            rate_key = 'actor:' + digest(str(actor.id))
        await rate_limit(sessions, rate_key, 60)
    if preview:
        # FastAPI caches the parsed multipart form. No SQL connection or access lock
        # is held while decoding the workbook. The write phase authenticates again.
        form = await request.form()
        file, mode = form.get('file'), form.get('mode', 'create')
        if not isinstance(file, UploadFile) or not (file.filename or '').lower().endswith('.xlsx'):
            raise ApiError(400, 'file_type', 'Выбери файл .xlsx.')
        content = await file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ApiError(413, 'too_large', 'Файл больше 2 МБ.')
        request.state.workbook_digest = hashlib.sha256(content).hexdigest()
        request.state.workbook_rows = await asyncio.to_thread(read_employees, content, mode=mode, review=True)
    async with sessions.begin() as session:
        await session.execute(text("SET LOCAL lock_timeout = '3s'"))
        session.info["audit_source"]="miniapp"
        actor, login = await authenticate(session, authorization, lock=not export)
        request.state.audit_actor=actor.id
        request.state.audit_snapshot=session.info.get("audit_actors",{})
        yield Context(session, actor, login, request)
