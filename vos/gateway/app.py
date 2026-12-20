"""Gateway application assembly and route wiring."""
import asyncio
import os
import sqlite3
from aiohttp import web

from . import config as cfg
from .auth import AuthMixin
from .compute import add_compute
from .http import remote_compute_asset, static
from .proxy import ProxyMixin
from .routes import RoutesMixin
from .workers import WorkerMixin
from .workspace import WorkspaceMixin
from .. import models
from ..downloads import Downloads


class Gateway(AuthMixin, WorkspaceMixin, WorkerMixin, ProxyMixin, RoutesMixin):
    def __init__(self):
        self.workers = {}
        self.sessions = {}
        self.origins = {}
        self.lock = asyncio.Lock()
        cfg.DATA.mkdir(parents=True, exist_ok=True)
        os.chmod(cfg.DATA, 0o711)
        cfg.PROJECTION.mkdir(parents=True, exist_ok=True)
        for category in models.CATEGORIES:
            (cfg.PROJECTION / category).mkdir(exist_ok=True)
        self.db = sqlite3.connect(cfg.DATA / "accounts.sqlite")
        os.chmod(cfg.DATA / "accounts.sqlite", 0o600)
        self.db.execute("CREATE TABLE IF NOT EXISTS accounts (uid INTEGER PRIMARY KEY, subject TEXT UNIQUE)")
        self.downloads = Downloads(self.db, cfg.HUB, cfg.SHARED, cfg.PROJECTION)
        self.copied_model_links = {}


def app():
    gateway = Gateway()
    application = web.Application(client_max_size=64 * 1024)
    application.cleanup_ctx.append(gateway.background)

    async def health(request):
        return web.json_response({"status": "ok", "version": os.getenv("COMFYUI_VERSION", "dev")})

    application.router.add_get("/health", health)
    application.router.add_get(cfg.BASE, static("index.html"))
    application.router.add_get(cfg.BASE + "bridge.js", static("bridge.js"))
    application.router.add_get(cfg.BASE + "storage.js", static("storage.js"))
    application.router.add_get(cfg.BASE + "model-downloads.js", static("model-downloads.js"))
    application.router.add_get(cfg.BASE + "image-studio-models.js", static("image-studio-models.js"))
    application.router.add_get(cfg.BASE + "model-sources.json", static("model-sources.json"))
    application.router.add_get(cfg.BASE + "guide", static("guide.html"))
    application.router.add_get(cfg.BASE + "remote-compute/{path:.+}", remote_compute_asset)

    async def specification(request):
        return web.FileResponse(cfg.ROOT / "openapi.yaml", headers={"Content-Type": "text/yaml; charset=utf-8"})

    application.router.add_get(cfg.BASE + "openapi.yaml", specification)
    application.router.add_post(cfg.BASE + "session", gateway.session)
    application.router.add_delete(cfg.BASE + "session", gateway.session)
    application.router.add_post(cfg.BASE + "prepare", gateway.open_editor)
    application.router.add_post(cfg.BASE + "model-downloads", gateway.model_downloads)
    application.router.add_post(cfg.BASE + "model-downloads/sources", gateway.model_downloads)
    application.router.add_get(cfg.BASE + "model-downloads/{batch:[0-9a-f]{32}}", gateway.model_downloads)
    application.router.add_get(cfg.BASE + "image-studio/models", gateway.image_studio_models)
    application.router.add_post(cfg.BASE + "image-studio/models/{key}/pull", gateway.image_studio_pull)
    application.router.add_route("*", cfg.EDITOR + "workspace/{scope:[0-9a-f]{32}}/{path:.*}", gateway.proxy)
    application.router.add_route("*", cfg.EDITOR + "{path:.*}", gateway.proxy)
    add_compute(application, gateway)
    return application
