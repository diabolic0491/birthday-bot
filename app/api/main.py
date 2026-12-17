import hashlib
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.api.auth import rate_limit
from app.api.errors import ApiError
from app.services.versions import VersionConflict
from app.config import Settings
from app.db import SCHEMA_REVISION, create_database
from app.excel import ExcelError, ExcelExportLimit
from app.services.access import AccessDenied, InvalidAction, InvalidInvitation


def error(status, code, message, fields=None):
    return JSONResponse(status_code=status, content={'code': code, 'message': message, 'field_errors': fields or {}})


def create_app(settings=None, sessions=None):
    settings = settings or Settings()
    engine = None
    if sessions is None:
        engine, sessions = create_database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app):
        yield
        if engine:
            await engine.dispose()

    app = FastAPI(title='BirthdAI', version='1', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings, app.state.sessions = settings, sessions

    from app.api.proxy import client_ip
    proxy_secret = settings.birthdai_proxy_secret.get_secret_value()

    @app.middleware('http')
    async def boundary(request, call_next):
        try:
            if request.url.path.startswith('/api/'):
                if not settings.miniapp_enabled:
                    raise ApiError(503, 'disabled', 'Приложение пока недоступно. Открой чат бота.')
                origin = request.headers.get('Origin')
                parsed = urlsplit(settings.miniapp_url)
                allowed = f'{parsed.scheme}://{parsed.netloc}'
                if origin and origin != allowed:
                    raise ApiError(403, 'origin_denied', 'Открой приложение из Telegram.')
                if request.url.query and any(k in request.query_params for k in ('initData', 'init_data', 'token', 'access_token')):
                    raise ApiError(400, 'invalid', 'Открой приложение заново.')
                limit = 2*1024*1024 + 65536 if '/excel/import' in request.url.path else 32768
                body = bytearray()
                async for part in request.stream():
                    body.extend(part)
                    if len(body) > limit:
                        raise ApiError(413, 'too_large', 'Файл или запрос слишком большой.')
                request._body = bytes(body)
                if request.url.path == '/api/v1/auth/telegram':
                    ip = client_ip(request, proxy_secret)
                    key = hashlib.sha256((settings.bot_token.get_secret_value() + ip).encode()).hexdigest()
                    await rate_limit(sessions, 'ip:' + key, 120)
            response = await call_next(request)
        except ApiError as exc:
            response = error(exc.status, exc.code, exc.message, exc.fields)
        except Exception:
            logging.getLogger(__name__).error('API request failed')  # Never traceback/body/credentials.
            response = error(503, 'unavailable', 'Не удалось выполнить запрос. Попробуй позже.')
        if request.url.path.startswith('/api/') and response.status_code in {401,403,429}:
            # Separate transaction after rollback; only verified identity and fixed reason.
            # Bound noisy denial samples without persisting payloads or credentials.
            try:
                from app.audit import record
                from app.api.auth import digest
                await rate_limit(sessions,'security:'+digest(client_ip(request, proxy_secret)),8)
                async with sessions.begin() as audit_session:
                    audit_session.info['audit_source']='miniapp'
                    audit_session.info['audit_actors']=getattr(request.state,'audit_snapshot',{})
                    record(audit_session,getattr(request.state,'audit_actor',None),'security','api',
                        {401:'session_denied',403:'access_denied',429:'rate_denied'}[response.status_code],result='denied')
            except Exception:
                pass # No sensitive exception/log output and no failure of the original response.
        response.headers.update({'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
                                 'X-Content-Type-Options': 'nosniff'})
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(exc.status_code, 'unavailable_resource', 'Действие или запись недоступны.')

    @app.exception_handler(ApiError)
    async def api_error(request, exc):
        return error(exc.status, exc.code, exc.message, exc.fields)

    @app.exception_handler(VersionConflict)
    async def version_conflict(request, exc):
        return error(409, 'conflict', 'Данные изменились. Обнови экран и проверь изменения.')

    @app.exception_handler(AccessDenied)
    async def denied(request, exc):
        return error(403, 'unavailable_resource', 'Действие или запись недоступны.')

    @app.exception_handler(ExcelExportLimit)
    async def export_limit(request, exc):
        return error(400, 'compatible_export_limit', 'Сузь фильтры: файл для импорта должен содержать не более 1000 строк, 2 МБ и 10 МБ после распаковки.')

    @app.exception_handler(InvalidAction)
    @app.exception_handler(InvalidInvitation)
    @app.exception_handler(ExcelError)
    async def invalid(request, exc):
        return error(400, 'invalid', 'Проверь данные и актуальность действия.')

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        fields = {str(e['loc'][-1]): 'Проверь значение.' for e in exc.errors() if e['loc']}
        return error(422, 'validation', 'Проверь введённые данные.', fields)

    @app.get('/health/live')
    async def live():
        return {'status': 'ok'}

    @app.get('/health/ready')
    async def ready():
        try:
            async with sessions() as session:
                if await session.scalar(text('SELECT version_num FROM alembic_version')) != SCHEMA_REVISION:
                    raise ValueError
            return {'status': 'ok'}
        except Exception:
            return error(503, 'not_ready', 'Сервис запускается.')

    from app.api.routers import router
    app.include_router(router, prefix='/api/v1')
    return app


def application():
    return create_app()
