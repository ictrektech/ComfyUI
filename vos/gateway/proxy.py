"""Reverse proxy from the VOS editor to a per-account ComfyUI worker."""
import asyncio
import json
import time

import aiohttp
from aiohttp import web
from yarl import URL

from ..patch_frontend import DISPATCHER, SCANNER
from . import config as cfg
from .http import filtered
from .workspace import workspace_scope


class ProxyMixin:
    async def proxy(self, request):
        path = request.match_info["path"]
        if not path:
            if request.headers.get("Sec-Fetch-Dest") == "iframe" and cfg.COOKIE not in request.cookies:
                raise web.HTTPFound(cfg.BASE)
            path = "index.html"
        if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            raise web.HTTPForbidden()
        if request.method not in {"GET", "HEAD"} and cfg.COOKIE in request.cookies and "Authorization" not in request.headers:
            if request.headers.get("Sec-Fetch-Site") != "same-origin":
                raise web.HTTPForbidden()
        scope = request.match_info.get("scope")
        login = None
        if scope is not None and path in cfg.CALLBACK_PATHS:
            login = self.distributed_callback(scope)
        if login is None:
            try:
                login = await self.authenticate(request)
            except web.HTTPUnauthorized:
                if path == "index.html":
                    raise web.HTTPFound(cfg.BASE)
                raise
        if ((scope is not None and scope != workspace_scope(login.subject))
                or (scope is None and "Authorization" not in request.headers)):
            if path == "index.html":
                raise web.HTTPFound(cfg.BASE)
            raise web.HTTPUnauthorized()
        worker = await self.worker(login)
        try:
            await self.ready(worker)
            prefix = cfg.EDITOR if scope is None else f"{cfg.EDITOR}workspace/{scope}/"
            raw = request.rel_url.raw_path.removeprefix(prefix)
            if path == "index.html":
                raw = ""
            url = URL(f"http://127.0.0.1:{worker.port}/" + raw, encoded=True).with_query(request.query)
            if request.headers.get("Upgrade", "").lower() == "websocket":
                if request.match_info["path"] not in {"ws", "api/ws"}:
                    raise web.HTTPNotFound()
                return await self.websocket(request, url, worker, login)
            return await self.http_proxy(request, url, path, workspace_scope(login.subject))
        finally:
            worker.inflight -= 1
            worker.touched = time.monotonic()

    async def http_proxy(self, request, url, path, scope):
        excluded = cfg.HOP | {"host", "authorization", "cookie", "origin", "referer", "accept-encoding",
                          "comfy-user", "forwarded", "content-length"}
        headers = filtered(request.headers, excluded)
        headers["Accept-Encoding"] = "identity"
        body = request.content.iter_chunked(256 * 1024) if request.can_read_body else None
        try:
            async with self.http.request(request.method, url, headers=headers, data=body,
                                         allow_redirects=False) as upstream:
                headers = filtered(upstream.headers, cfg.HOP | {"set-cookie"})
                if path == "index.html" and upstream.status == 200 and request.method == "GET":
                    assets = [f"./assets/{filename}" for filename in (DISPATCHER, SCANNER)]
                    import_map = json.dumps({"imports": {asset: asset + "?vos-model-formats" for asset in assets}})
                    page = (await upstream.text()).replace(
                        "<head>", f'<head><script type="importmap">{import_map}</script>'
                        f'<script src="{cfg.BASE}storage.js" data-workspace="{scope}"></script>', 1
                    ).replace("</head>", f'<script src="{cfg.BASE}bridge.js" defer></script>'
                              f'<script src="{cfg.BASE}model-downloads.js"></script>'
                              f'<script src="{cfg.BASE}image-studio-models.js"></script>'
                              f'<script type="module" src="{cfg.BASE}remote-compute/entry.js"></script></head>', 1)
                    headers.popall("Content-Length", None)
                    headers["Cache-Control"] = "no-store"
                    headers["Content-Type"] = "text/html; charset=utf-8"
                    return web.Response(text=page, status=200, headers=headers)
                if path.split("/", 1)[0] not in cfg.STATIC or path in {f"assets/{DISPATCHER}", f"assets/{SCANNER}"}:
                    headers["Cache-Control"] = "private, no-store"
                response = web.StreamResponse(status=upstream.status, headers=headers)
                await response.prepare(request)
                async for chunk in upstream.content.iter_chunked(256 * 1024):
                    await response.write(chunk)
                return response
        except aiohttp.ClientError as error:
            raise web.HTTPBadGateway(reason="ComfyUI worker disconnected") from error

    async def websocket(self, request, url, worker, login=None):
        async with self.http.ws_connect(url, max_msg_size=64 * 1024**2, heartbeat=30) as upstream:
            ws = web.WebSocketResponse(heartbeat=30, max_msg_size=64 * 1024**2)
            await ws.prepare(request)
            worker.sockets += 1

            async def relay(source, target):
                async for message in source:
                    if message.type == aiohttp.WSMsgType.TEXT:
                        await target.send_str(message.data)
                    if message.type == aiohttp.WSMsgType.BINARY:
                        await target.send_bytes(message.data)

            async def check_login():
                while True:
                    await asyncio.sleep(15)
                    await self.revalidate(login)

            coros = [relay(ws, upstream), relay(upstream, ws)]
            if login is not None:
                coros.append(check_login())
            tasks = [asyncio.create_task(coro) for coro in coros]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                worker.sockets -= 1
                await ws.close()
            return ws
