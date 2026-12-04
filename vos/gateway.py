"""VOS authentication and per-account ComfyUI workers."""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import signal
import sqlite3
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import aiohttp
from aiohttp import web
from multidict import CIMultiDict
from yarl import URL

import models
import scheduler
from downloads import Downloads
from patch_frontend import DISPATCHER, SCANNER

APP = "com.ictrek.comfyui"
BASE = f"/app/{APP}/"
EDITOR = BASE + "editor/"
COOKIE = "__Secure-vos-comfyui"
VOS = Path(__file__).resolve().parent
ROOT = VOS.parent
WORKER = scheduler.worker_config()
WORKER_SUBJECT = "v-scheduler-worker"
DATA = Path(os.getenv("COMFYUI_DATA_DIR", "/data"))
# A worker runs on a compute node, where the node agent mounts the share at /modelhub-shared.
SHARED = Path(os.getenv("COMFYUI_MODEL_HUB_MOUNT", "/modelhub-shared" if WORKER else "/modelhub"))
PROJECTION = Path(os.getenv("COMFYUI_MODEL_INDEX", "/run/comfyui/models"))
# Only an application instance has a VOS identity service to validate editor sessions against.
USERINFO = "" if WORKER else os.environ["VOS_USERINFO_URL"]
HUB = os.getenv("COMFYUI_MODEL_HUB_URL", "http://v-scheduler-model-hub:6005")
SLOTS = max(1, min(4, int(os.getenv("COMFYUI_MAX_WORKERS", "1"))))
IDLE = 600
STARTUP_TIMEOUT = 180


SCHEDULER_FILE = DATA / "scheduler.json"
SCHEDULER = {"url": "", "token": "", "source": "none", "saved_at": None}


def reload_scheduler_credentials():
    """Saved credentials win, so a token entered in the panel applies immediately."""
    url, token, saved_at, info = "", "", None, None
    try:
        info = SCHEDULER_FILE.stat()
        value = json.loads(SCHEDULER_FILE.read_text())
    except (OSError, ValueError, AttributeError):
        value = {}
    if isinstance(value, dict):
        url = value.get("url") if isinstance(value.get("url"), str) else ""
        token = value.get("token") if isinstance(value.get("token"), str) else ""
        saved_at = info.st_mtime if info and url and token else None
    source = "saved" if url and token else "none"
    if not token:
        url = (os.getenv("COMFYUI_SCHEDULER_URL") or "").rstrip("/")
        token = os.getenv("COMFYUI_SCHEDULER_TOKEN") or ""
        source = "environment" if token else "none"
    SCHEDULER.update(url=url.rstrip("/"), token=token, source=source, saved_at=saved_at)


def save_scheduler_credentials(url, token):
    SCHEDULER_FILE.parent.mkdir(parents=True, exist_ok=True)
    pending = SCHEDULER_FILE.with_name("scheduler.json.tmp")
    pending.unlink(missing_ok=True)
    with os.fdopen(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump({"url": url, "token": token}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(SCHEDULER_FILE)
    reload_scheduler_credentials()
INTERNAL = secrets.token_urlsafe(32)
reload_scheduler_credentials()
STATIC = frozenset({"assets", "locales", "scripts", "extensions", "templates", "docs", "favicon.ico"})
HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                 "te", "trailer", "transfer-encoding", "upgrade"})


def workspace_scope(subject):
    return hashlib.sha256(("comfyui-workspace:" + subject).encode()).hexdigest()[:32]


def cuda_device_groups():
    groups = set()
    for pattern in ("nvmap", "nvidia*", "dri/renderD*"):
        for path in Path("/dev").glob(pattern):
            try:
                node = path.stat()
            except FileNotFoundError:
                continue
            if stat.S_ISCHR(node.st_mode) and node.st_gid and node.st_mode & stat.S_IRGRP:
                groups.add(node.st_gid)
    return sorted(groups)


def shared_model_groups():
    groups = set()
    for path in (SHARED, SHARED / "export"):
        try:
            directory = path.stat()
        except OSError:
            continue
        if stat.S_ISDIR(directory.st_mode) and directory.st_gid and directory.st_mode & stat.S_IXGRP:
            groups.add(directory.st_gid)
    return groups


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


@dataclass
class Worker:
    process: asyncio.subprocess.Process
    port: int
    touched: float
    inflight: int = 0
    sockets: int = 0
    ready: bool = False
    pinned: bool = False


class Gateway:
    def __init__(self):
        self.workers = {}
        self.sessions = {}
        self.lock = asyncio.Lock()
        DATA.mkdir(parents=True, exist_ok=True)
        os.chmod(DATA, 0o711)
        PROJECTION.mkdir(parents=True, exist_ok=True)
        for category in models.CATEGORIES:
            (PROJECTION / category).mkdir(exist_ok=True)
        self.db = sqlite3.connect(DATA / "accounts.sqlite")
        os.chmod(DATA / "accounts.sqlite", 0o600)
        self.db.execute("CREATE TABLE IF NOT EXISTS accounts (uid INTEGER PRIMARY KEY, subject TEXT UNIQUE)")
        self.downloads = Downloads(self.db, HUB, SHARED, PROJECTION)
        self.copied_model_links = {}
        self.weight_preparations = {}
        self.weight_jobs = {}

    async def verify(self, token):
        if not re.fullmatch(r"[A-Za-z0-9_.~+/=-]{1,16384}", token):
            raise web.HTTPUnauthorized()
        jwt = token_payload(token)
        if jwt.get("client_id") != APP or jwt.get("token_type") != "Bearer" or jwt.get("application") == "app":
            raise web.HTTPUnauthorized()
        try:
            async with self.http.get(USERINFO, headers={"Authorization": "Bearer " + token},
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
        login = self.sessions.get(request.cookies.get(COOKIE))
        if login is None:
            raise web.HTTPUnauthorized()
        await self.revalidate(login)
        return login

    async def session(self, request):
        if request.headers.get("Sec-Fetch-Site") != "same-origin":
            raise web.HTTPForbidden()
        key = request.cookies.get(COOKIE)
        previous = self.sessions.get(key)
        if request.method == "DELETE":
            if previous:
                previous.active = False
                self.sessions.pop(key)
            response = web.Response(status=204)
            response.del_cookie(COOKIE, path=BASE)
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
        response.set_cookie(COOKIE, key, secure=True, httponly=True, samesite="Strict", path=BASE)
        return response

    def workspace(self, subject):
        name = hashlib.sha256(subject.encode()).hexdigest()
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO accounts(subject) VALUES (?)", (name,))
            uid = self.db.execute("SELECT uid FROM accounts WHERE subject = ?", (name,)).fetchone()[0] + 20000
        workspace = DATA / name
        if not workspace.exists():
            workspace.mkdir(mode=0o700)
            os.chown(workspace, uid, uid)
        if workspace.is_symlink() or workspace.stat().st_uid != uid:
            raise web.HTTPServiceUnavailable(reason="Workspace ownership mismatch")
        tmp = workspace / "tmp"
        if not tmp.exists():
            tmp.mkdir(mode=0o700)
            os.chown(tmp, uid, uid)
        return workspace, uid

    async def stop(self, worker):
        if worker.process.returncode is not None:
            return
        try:
            os.killpg(worker.process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(worker.process.wait(), timeout=8)
        except TimeoutError:
            os.killpg(worker.process.pid, signal.SIGKILL)
            await worker.process.wait()

    async def idle(self, worker):
        if worker.inflight or worker.sockets or not worker.ready:
            return False
        try:
            async with self.http.get(f"http://127.0.0.1:{worker.port}/queue",
                                     timeout=aiohttp.ClientTimeout(total=3)) as response:
                response.raise_for_status()
                queue = await response.json()
                return not queue["queue_running"] and not queue["queue_pending"]
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError):
            return False

    async def worker(self, login):
        async with self.lock:
            for subject, worker in list(self.workers.items()):
                if worker.process.returncode is not None:
                    self.workers.pop(subject)
            worker = self.workers.get(login.subject)
            if worker is not None:
                worker.touched = time.monotonic()
                worker.inflight += 1
                return worker
            if len(self.workers) >= SLOTS:
                for subject, candidate in sorted(self.workers.items(), key=lambda item: item[1].touched):
                    if await self.idle(candidate):
                        await self.stop(candidate)
                        self.workers.pop(subject)
                        break
                else:
                    raise web.HTTPServiceUnavailable(reason="All ComfyUI workers are busy", headers={"Retry-After": "10"})
            port = next(port for port in range(18300, 18300 + SLOTS)
                        if all(worker.port != port for worker in self.workers.values()))
            workspace, uid = self.workspace(login.subject)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("VOS_", "COMFYUI_"))}
            env.update(HOME=str(workspace), USER=f"comfyui-{uid}", LOGNAME=f"comfyui-{uid}",
                       XDG_CACHE_HOME=str(workspace / ".cache"), TMPDIR=str(workspace / "tmp"),
                       TORCHINDUCTOR_CACHE_DIR=str(workspace / ".cache" / "torchinductor"),
                       VOS_COMFYUI_BUNDLED_NODES=str(VOS / "vendor"),
                       COMFYUI_VOS_SUB=login.subject,
                       COMFYUI_INTERNAL_URL=f"http://127.0.0.1:8188{BASE}",
                       COMFYUI_INTERNAL_TOKEN=INTERNAL,
                       PYTHONDONTWRITEBYTECODE="1")
            device = os.getenv("COMFYUI_DEVICE", "cpu")
            groups = shared_model_groups()
            if device in {"cuda", "l4t"}:
                groups.update(cuda_device_groups())
            flags = ["--cpu"] if device == "cpu" else []
            if device == "l4t":
                flags += ["--disable-dynamic-vram", "--disable-pinned-memory"]
            worker = Worker(await asyncio.create_subprocess_exec(
                sys.executable, str(ROOT / "main.py"), "--listen", "127.0.0.1", "--port", str(port),
                "--base-directory", str(workspace), "--models-directory", str(PROJECTION),
                "--disable-all-custom-nodes", "--whitelist-custom-nodes", "ComfyUI-GGUF",
                "--disable-auto-launch", *flags,
                cwd=workspace, env=env, user=uid, group=uid, extra_groups=sorted(groups), umask=0o077,
                start_new_session=True), port, time.monotonic(), inflight=1)
            self.workers[login.subject] = worker
            return worker

    async def pinned(self):
        """One long-lived ComfyUI process for Scheduler work, kept out of the idle sweep."""
        worker = await self.worker(Login(WORKER_SUBJECT, "", float("inf")))
        worker.pinned = True
        await self.ready(worker)
        return worker

    async def ready(self, worker):
        if worker.ready:
            return
        deadline = time.monotonic() + STARTUP_TIMEOUT
        while worker.process.returncode is None and time.monotonic() < deadline:
            try:
                async with self.http.get(f"http://127.0.0.1:{worker.port}/system_stats",
                                         timeout=aiohttp.ClientTimeout(total=2)) as response:
                    if response.status == 200:
                        worker.ready = True
                        return
            except (aiohttp.ClientError, TimeoutError):
                pass
            await asyncio.sleep(0.5)
        await self.stop(worker)
        raise web.HTTPServiceUnavailable(reason="ComfyUI worker did not start", headers={"Retry-After": "10"})

    async def open_editor(self, request):
        if request.headers.get("Sec-Fetch-Site") != "same-origin":
            raise web.HTTPForbidden()
        login = await self.authenticate(request)
        await self.wait_worker(login)
        return web.json_response({"editor_path": f"{EDITOR}workspace/{workspace_scope(login.subject)}/"},
                                 headers={"Cache-Control": "no-store"})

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

    async def wait_worker(self, login):
        worker = await self.worker(login)
        try:
            await self.ready(worker)
        finally:
            worker.inflight -= 1

    async def proxy(self, request):
        path = request.match_info["path"]
        if not path:
            if request.headers.get("Sec-Fetch-Dest") == "iframe" and COOKIE not in request.cookies:
                raise web.HTTPFound(BASE)
            path = "index.html"
        if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            raise web.HTTPForbidden()
        if request.method not in {"GET", "HEAD"} and COOKIE in request.cookies and "Authorization" not in request.headers:
            if request.headers.get("Sec-Fetch-Site") != "same-origin":
                raise web.HTTPForbidden()
        try:
            login = await self.authenticate(request)
        except web.HTTPUnauthorized:
            if path == "index.html":
                raise web.HTTPFound(BASE)
            raise
        scope = request.match_info.get("scope")
        if ((scope is not None and scope != workspace_scope(login.subject))
                or (scope is None and "Authorization" not in request.headers)):
            if path == "index.html":
                raise web.HTTPFound(BASE)
            raise web.HTTPUnauthorized()
        worker = await self.worker(login)
        try:
            await self.ready(worker)
            prefix = EDITOR if scope is None else f"{EDITOR}workspace/{scope}/"
            raw = request.rel_url.raw_path.removeprefix(prefix)
            if path == "index.html":
                raw = ""
            url = URL(f"http://127.0.0.1:{worker.port}/" + raw, encoded=True).with_query(request.query)
            if request.headers.get("Upgrade", "").lower() == "websocket":
                return await self.websocket(request, url, worker, login)
            return await self.http_proxy(request, url, path, workspace_scope(login.subject))
        finally:
            worker.inflight -= 1
            worker.touched = time.monotonic()

    async def http_proxy(self, request, url, path, scope):
        excluded = HOP | {"host", "authorization", "cookie", "origin", "referer", "accept-encoding",
                          "comfy-user", "forwarded", "content-length"}
        headers = filtered(request.headers, excluded)
        headers["Accept-Encoding"] = "identity"
        body = request.content.iter_chunked(256 * 1024) if request.can_read_body else None
        try:
            async with self.http.request(request.method, url, headers=headers, data=body,
                                         allow_redirects=False) as upstream:
                headers = filtered(upstream.headers, HOP | {"set-cookie"})
                if path == "index.html" and upstream.status == 200 and request.method == "GET":
                    assets = [f"./assets/{filename}" for filename in (DISPATCHER, SCANNER)]
                    import_map = json.dumps({"imports": {asset: asset + "?vos-model-formats" for asset in assets}})
                    page = (await upstream.text()).replace(
                        "<head>", f'<head><script type="importmap">{import_map}</script>'
                        f'<script src="{BASE}storage.js" data-workspace="{scope}"></script>', 1
                    ).replace("</head>", f'<script src="{BASE}bridge.js" defer></script>'
                              f'<script src="{BASE}model-downloads.js"></script>'
                              f'<script src="{BASE}compute.js"></script></head>', 1)
                    headers.popall("Content-Length", None)
                    headers["Cache-Control"] = "no-store"
                    headers["Content-Type"] = "text/html; charset=utf-8"
                    return web.Response(text=page, status=200, headers=headers)
                if path.split("/", 1)[0] not in STATIC or path in {f"assets/{DISPATCHER}", f"assets/{SCANNER}"}:
                    headers["Cache-Control"] = "private, no-store"
                response = web.StreamResponse(status=upstream.status, headers=headers)
                await response.prepare(request)
                async for chunk in upstream.content.iter_chunked(256 * 1024):
                    await response.write(chunk)
                return response
        except aiohttp.ClientError as error:
            raise web.HTTPBadGateway(reason="ComfyUI worker disconnected") from error

    async def websocket(self, request, url, worker, login):
        if request.match_info["path"] not in {"ws", "api/ws"}:
            raise web.HTTPNotFound()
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

            tasks = [asyncio.create_task(coro) for coro in (relay(ws, upstream), relay(upstream, ws), check_login())]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                worker.sockets -= 1
                await ws.close()
            return ws

    async def background(self, app):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=900), auto_decompress=False,
                                         cookie_jar=aiohttp.DummyCookieJar()) as self.http:
            async def maintain():
                while True:
                    if WORKER:
                        await asyncio.to_thread(refresh_worker_weights, self.copied_model_links)
                    else:
                        await self.downloads.refresh(self.http)
                        await reconcile_compute_models(self)
                    async with self.lock:
                        for subject, worker in list(self.workers.items()):
                            if worker.pinned:
                                continue
                            if worker.process.returncode is not None or (
                                time.monotonic() - worker.touched > IDLE and await self.idle(worker)
                            ):
                                await self.stop(worker)
                                self.workers.pop(subject)
                    await asyncio.sleep(30)

            task = asyncio.create_task(maintain())
            yield
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            for job in self.weight_jobs.values():
                job.cancel()
            await asyncio.gather(*self.weight_jobs.values(), return_exceptions=True)
            await asyncio.gather(*(self.stop(worker) for worker in self.workers.values()))
            self.db.close()


def filtered(headers, excluded):
    connection = {part.lower().strip() for value in headers.getall("Connection", []) for part in value.split(",")}
    return CIMultiDict((key, value) for key, value in headers.items() if key.lower() not in excluded | connection)


def static(filename):
    async def serve(request):
        return web.FileResponse(VOS / filename, headers={"Cache-Control": "no-cache"})
    return serve


def app():
    gateway = Gateway()
    app = web.Application(client_max_size=64 * 1024)
    app.cleanup_ctx.append(gateway.background)
    async def health(request):
        return web.json_response({"status": "ok", "version": os.getenv("COMFYUI_VERSION", "dev")})
    app.router.add_get("/health", health)
    app.router.add_get(BASE, static("index.html"))
    app.router.add_get(BASE + "bridge.js", static("bridge.js"))
    app.router.add_get(BASE + "storage.js", static("storage.js"))
    app.router.add_get(BASE + "model-downloads.js", static("model-downloads.js"))
    app.router.add_get(BASE + "model-sources.json", static("model-sources.json"))
    app.router.add_get(BASE + "guide", static("guide.html"))
    async def specification(request):
        return web.FileResponse(ROOT / "openapi.yaml", headers={"Content-Type": "text/yaml; charset=utf-8"})
    app.router.add_get(BASE + "openapi.yaml", specification)
    app.router.add_post(BASE + "session", gateway.session)
    app.router.add_delete(BASE + "session", gateway.session)
    app.router.add_post(BASE + "prepare", gateway.open_editor)
    app.router.add_post(BASE + "model-downloads", gateway.model_downloads)
    app.router.add_post(BASE + "model-downloads/sources", gateway.model_downloads)
    app.router.add_get(BASE + "model-downloads/{batch:[0-9a-f]{32}}", gateway.model_downloads)
    app.router.add_route("*", EDITOR + "workspace/{scope:[0-9a-f]{32}}/{path:.*}", gateway.proxy)
    app.router.add_route("*", EDITOR + "{path:.*}", gateway.proxy)
    add_compute(app, gateway)
    return app


def require_internal(request):
    if not hmac.compare_digest(request.headers.get("Authorization", ""), "Bearer " + INTERNAL):
        raise web.HTTPUnauthorized()


CREDENTIAL_URL = re.compile(r"https?://[^\s/?#]+(?::[0-9]{1,5})?(?:/[^\s?#]*)?")
CREDENTIAL_TOKEN = re.compile(r"[0-9A-Za-z_.~+/-]{32,256}")


def credential_status():
    """What the panel shows; the token itself never leaves the gateway."""
    return {"configured": bool(SCHEDULER["url"]) and len(SCHEDULER["token"]) >= 32,
            "url": SCHEDULER["url"], "source": SCHEDULER["source"],
            "saved_at": SCHEDULER["saved_at"]}


def scheduler_client():
    if not SCHEDULER["url"] or len(SCHEDULER["token"]) < 32:
        raise web.HTTPServiceUnavailable(reason="V-Scheduler credentials are not configured")
    return scheduler.Client(SCHEDULER["url"], SCHEDULER["token"])


def shared_relative(entry):
    """Path of a Model Hub model relative to the shared mount root."""
    path = str(entry.get("access_path") or "")
    if not path.startswith("/data/"):
        raise web.HTTPUnprocessableEntity(reason="model is not published on the shared model hub")
    return path[len("/data/"):].rstrip("/")


async def ready_models(session):
    """Model Hub entries the panel may register on a deployment."""
    async with session.get(HUB + "/api/v1/models?status=ready",
                           timeout=aiohttp.ClientTimeout(total=8)) as response:
        response.raise_for_status()
        models = await response.json()
    return [row for row in models if isinstance(row, dict) and row.get("model_id")]


def worker_repositories():
    registry_path = SHARED / "registry" / "models.json"
    if registry_path.is_file():
        registry = json.loads(registry_path.read_text())
    else:
        registry = {f"{source}://{folder.parent.parent.name}/{folder.parent.name}":
                    {"source": source, "status": "ready"}
                    for source in ("hf", "ms") for folder in (SHARED / "export" / source).glob("*/*/current")}
    for repo, row in registry.items():
        if not re.fullmatch(r"(hf|ms)://[\w.\-]+/[\w.\-]+", repo):
            continue
        source, name = repo.split("://", 1)
        if row.get("source") == source and row.get("status") == "ready":
            yield {**row, "model_id": repo, "access_path": f"/data/export/{source}/{name}/current"}


def refresh_worker_weights(copied):
    try:
        rows = list(worker_repositories())
        models.sync_links(PROJECTION, {**models.catalog_links(rows, SHARED), **copied})
    except (OSError, ValueError, AttributeError):
        logging.getLogger(__name__).debug("Shared ComfyUI model index is unavailable")


async def model_manifest(session, hub_id, *, entry=None, files=None):
    """Scheduler weight manifest for one ready Model Hub model."""
    if entry is None:
        rows = await ready_models(session)
        entry = next((row for row in rows if row.get("model_id") == hub_id), None)
    if entry is None:
        raise web.HTTPNotFound(reason="model is not ready on the model hub")
    if files is not None:
        return scheduler.model_identifier(entry), await asyncio.to_thread(shared_manifest_files, entry, files)
    source = hub_id.split("://", 1)[0]
    async with session.get(HUB + "/api/v1/models/repository-files",
                           params={"source": source, "model_id": hub_id},
                           timeout=aiohttp.ClientTimeout(total=8)) as response:
        response.raise_for_status()
        metadata = await response.json()
    base = shared_relative(entry)
    selected = []
    for row in metadata.get("files") or []:
        path = str(row.get("path") or "")
        digest = str(row.get("sha256") or "").lower()
        if (Path(path).suffix.lower() not in scheduler.WEIGHTS or (files is not None and path not in files)
            or not re.fullmatch(r"[0-9a-f]{64}", digest) or not isinstance(row.get("size"), int)):
            continue
        selected.append({"file_id": f"file_{len(selected)}", "path": Path(path).name,
                      "size_bytes": row["size"], "sha256": digest,
                      "shared_path": f"{base}/{path}"})
        if len(selected) == 32:
            break
    if not selected:
        raise web.HTTPUnprocessableEntity(reason="model has no weight files")
    return scheduler.model_identifier(entry), selected


def shared_manifest_files(entry, files):
    source = (SHARED / shared_relative(entry)).resolve(strict=True)
    if not source.is_relative_to(SHARED.resolve()) or not 1 <= len(files) <= 32:
        raise web.HTTPUnprocessableEntity(reason="invalid shared weight set")
    selected = []
    for index, filename in enumerate(sorted(files)):
        path = source / filename
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(source) or not resolved.is_file():
            raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
        selected.append({"file_id": f"file_{index}", "path": path.name, "size_bytes": resolved.stat().st_size,
                         "sha256": scheduler.source_sha256(source, resolved),
                         "shared_path": path.relative_to(SHARED.resolve()).as_posix()})
    return selected


def worker_manifest(model_id):
    entry = next((row for row in worker_repositories() if scheduler.model_identifier(row) == model_id), None)
    if entry is None:
        raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
    root = (SHARED / shared_relative(entry)).resolve(strict=True)
    links = models.catalog_links([entry], SHARED)
    files = {path.relative_to(root).as_posix() for path in links.values() if path.is_file() and path.is_relative_to(root)}
    return {"source": "shared", "model_id": model_id, "files": shared_manifest_files(entry, files)}


async def compatible_primary_models(gateway, session):
    entries = await ready_models(session)
    aliases = gateway.db.execute("SELECT * FROM model_aliases").fetchall()
    links = await asyncio.to_thread(models.catalog_links, entries, SHARED, aliases)
    visible = set(links.values())
    result = {}
    for entry in entries:
        try:
            root = (SHARED / shared_relative(entry)).resolve(strict=True)
        except (OSError, web.HTTPException):
            continue
        files = {file.relative_to(root).as_posix() for file in visible if file.is_file() and file.is_relative_to(root)}
        if files:
            result[entry["model_id"]] = (entry, files)
    return result


async def copy_manifest(gateway, session, repository):
    entries = await ready_models(session)
    entry = next((row for row in entries if row.get("model_id") == repository), None)
    if entry is None:
        raise web.HTTPNotFound(reason="model is not ready on the primary Model Hub")
    root = (SHARED / shared_relative(entry)).resolve(strict=True)
    aliases = gateway.db.execute("SELECT * FROM model_aliases").fetchall()
    links = await asyncio.to_thread(models.catalog_links, [entry], SHARED, aliases)
    weights = [(relative, file) for relative, file in sorted(links.items()) if file.is_file() and file.is_relative_to(root)]
    if not 1 <= len(weights) <= 32:
        raise web.HTTPUnprocessableEntity(reason="select a repository with one to 32 native weight paths")
    files, paths = [], {}
    for index, (relative, file) in enumerate(weights):
        file_id = f"file_{index}"
        files.append({"file_id": file_id, "path": relative.name, "runtime_path": str(relative),
                       "size_bytes": file.stat().st_size, "sha256": await asyncio.to_thread(scheduler._sha256, file)})
        paths[file_id] = file
    return scheduler.model_identifier(entry), files, paths


async def prepare_copy(gateway, client, deployment, repository, record):
    try:
        async with client.session() as session:
            model_id, files, paths = await copy_manifest(gateway, gateway.http, repository)
            await client.register(session, deployment, model_id, files, paths)
        record["phase"] = "READY"
    except (scheduler.Rejected, web.HTTPException, aiohttp.ClientError, TimeoutError, RuntimeError, OSError, ValueError) as error:
        record.update(phase="FAILED", error_code=getattr(error, "code", "MODEL_COPY_FAILED"))
    finally:
        gateway.weight_jobs.pop(deployment, None)


def compatible_repository_files(metadata):
    choices = set()
    for row in metadata.get("files", []):
        path = Path(str(row.get("path") or ""))
        if path.is_absolute() or ".." in path.parts or path.suffix.lower() not in scheduler.WEIGHTS:
            continue
        if len(path.parts) == 1 and path.suffix.lower() in {".safetensors", ".sft"} or any(
            models.ALIASES.get(part, part) in models.CATEGORIES for part in path.parts[:-1]
        ):
            choices.add(path.as_posix())
    return choices


async def reconcile_compute_models(gateway):
    if not credential_status()["configured"]:
        return
    client = scheduler_client()
    try:
        async with client.session() as session:
            deployed = await client.deployments(session, APP)
            targets = [row for row in deployed if row["state"] == "running" and row.get("endpoint")
                       and not row.get("weight_reconfiguring") and row.get("weight_policy") in {"local", "nfs"}]
            if not targets:
                return
            candidates = await compatible_primary_models(gateway, gateway.http)
            for row in targets:
                path = f"backend-deployments/{row['id']}"
                try:
                    registered = await client.call(session, "GET", f"{path}/models")
                    hub = await client.call(session, "GET", f"{path}/model-hub")
                    mode = row["weight_policy"]
                    if hub.get("state") != "ready" or hub.get("weight_transport") != mode:
                        continue
                    remote = await client.call(session, "GET", f"{path}/model-hub/models") if mode == "local" else {}
                    installed = {item["model_id"]: item for item in remote.get("items", [])}
                    ready = {item["model_id"] for item in registered.get("items", [])}
                    for repo in set(candidates) | set(installed):
                        if not re.fullmatch(r"(hf|ms)://[\w.\-]+/[\w.\-]+", repo):
                            continue
                        source, repo_name = repo.split("://", 1)
                        if repo in candidates:
                            entry, files = candidates[repo]
                        elif mode == "local":
                            entry = {"model_id": repo, "access_path": f"/data/export/{source}/{repo_name}/current"}
                            selected = installed[repo].get("files") or []
                            files = compatible_repository_files({"files": [{"path": file} for file in selected]})
                            if not files:
                                continue
                        else:
                            continue
                        if scheduler.model_identifier(entry) in ready:
                            continue
                        if mode == "local" and not files.issubset(set(installed.get(repo, {}).get("files") or [])):
                            continue
                        try:
                            model_id = scheduler.model_identifier(entry)
                            if mode == "local":
                                manifest = (await client.call(session, "GET", f"{path}/model-hub/models/{model_id}/manifest"))["files"]
                            else:
                                _, manifest = await model_manifest(gateway.http, repo, entry=entry, files=files)
                            await client.register(session, row["id"], model_id, manifest)
                        except (scheduler.Rejected, web.HTTPException, aiohttp.ClientError, TimeoutError, KeyError, OSError):
                            continue
                        break
                except (scheduler.Rejected, aiohttp.ClientError, TimeoutError):
                    continue
    except (scheduler.Rejected, aiohttp.ClientError, TimeoutError, OSError, ValueError):
        logging.getLogger(__name__).debug("Unable to reconcile ComfyUI compute models")


def add_compute(app, gateway):
    """Node-facing placement and job routes, plus the worker contract."""
    if WORKER:
        transfers = scheduler.Transfers(DATA / "weight-transfers", SHARED)

        async def local():
            worker = await gateway.pinned()
            return worker.port, gateway.workspace(WORKER_SUBJECT)[0]

        async def models():
            return transfers.models()

        async def select_weights(transfer_id):
            gateway.copied_model_links = transfers.verified_links(transfer_id)
            await asyncio.to_thread(refresh_worker_weights, gateway.copied_model_links)

        scheduler.install(app, transfers, scheduler.Executions(DATA / "scheduler", local, select_weights),
                          models, os.environ.get(scheduler.CHANNEL_ENV, ""), worker_manifest)
        return

    async def require_admin(request):
        login = await gateway.authenticate(request)
        if not login.admin:
            raise web.HTTPForbidden(reason="VOS administrator required")
        return login

    async def placements(request):
        require_internal(request)
        client = scheduler_client()
        async with client.session() as session:
            return web.json_response(await client.placements(session, APP))

    async def run_job(request):
        require_internal(request)
        body = await request.json()
        placement = body.get("placement") if isinstance(body, dict) else None
        graph = body.get("graph") if isinstance(body, dict) else None
        if not isinstance(placement, dict) or not isinstance(graph, dict):
            raise web.HTTPBadRequest(reason="placement and graph are required")
        client = scheduler_client()
        async with client.session() as session:
            state = await client.run(session, placement, graph, float(body.get("timeout", 900)))
            images = await client.outputs(session, placement["deployment_id"], state)
        return web.json_response({"images": [base64.b64encode(image).decode("ascii") for image in images]})

    async def compute_credential(request):
        await require_admin(request)
        return web.json_response(credential_status())

    async def compute_credential_save(request):
        await require_admin(request)
        body = json.loads(await request.read() or b"{}")
        url = str(body.get("url") or "").strip() if isinstance(body, dict) else ""
        token = str(body.get("token") or "").strip() if isinstance(body, dict) else ""
        if not CREDENTIAL_URL.fullmatch(url) or not CREDENTIAL_TOKEN.fullmatch(token):
            raise web.HTTPUnprocessableEntity(reason="invalid url or token")
        save_scheduler_credentials(url, token)
        return web.json_response(credential_status())

    async def compute_credential_test(request):
        await require_admin(request)
        client = scheduler_client()
        try:
            async with client.session() as session:
                report = await client.diagnose(session, APP)
        except scheduler.Rejected as error:
            return web.json_response({"ok": False, "code": error.code})
        except (aiohttp.ClientError, TimeoutError):
            return web.json_response({"ok": False, "code": "UNREACHABLE"})
        except RuntimeError:
            return web.json_response({"ok": False, "code": "INVALID_RESPONSE"})
        return web.json_response({"ok": report["code"] == "OK", **report})

    async def forwarded(action):
        """Run a control-plane call and keep its business code for the panel."""
        client = scheduler_client()
        try:
            async with client.session() as session:
                return web.json_response(await action(client, session))
        except scheduler.Rejected as error:
            return web.json_response({"code": error.code}, status=error.status)
        except (aiohttp.ClientError, TimeoutError):
            return web.json_response({"code": "UNREACHABLE"}, status=502)
        except (KeyError, ValueError):
            return web.json_response({"code": "INVALID_RESPONSE"}, status=502)

    async def compute_nodes(request):
        await require_admin(request)

        async def action(client, session):
            nodes, deployments = await asyncio.gather(client.nodes(session, APP), client.deployments(session, APP))
            for row in deployments:
                if row["id"] in gateway.weight_preparations:
                    row["downloads"] = [gateway.weight_preparations[row["id"]]]
                if row.get("state") != "running" or row.get("weight_reconfiguring"):
                    continue
                deployment = f"backend-deployments/{row['id']}"
                try:
                    result = await client.call(session, "GET", f"{deployment}/models")
                    row["registered_models"] = [model["model_id"] for model in result.get("items", [])]
                    if row.get("weight_policy") == "local":
                        tasks = await client.call(session, "GET", f"{deployment}/model-hub/downloads")
                        row["downloads"] = tasks.get("items", [])
                except (scheduler.Rejected, ValueError):
                    continue
            return {"nodes": nodes, "deployments": deployments}

        return await forwarded(action)

    async def compute_deploy(request):
        await require_admin(request)
        body = await request.json()

        async def action(client, session):
            nodes = await client.nodes(session, APP)
            node = next((row for row in nodes
                         if (row["kind"], row["id"]) == (body.get("kind"), body.get("node_id"))), None)
            if node is None:
                raise scheduler.Rejected("NODE_NOT_APPROVED", 403)
            return await client.deploy(session, node, secrets.token_hex(16))

        return await forwarded(action)

    async def compute_change(request):
        await require_admin(request)
        deployment = request.match_info["deployment"]
        action = request.match_info["action"]
        if not re.fullmatch(r"[0-9a-f]{32}", deployment) or action not in ("start", "stop"):
            raise web.HTTPBadRequest(reason="invalid deployment or action")
        return await forwarded(lambda client, session: client.change(session, deployment, action))

    async def compute_remove(request):
        await require_admin(request)
        deployment = request.match_info["deployment"]
        if not re.fullmatch(r"[0-9a-f]{32}", deployment):
            raise web.HTTPBadRequest(reason="invalid deployment id")
        return await forwarded(lambda client, session: client.remove(session, deployment))

    async def compute_models(request):
        await require_admin(request)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as hub:
                models = await ready_models(hub)
        except (aiohttp.ClientError, TimeoutError):
            return web.json_response({"code": "MODEL_HUB_UNREACHABLE"}, status=502)
        return web.json_response({"models": sorted(str(row["model_id"]) for row in models)})

    async def compute_register(request):
        await require_admin(request)
        body = await request.json()
        deployment = str(body.get("deployment_id") or "")
        hub_id = str(body.get("model_id") or "")
        if not re.fullmatch(r"[0-9a-f]{32}", deployment) or not hub_id:
            raise web.HTTPBadRequest(reason="deployment_id and model_id are required")
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as hub:
            client = scheduler_client()
            async with client.session() as session:
                try:
                    policy = await client.call(session, "GET", f"backend-deployments/{deployment}/model-hub")
                    if policy.get("configured_transport") == "local":
                        if not re.fullmatch(r"(hf|ms)://[\w.\-]+/[\w.\-]+", hub_id):
                            raise web.HTTPBadRequest(reason="Use a Model Hub repository in the form hf://owner/repo or ms://owner/repo")
                        metadata = await gateway.downloads.catalog(hub, hub_id)
                        selected = compatible_repository_files(metadata)
                        if not selected:
                            raise web.HTTPUnprocessableEntity(reason="No compatible ComfyUI weight files in this repository")
                        result = await client.request_download(session, deployment, hub_id, selected)
                        return web.json_response(result, status=202)
                    if policy.get("configured_transport") in {"ssh", "copy"}:
                        if deployment in gateway.weight_jobs:
                            return web.json_response({"code": "BACKEND_TRANSFER_BUSY"}, status=409)
                        record = {"model_id": hub_id, "phase": "COPYING"}
                        gateway.weight_preparations[deployment] = record
                        gateway.weight_jobs[deployment] = asyncio.create_task(
                            prepare_copy(gateway, client, deployment, hub_id, record)
                        )
                        return web.json_response(record, status=202)
                except scheduler.Rejected as error:
                    return web.json_response({"code": error.code}, status=error.status)
            model_id, files = await model_manifest(hub, hub_id)
        return await forwarded(
            lambda client, session: client.register(session, deployment, model_id, files))

    app.router.add_get(BASE + "compute/placements", placements)
    app.router.add_post(BASE + "compute/jobs", run_job)
    app.router.add_get(BASE + "compute.js", static("compute.js"))
    app.router.add_get(BASE + "compute/credential", compute_credential)
    app.router.add_put(BASE + "compute/credential", compute_credential_save)
    app.router.add_post(BASE + "compute/credential/test", compute_credential_test)
    app.router.add_get(BASE + "compute/nodes", compute_nodes)
    app.router.add_post(BASE + "compute/deployments", compute_deploy)
    app.router.add_delete(BASE + "compute/deployments/{deployment}", compute_remove)
    app.router.add_post(BASE + "compute/deployments/{deployment}/{action}", compute_change)
    app.router.add_get(BASE + "compute/models", compute_models)
    app.router.add_post(BASE + "compute/models", compute_register)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(app(), port=8188, access_log=None)
