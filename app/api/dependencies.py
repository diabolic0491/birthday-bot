from dataclasses import dataclass
from functools import cached_property
from fastapi import Request
from app.api.auth import authenticate, rate_limit
from app.api.idempotency import once
from app.api.auth import digest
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
    if request.method != 'GET' or any(word in request.url.path for word in ('excel', 'employees', 'users')):
        # Release preflight connection before the independent durable rate transaction.
        # Never reserve a second pool slot while holding the access advisory lock.
        async with sessions() as preflight:
            actor, _ = await authenticate(preflight, authorization, lock=False)
            rate_key = 'actor:' + digest(str(actor.id))
        await rate_limit(sessions, rate_key, 60)
    async with sessions.begin() as session:
        session.info["audit_source"]="miniapp"
        actor, login = await authenticate(session, authorization)
        request.state.audit_actor=actor.id
        request.state.audit_snapshot=session.info.get("audit_actors",{})
        yield Context(session, actor, login, request)
