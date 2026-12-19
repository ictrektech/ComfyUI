"""Model download and Image Studio gateway routes."""
import re
from urllib.parse import quote

import aiohttp
from aiohttp import web

from . import config as cfg
from .model_index import image_studio_model_list
from .workspace import workspace_scope


class RoutesMixin:
    async def model_downloads(self, request):
        site = request.headers.get("Sec-Fetch-Site")
        if site not in (None, "same-origin") or (
            site is None and not request.headers.get("Authorization", "").startswith("Bearer ")
        ):
            raise web.HTTPForbidden()
        owner = workspace_scope((await self.authenticate(request)).subject)
        if request.path.endswith("/sources"):
            return await self.downloads.choices(request, self.http)
        if request.method == "POST":
            return await self.downloads.start(request, owner, self.http)
        return await self.downloads.status(request, owner, self.http)

    async def image_studio_login(self, request):
        site = request.headers.get("Sec-Fetch-Site")
        if site not in (None, "same-origin") or (
            site is None and not request.headers.get("Authorization", "").startswith("Bearer ")
        ):
            raise web.HTTPForbidden()
        return await self.authenticate(request)

    async def image_studio_models(self, request):
        login = await self.image_studio_login(request)
        rows = await self.fetch_image_studio_models(login.subject)
        return web.json_response(image_studio_model_list(rows))

    async def fetch_image_studio_models(self, subject):
        headers = {"Accept": "application/json"}
        try:
            subject.encode("latin-1")
            headers["X-Vos-Sub"] = subject
        except UnicodeEncodeError:
            headers["X-Vos-Sub"] = quote(subject, safe="")
        try:
            async with self.http.get(cfg.IMAGE_STUDIO + "/api/v1/models", headers=headers, allow_redirects=False,
                                     timeout=aiohttp.ClientTimeout(total=20)) as response:
                if response.status >= 400:
                    raise web.HTTPBadGateway(reason="Image Studio rejected the model list request")
                rows = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise web.HTTPServiceUnavailable(reason="Image Studio is unavailable") from error
        if not isinstance(rows, list):
            raise web.HTTPBadGateway(reason="Image Studio returned an invalid model list")
        return rows

    async def image_studio_pull(self, request):
        login = await self.image_studio_login(request)
        key = request.match_info["key"]
        variant = request.query.get("variant", "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", key) or (
                variant and not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", variant)):
            raise web.HTTPBadRequest(reason="invalid model key or variant")
        rows = await self.fetch_image_studio_models(login.subject)
        model = next((row for row in rows if isinstance(row, dict) and row.get("key") == key), None)
        if model is None:
            raise web.HTTPNotFound(reason="model not found")
        name = model.get("name") or key
        if variant:
            model = next((row for row in model.get("variants") or []
                          if isinstance(row, dict) and row.get("id") == variant), None)
            if model is None:
                raise web.HTTPNotFound(reason="model variant not found")
        if model.get("source") == "v-router":
            raise web.HTTPConflict(reason="model is served by V-Router")
        sources = [row for row in model.get("sources") or [] if isinstance(row, dict)
                   and isinstance(row.get("source"), str) and isinstance(row.get("model_id"), str)]
        if not sources:
            raise web.HTTPConflict(reason="model has no download source")
        submitted = []
        for spec in sources:
            payload = {"source": spec["source"], "model_id": spec["model_id"],
                       "name": name, "force": False, "files": spec.get("files")}
            try:
                async with self.http.post(cfg.HUB + "/api/v1/models/pull", json=payload, allow_redirects=False,
                                          timeout=aiohttp.ClientTimeout(total=30)) as response:
                    if response.status == 409:
                        submitted.append({"status": "active", "model_id": spec["model_id"]})
                        continue
                    if response.status >= 400:
                        raise web.HTTPBadGateway(reason="V-Scheduler rejected the model download")
                    body = await response.json()
            except (aiohttp.ClientError, TimeoutError, ValueError) as error:
                raise web.HTTPServiceUnavailable(reason="V-Scheduler model hub is unavailable") from error
            submitted.append({"status": "submitted", "model_id": spec["model_id"], "task": body})
        return web.json_response({"status": "submitted", "key": key, "variant": variant, "sources": submitted})
