from dataclasses import dataclass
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

    @property
    def service(self):
        return MiniAppService(self.session, self.actor)

    async def once(self, payload, action, *, secret=False):
        return await once(self.session, self.actor, self.request.method + ':' + self.request.url.path + ':' + str(self.actor.access_epoch),
                          self.request.headers.get('Idempotency-Key'), payload, action, secret=secret)


async def context(request: Request):
    async with request.app.state.sessions.begin() as session:
        actor, login = await authenticate(session, request.headers.get('Authorization'))
        if request.method != 'GET' or any(word in request.url.path for word in ('excel', 'employees', 'users')):
            await rate_limit(request.app.state.sessions, 'actor:' + digest(str(actor.id)), 60)
        yield Context(session, actor, login, request)
