"""VOS authentication, browser sessions, and editor opening."""
import asyncio
import base64
import json
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from . import config as cfg
from .workspace import workspace_scope


def token_payload(token):
    try:
        payload = token.split(".")[1]
        value = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return value if isinstance(value, dict) else {}
    except (ValueError, IndexError):
        return {}


@dataclass
class Login:
    subject: str
    token: str
    recheck: float
    active: bool = True
    admin: bool = False


class AuthMixin:
    async def verify(self, token):
        if not re.fullmatch(r"[A-Za-z0-9_.~+/=-]{1,16384}", token):
            raise web.HTTPUnauthorized()
        jwt = token_payload(token)
        if jwt.get("client_id") != cfg.APP or jwt.get("token_type") != "Bearer" or jwt.get("application") == "app":
            raise web.HTTPUnauthorized()
        try:
            async with self.http.get(cfg.USERINFO, headers={"Authorization": "Bearer " + token},
                                     allow_redirects=False, timeout=aiohttp.ClientTimeout(total=5)) as response:
                if response.status in (400, 401, 403):
                    raise web.HTTPUnauthorized()
                response.raise_for_status()
                claims = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise web.HTTPServiceUnavailable(reason="VOS account service unavailable") from error
        subject = claims.get("sub") if isinstance(claims, dict) else None
        if not isinstance(subject, str) or not subject.strip() or len(subject) > 512 or claims.get("enable") != 1:
            raise web.HTTPUnauthorized()
        return subject, (claims.get("data") or claims).get("role_code") == "system_admin"

    async def revalidate(self, login):
        if not login.active:
            raise web.HTTPUnauthorized()
        if login.recheck <= time.monotonic():
            try:
                subject, admin = await self.verify(login.token)
            except web.HTTPUnauthorized:
                login.active = False
                raise
            if subject != login.subject:
                login.active = False
                raise web.HTTPUnauthorized()
            login.admin = admin
            login.recheck = time.monotonic() + 30

    async def authenticate(self, request):
        authorization = request.headers.get("Authorization", "")
        if authorization.startswith("Bearer "):
            token = authorization[7:]
            subject, admin = await self.verify(token)
            return Login(subject, token, time.monotonic() + 30, admin=admin)
        login = self.sessions.get(request.cookies.get(cfg.COOKIE))
        if login is None:
            raise web.HTTPUnauthorized()
        await self.revalidate(login)
        return login

    async def session(self, request):
        if request.headers.get("Sec-Fetch-Site") != "same-origin":
            raise web.HTTPForbidden()
        key = request.cookies.get(cfg.COOKIE)
        previous = self.sessions.get(key)
        if request.method == "DELETE":
            if previous:
                previous.active = False
                self.sessions.pop(key)
            response = web.Response(status=204)
            response.del_cookie(cfg.COOKIE, path=cfg.BASE)
            return response
        authorization = request.headers.get("Authorization", "")
        if not authorization.startswith("Bearer "):
            raise web.HTTPUnauthorized()
        token = authorization[7:]
        subject, admin = await self.verify(token)
        changed = previous is not None and previous.subject != subject
        if previous and previous.active and not changed:
            previous.token, previous.recheck = token, time.monotonic() + 30
            previous.admin = admin
        else:
            if previous:
                previous.active = False
                self.sessions.pop(key, None)
            for stale_key, login in list(self.sessions.items()):
                if not login.active or login.recheck + 3600 < time.monotonic():
                    login.active = False
                    self.sessions.pop(stale_key)
            key = secrets.token_urlsafe(32)
            self.sessions[key] = Login(subject, token, time.monotonic() + 30, admin=admin)
        response = web.json_response({"account_changed": changed}, headers={"Cache-Control": "no-store"})
        response.set_cookie(cfg.COOKIE, key, secure=True, httponly=True, samesite="Strict", path=cfg.BASE)
        return response
    async def open_editor(self, request):
        if request.headers.get("Sec-Fetch-Site") != "same-origin":
            raise web.HTTPForbidden()
        login = await self.authenticate(request)
        self.origins[login.subject] = self.master_origin(request)
        await self.wait_worker(login)
        task = asyncio.create_task(self.distributed_workers(login.subject))
        cfg.BACKGROUND.add(task)
        task.add_done_callback(cfg.BACKGROUND.discard)
        return web.json_response({"editor_path": f"{cfg.EDITOR}workspace/{workspace_scope(login.subject)}/"},
                                 headers={"Cache-Control": "no-store"})

    @staticmethod
    def master_origin(request):
        """The address a compute node calls back on: the platform's internal gateway over plain HTTP.

        The public entrypoint uses a self-signed certificate, which an aiohttp client cannot verify.
        The port comes from the platform's own gateway URL; 1182 is the documented default.
        """
        forwarded = request.headers.get("X-Forwarded-Host") or request.host
        port = urlsplit(cfg.USERINFO).port or 1182
        return f"http://{forwarded.rsplit(':', 1)[0]}:{port}{cfg.BASE}".rstrip("/")

    def distributed_callback(self, scope):
        """Resolve a ComfyUI-Distributed result post from its workspace scope; the unguessable scope replaces the session."""
        return next((Login(subject, "", float("inf")) for subject in self.workers
                     if workspace_scope(subject) == scope), None)
