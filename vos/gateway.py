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
import shutil
import signal
import sqlite3
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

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
IMAGE_STUDIO = (os.getenv("IMAGE_STUDIO_API_URL") or "http://image-studio-backend:5000").rstrip("/")
SLOTS = max(1, min(4, int(os.getenv("COMFYUI_MAX_WORKERS", "1"))))
# Vendored packs that load even though custom nodes are disabled. A true value means the pack writes
# next to its code, so each user gets a writable copy instead of a link into the read-only image.
PACKS = {"ComfyUI-GGUF": False, "ComfyUI-Distributed": True}
# A worker posts its results and heartbeats to these paths; the scope in the URL stands in for the session.
CALLBACK_PATHS = ("distributed/job_complete", "distributed/heartbeat")
# Deployments the gateway adds to the distributed pack's worker list, so nobody types a node address.
MANAGED_WORKER = "vsp-"
COMPUTE_UPLOADS = DATA / "compute-uploads"
MAX_COMPUTE_UPLOAD = 512 * 1024 * 1024
MAX_COMPUTE_UPLOAD_CHUNK = 1024 * 1024
MAX_COMPUTE_JSON = 2 * 1024 * 1024
COMPUTE_UPLOAD_TTL = 3600
IDLE = 600
STARTUP_TIMEOUT = 180
# asyncio keeps only a weak reference to a task, so a fire-and-forget sync must be held here.
BACKGROUND = set()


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


def distributed_config(workspace):
    return workspace / "custom_nodes" / "ComfyUI-Distributed" / "gpu_config.json"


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


def shared_model_gid():
    """Group the model reader must run in; NFSv4 does not grant supplementary groups."""
    try:
        directory = SHARED.stat()
    except OSError:
        return None
    return directory.st_gid or None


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
        self.origins = {}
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

    def bundled_nodes(self, workspace, uid, origin, subject):
        """Custom-node directory for one ComfyUI process: read-only packs are linked, stateful ones are copied."""
        nodes = workspace / "custom_nodes"
        if not nodes.exists():
            nodes.mkdir(mode=0o700)
            os.chown(nodes, uid, uid)
        for source in (VOS / "vendor").iterdir():
            target = nodes / source.name
            if not PACKS.get(source.name):
                if not target.exists():
                    target.symlink_to(source)
                continue
            stamp_file = nodes / f".{source.name}.stamp"
            stamp = str(max(path.stat().st_mtime_ns for path in (source, *source.rglob("*"))))
            # The pack writes gpu_config.json inside its own directory, so the copy's mtime is no stamp.
            if target.is_dir() and stamp_file.exists() and stamp_file.read_text() == stamp:
                continue
            config = target / "gpu_config.json"
            saved = config.read_bytes() if config.is_file() else None
            if target.is_symlink():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)
            shutil.copytree(source, target)
            for path in [target, *target.rglob("*")]:
                os.chown(path, uid, uid)
            if saved is not None:
                config.write_bytes(saved)
                os.chmod(config, 0o600)
                os.chown(config, uid, uid)
            stamp_file.write_text(stamp)
            os.chown(stamp_file, uid, uid)
        # ComfyUI-Distributed posts worker results here, so the compute node must be able to reach it.
        config = distributed_config(workspace)
        if origin and config.parent.is_dir():
            settings = json.loads(config.read_text()) if config.exists() else {}
            settings.setdefault("master", {})["host"] = f"{origin}/editor/workspace/{workspace_scope(subject)}"
            config.write_text(json.dumps(settings, indent=2))
            os.chmod(config, 0o600)
            os.chown(config, uid, uid)
        return nodes

    async def distributed_workers(self, subject):
        """Point the pack's worker list at this application's running deployments.

        The pack rewrites the whole file on every save, so this runs on each editor open and panel
        refresh to put the entries back. A worker keeps its own enabled flag, and a deployment that
        is gone loses its entry. Best effort: the editor works without it.
        """
        try:
            workspace, uid = self.workspace(subject)
            config = distributed_config(workspace)
            if not config.is_file():
                return
            client = scheduler_client()
            async with client.session() as session:
                rows = await client.placements(session, APP)
            settings = json.loads(config.read_text())
            known = {worker.get("id"): worker for worker in settings.get("workers") or [] if isinstance(worker, dict)}
            workers = [worker for worker_id, worker in known.items()
                       if not str(worker_id or "").startswith(MANAGED_WORKER)]
            typed = {(worker.get("host"), worker.get("port")) for worker in workers}
            for row in rows:
                address = urlsplit(row["endpoint"])
                if not address.hostname or not address.port or (address.hostname, address.port) in typed:
                    continue
                worker_id = MANAGED_WORKER + row["deployment_id"]
                workers.append({"id": worker_id, "name": row["node_name"], "host": address.hostname,
                                "port": address.port, "cuda_device": 0,
                                "enabled": (known.get(worker_id) or {}).get("enabled", True),
                                "extra_args": "", "type": "remote"})
            if workers == settings.get("workers"):
                return
            settings["workers"] = workers
            pending = config.with_name(config.name + ".tmp")
            pending.write_text(json.dumps(settings, indent=2))
            os.chmod(pending, 0o600)
            os.chown(pending, uid, uid)
            os.replace(pending, config)
        except (web.HTTPServiceUnavailable, scheduler.Rejected, aiohttp.ClientError, TimeoutError,
                OSError, TypeError, ValueError):
            return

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
                       VOS_COMFYUI_BUNDLED_NODES=str(self.bundled_nodes(workspace, uid, self.origins.get(login.subject),
                                                                         login.subject)),
                       COMFYUI_VOS_SUB=login.subject,
                       COMFYUI_INTERNAL_URL=f"http://127.0.0.1:8188{BASE}",
                       COMFYUI_INTERNAL_TOKEN=INTERNAL,
                       PYTHONDONTWRITEBYTECODE="1")
            device = os.getenv("COMFYUI_DEVICE", "cpu")
            groups = shared_model_groups()
            if device in {"cuda", "l4t"}:
                groups.update(cuda_device_groups())
            flags = ["--cpu"] if device == "cpu" else []
            if WORKER:
                # Workers answer direct browser requests from another app's editor, which needs CORS.
                flags.append("--enable-cors-header")
            if device == "l4t":
                flags += ["--disable-dynamic-vram", "--disable-pinned-memory"]
            worker = Worker(await asyncio.create_subprocess_exec(
                sys.executable, str(ROOT / "main.py"), "--listen", "127.0.0.1", "--port", str(port),
                "--base-directory", str(workspace), "--models-directory", str(PROJECTION),
                "--disable-all-custom-nodes", "--whitelist-custom-nodes", *PACKS,
                "--disable-auto-launch", *flags,
                cwd=workspace, env=env, user=uid, group=shared_model_gid() or uid,
                extra_groups=sorted(groups), umask=0o077,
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
        self.origins[login.subject] = self.master_origin(request)
        await self.wait_worker(login)
        task = asyncio.create_task(self.distributed_workers(login.subject))
        BACKGROUND.add(task)
        task.add_done_callback(BACKGROUND.discard)
        return web.json_response({"editor_path": f"{EDITOR}workspace/{workspace_scope(login.subject)}/"},
                                 headers={"Cache-Control": "no-store"})

    @staticmethod
    def master_origin(request):
        """The address a compute node calls back on: the platform's internal gateway over plain HTTP.

        The public entrypoint uses a self-signed certificate, which an aiohttp client cannot verify.
        The port comes from the platform's own gateway URL; 1182 is the documented default.
        """
        forwarded = request.headers.get("X-Forwarded-Host") or request.host
        port = urlsplit(USERINFO).port or 1182
        return f"http://{forwarded.rsplit(':', 1)[0]}:{port}{BASE}".rstrip("/")

    def distributed_callback(self, scope):
        """Resolve a ComfyUI-Distributed result post from its workspace scope; the unguessable scope replaces the session."""
        return next((Login(subject, "", float("inf")) for subject in self.workers
                     if workspace_scope(subject) == scope), None)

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
            async with self.http.get(IMAGE_STUDIO + "/api/v1/models", headers=headers, allow_redirects=False,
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
                async with self.http.post(HUB + "/api/v1/models/pull", json=payload, allow_redirects=False,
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
        scope = request.match_info.get("scope")
        login = None
        if scope is not None and path in CALLBACK_PATHS:
            login = self.distributed_callback(scope)
        if login is None:
            try:
                login = await self.authenticate(request)
            except web.HTTPUnauthorized:
                if path == "index.html":
                    raise web.HTTPFound(BASE)
                raise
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
                if request.match_info["path"] not in {"ws", "api/ws"}:
                    raise web.HTTPNotFound()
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
                              f'<script src="{BASE}image-studio-models.js"></script>'
                              f'<script type="module" src="{BASE}remote-compute/entry.js"></script></head>', 1)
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

    async def background(self, app):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=900), auto_decompress=False,
                                         cookie_jar=aiohttp.DummyCookieJar()) as self.http:
            async def maintain():
                while True:
                    if WORKER:
                        await asyncio.to_thread(refresh_worker_weights, self.copied_model_links)
                    else:
                        await self.downloads.refresh(self.http)
                        await asyncio.to_thread(cleanup_compute_uploads)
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
            await asyncio.gather(*(self.stop(worker) for worker in self.workers.values()))
            self.db.close()


def filtered(headers, excluded):
    connection = {part.lower().strip() for value in headers.getall("Connection", []) for part in value.split(",")}
    return CIMultiDict((key, value) for key, value in headers.items() if key.lower() not in excluded | connection)


def static(filename):
    async def serve(request):
        return web.FileResponse(VOS / filename, headers={"Cache-Control": "no-cache"})
    return serve


async def remote_compute_asset(request):
    root = (VOS / "remote-compute").resolve()
    path = (root / request.match_info["path"]).resolve()
    if not path.is_relative_to(root) or path.suffix != ".js" or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "no-cache"})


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
    app.router.add_get(BASE + "image-studio-models.js", static("image-studio-models.js"))
    app.router.add_get(BASE + "model-sources.json", static("model-sources.json"))
    app.router.add_get(BASE + "guide", static("guide.html"))
    app.router.add_get(BASE + "remote-compute/{path:.+}", remote_compute_asset)
    async def specification(request):
        return web.FileResponse(ROOT / "openapi.yaml", headers={"Content-Type": "text/yaml; charset=utf-8"})
    app.router.add_get(BASE + "openapi.yaml", specification)
    app.router.add_post(BASE + "session", gateway.session)
    app.router.add_delete(BASE + "session", gateway.session)
    app.router.add_post(BASE + "prepare", gateway.open_editor)
    app.router.add_post(BASE + "model-downloads", gateway.model_downloads)
    app.router.add_post(BASE + "model-downloads/sources", gateway.model_downloads)
    app.router.add_get(BASE + "model-downloads/{batch:[0-9a-f]{32}}", gateway.model_downloads)
    app.router.add_get(BASE + "image-studio/models", gateway.image_studio_models)
    app.router.add_post(BASE + "image-studio/models/{key}/pull", gateway.image_studio_pull)
    app.router.add_route("*", EDITOR + "workspace/{scope:[0-9a-f]{32}}/{path:.*}", gateway.proxy)
    app.router.add_route("*", EDITOR + "{path:.*}", gateway.proxy)
    add_compute(app, gateway)
    return app


def require_internal(request):
    if not hmac.compare_digest(request.headers.get("Authorization", ""), "Bearer " + INTERNAL):
        raise web.HTTPUnauthorized()


CREDENTIAL_URL = re.compile(r"https?://[^\s/?#]+(?::[0-9]{1,5})?(?:/[^\s?#]*)?")
CREDENTIAL_TOKEN = re.compile(r"[0-9A-Za-z_.~+/-]{32,256}")
MODEL_INPUT = re.compile(r"ckpt|checkpoint|model|vae|lora|clip|unet|control|gligen|style|upscale|embedding|diffusion|text_encoder", re.I)
MODEL_SUFFIX = tuple(scheduler.WEIGHTS)


def compute_upload_path(upload_id, name):
    if not re.fullmatch(r"[0-9a-f]{32}", upload_id) or not scheduler.ARTIFACT.fullmatch(name):
        raise web.HTTPBadRequest(reason="invalid compute upload")
    root = COMPUTE_UPLOADS.resolve()
    path = (COMPUTE_UPLOADS / upload_id / name).resolve()
    if not path.is_relative_to(root):
        raise web.HTTPBadRequest(reason="invalid compute upload")
    return path


def cleanup_compute_uploads():
    if not COMPUTE_UPLOADS.is_dir():
        return
    cutoff = time.time() - COMPUTE_UPLOAD_TTL
    for path in COMPUTE_UPLOADS.iterdir():
        try:
            if path.is_symlink() or not path.is_dir():
                path.unlink(missing_ok=True)
                continue
            newest = max((item.stat().st_mtime for item in path.rglob("*") if item.is_file()),
                         default=path.stat().st_mtime)
            if newest < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


async def read_body(request, limit):
    if request.content_length is not None and request.content_length > limit:
        raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=request.content_length)
    data = bytearray()
    async for chunk in request.content.iter_chunked(64 * 1024):
        data.extend(chunk)
        if len(data) > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(data))
    return bytes(data)


async def read_json(request, limit):
    try:
        return json.loads(await read_body(request, limit))
    except (UnicodeDecodeError, ValueError):
        raise web.HTTPBadRequest(reason="invalid JSON") from None


def placement_label(row):
    node = row.get("node_name") or row.get("node_id") or "node"
    port = str(row.get("endpoint") or "").rsplit(":", 1)[-1]
    return f"{node} :{port}" if port.isdigit() else node


def combo_options(spec):
    if not isinstance(spec, (list, tuple)) or not spec:
        return None
    first = spec[0]
    if isinstance(first, (list, tuple)) and all(isinstance(option, str) for option in first):
        return first
    extra = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    options = extra.get("options")
    if isinstance(options, list) and all(isinstance(option, str) for option in options):
        return options
    return None


async def worker_object_info(base, class_type):
    url = str(base).rstrip("/") + "/object_info/" + quote(class_type, safe="")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20, connect=5)) as session:
        async with session.get(url) as response:
            if response.status >= 400:
                return None
            body = await response.json(content_type=None)
    return body.get(class_type) if isinstance(body, dict) and isinstance(body.get(class_type), dict) else None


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


IMAGE_STUDIO_MODEL_FIELDS = ("key", "id", "name", "description", "family", "capabilities", "source", "status",
                             "progress", "downloaded_bytes", "total_bytes", "size", "error")


def image_studio_model_list(rows):
    """Keep the fields the model dialog shows, including variant rows."""
    def item(row):
        result = {field: row.get(field) for field in IMAGE_STUDIO_MODEL_FIELDS if field in row}
        if isinstance(row.get("variants"), list):
            result["variants"] = [item(variant) for variant in row["variants"] if isinstance(variant, dict)]
        return result
    return [item(row) for row in rows if isinstance(row, dict)]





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
            if not transfer_id:
                return
            gateway.copied_model_links = transfers.verified_links(transfer_id)
            await asyncio.to_thread(refresh_worker_weights, gateway.copied_model_links)

        scheduler.install(app, transfers, scheduler.Executions(DATA / "scheduler", local, select_weights),
                          models, os.environ.get(scheduler.CHANNEL_ENV, ""), worker_manifest,
                          (WORKER or {}).get("drive_token", ""))

        async def worker_api(request):
            """Plain ComfyUI API at the container root, so a distributed worker can call /prompt, /interrupt and /ws."""
            worker = await gateway.pinned()
            try:
                raw = request.rel_url.raw_path.lstrip("/")
                url = URL(f"http://127.0.0.1:{worker.port}/" + raw, encoded=True).with_query(request.query)
                if request.headers.get("Upgrade", "").lower() == "websocket":
                    return await gateway.websocket(request, url, worker)
                return await gateway.http_proxy(request, url, raw, "")
            finally:
                worker.inflight -= 1
                worker.touched = time.monotonic()

        app.router.add_route("*", "/{path:.*}", worker_api)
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

    async def compute_upload(request):
        require_internal(request)
        upload_id = request.match_info["upload_id"]
        name = request.match_info["name"]
        path = compute_upload_path(upload_id, name)
        offset = request.query.get("offset", "")
        if not offset.isdecimal() or len(offset) > 16:
            raise web.HTTPBadRequest(reason="invalid upload offset")
        offset = int(offset)
        content = await read_body(request, MAX_COMPUTE_UPLOAD_CHUNK)
        if not content or offset + len(content) > MAX_COMPUTE_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_COMPUTE_UPLOAD_CHUNK, actual_size=len(content))
        received = path.stat().st_size if path.is_file() else 0
        if offset > received:
            raise web.HTTPConflict(reason="upload offset mismatch")
        if offset < received:
            with path.open("rb") as stream:
                stream.seek(offset)
                if offset + len(content) > received or stream.read(len(content)) != content:
                    raise web.HTTPConflict(reason="upload offset mismatch")
            return web.json_response({"name": name, "received_bytes": received})
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as stream:
            stream.write(content)
        return web.json_response({"name": name, "received_bytes": offset + len(content)})

    async def run_job(request):
        require_internal(request)
        body = await read_json(request, MAX_COMPUTE_JSON)
        upload_ids = set()
        if isinstance(body, dict):
            for field in ("image_inputs", "uploads"):
                entries = body.get(field)
                if isinstance(entries, list):
                    for entry in entries:
                        upload = entry.get("upload") if isinstance(entry, dict) else None
                        if isinstance(upload, str) and re.fullmatch(r"[0-9a-f]{32}", upload):
                            upload_ids.add(upload)
        try:
            placement = body.get("placement") if isinstance(body, dict) else None
            graph = body.get("graph") if isinstance(body, dict) else None
            if not isinstance(placement, dict) or not isinstance(graph, dict):
                raise web.HTTPBadRequest(reason="placement and graph are required")
            timeout = float(body.get("timeout", 900))
            image_inputs = body.get("image_inputs") or []
            uploads = body.get("uploads") or []
            artifacts = body.get("artifacts") or []
            if image_inputs:
                if not isinstance(image_inputs, list) or len(image_inputs) > 16:
                    raise web.HTTPBadRequest(reason="invalid compute images")
                images = {}
                for entry in image_inputs:
                    if (not isinstance(entry, dict) or not isinstance(entry.get("upload"), str)
                            or not isinstance(entry.get("name"), str) or not entry["name"].endswith(".png")):
                        raise web.HTTPBadRequest(reason="invalid compute image")
                    path = compute_upload_path(entry["upload"], entry["name"])
                    if not path.is_file():
                        raise web.HTTPBadRequest(reason="compute image is missing")
                    images[entry["name"]] = await asyncio.to_thread(path.read_bytes)
                client = scheduler_client()
                try:
                    result = await client.run_images(placement, graph, images, timeout)
                except (RuntimeError, scheduler.Rejected, aiohttp.ClientError, TimeoutError) as error:
                    return web.json_response({"code": "COMPUTE_FAILED", "message": str(error)}, status=502)
                return web.json_response({"images": [base64.b64encode(image).decode("ascii") for image in result]})
            if uploads or artifacts:
                if (not isinstance(uploads, list) or len(uploads) > 64
                        or not isinstance(artifacts, list) or len(artifacts) > 64
                        or any(not isinstance(name, str) or not scheduler.ARTIFACT.fullmatch(name) for name in artifacts)
                        or len(set(artifacts)) != len(artifacts)):
                    raise web.HTTPBadRequest(reason="invalid compute inputs or outputs")
                input_files = {}
                for entry in uploads:
                    if (not isinstance(entry, dict) or not isinstance(entry.get("upload"), str)
                            or not isinstance(entry.get("name"), str)):
                        raise web.HTTPBadRequest(reason="invalid compute upload")
                    path = compute_upload_path(entry["upload"], entry["name"])
                    if not path.is_file():
                        raise web.HTTPBadRequest(reason="compute upload is missing")
                    input_files[entry["name"]] = await asyncio.to_thread(path.read_bytes)
                client = scheduler_client()
                try:
                    async with client.session() as session:
                        outputs = await client.run_subgraph(placement, graph, input_files, artifacts, timeout)
                except (RuntimeError, scheduler.Rejected, aiohttp.ClientError, TimeoutError) as error:
                    return web.json_response({"code": "COMPUTE_FAILED", "message": str(error)}, status=502)
                return web.json_response({"outputs": {name: base64.b64encode(data).decode("ascii")
                                                      for name, data in outputs.items()}})
            client = scheduler_client()
            try:
                async with client.session() as session:
                    images = await client.run(placement, graph, timeout)
            except (RuntimeError, scheduler.Rejected, aiohttp.ClientError, TimeoutError) as error:
                return web.json_response({"code": "COMPUTE_FAILED", "message": str(error)}, status=502)
            return web.json_response({"images": [base64.b64encode(image).decode("ascii") for image in images]})
        finally:
            for upload_id in upload_ids:
                shutil.rmtree(COMPUTE_UPLOADS / upload_id, ignore_errors=True)

    async def editor_session(request):
        site = request.headers.get("Sec-Fetch-Site")
        if site not in (None, "same-origin") or (
            site is None and not request.headers.get("Authorization", "").startswith("Bearer ")
        ):
            raise web.HTTPForbidden()
        return await gateway.authenticate(request)

    async def selection_placements(request):
        await editor_session(request)
        client = scheduler_client()
        try:
            async with client.session() as session:
                rows = await client.placements(session, APP)
        except scheduler.Rejected as error:
            return web.json_response({"code": error.code}, status=error.status)
        except (aiohttp.ClientError, TimeoutError):
            return web.json_response({"code": "UNREACHABLE"}, status=502)
        except (RuntimeError, ValueError, KeyError):
            return web.json_response({"code": "INVALID_RESPONSE"}, status=502)
        return web.json_response([{
            "deployment_id": row["deployment_id"],
            "node_name": row.get("node_name") or row.get("node_id"),
            "profile": row.get("profile"),
            "label": placement_label(row),
        } for row in rows if isinstance(row, dict)])

    async def compute_preflight(request):
        await editor_session(request)
        body = await read_json(request, MAX_COMPUTE_JSON)
        deployment_id = body.get("deployment") if isinstance(body, dict) else None
        graph = body.get("graph") if isinstance(body, dict) else None
        typed = bool(body.get("typed")) if isinstance(body, dict) else False
        if not isinstance(deployment_id, str) or not isinstance(graph, dict) or not graph:
            raise web.HTTPBadRequest(reason="deployment and graph are required")
        client = scheduler_client()
        try:
            async with client.session() as session:
                rows = await client.placements(session, APP)
        except scheduler.Rejected as error:
            return web.json_response({"ok": False, "code": error.code}, status=error.status)
        except (aiohttp.ClientError, TimeoutError):
            return web.json_response({"ok": False, "code": "UNREACHABLE"}, status=502)
        placement = next((row for row in rows if row.get("deployment_id") == deployment_id), None)
        if placement is None:
            return web.json_response({"ok": False, "code": "UNKNOWN_PLACEMENT"}, status=404)
        if not placement.get("endpoint"):
            return web.json_response({"ok": False, "code": "UNREACHABLE"}, status=502)
        classes = {node.get("class_type") for node in graph.values()
                   if isinstance(node, dict) and isinstance(node.get("class_type"), str)}
        if typed:
            classes.update(("SchedulerSubgraphInput", "SchedulerSubgraphOutput"))
        classes = sorted(classes)
        try:
            details = await asyncio.gather(*(worker_object_info(placement.get("endpoint"), class_type)
                                             for class_type in classes))
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return web.json_response({"ok": False, "code": "UNREACHABLE", "deployment": deployment_id}, status=502)
        missing_nodes, missing_models, missing_values = [], [], []
        for class_type, info in zip(classes, details):
            nodes_here = [(node_id, node) for node_id, node in graph.items()
                          if isinstance(node, dict) and node.get("class_type") == class_type]
            if info is None:
                if class_type in {"SchedulerSubgraphInput", "SchedulerSubgraphOutput"}:
                    missing_nodes.append({"node": "remote", "class_type": class_type,
                                          "title": "Remote Input" if class_type == "SchedulerSubgraphInput" else "Remote Output"})
                    continue
                for node_id, node in nodes_here:
                    missing_nodes.append({"node": node_id, "class_type": class_type,
                                          "title": (node.get("_meta") or {}).get("title") or class_type})
                continue
            specs = {}
            groups = info.get("input") or {}
            for group in ("required", "optional", "hidden"):
                if isinstance(groups.get(group), dict):
                    specs.update(groups[group])
            for node_id, node in nodes_here:
                for name, value in (node.get("inputs") or {}).items():
                    if not isinstance(value, str) or not value:
                        continue
                    options = combo_options(specs.get(name))
                    if options is None or value in options:
                        continue
                    entry = {"node": node_id, "class_type": class_type, "input": name, "value": value}
                    if MODEL_INPUT.search(name) or value.lower().endswith(MODEL_SUFFIX):
                        missing_models.append(entry)
                    else:
                        missing_values.append(entry)
        return web.json_response({"ok": not (missing_nodes or missing_models or missing_values),
                                  "missing_nodes": missing_nodes, "missing_models": missing_models,
                                  "missing_values": missing_values})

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
        login = await require_admin(request)

        async def action(client, session):
            nodes, deployments = await asyncio.gather(client.nodes(session, APP), client.deployments(session, APP))
            for row in deployments:
                if row.get("state") != "running" or row.get("weight_reconfiguring"):
                    continue
                deployment = f"backend-deployments/{row['id']}"
                try:
                    if row.get("weight_policy") == "local":
                        tasks = await client.call(session, "GET", f"{deployment}/model-hub/downloads")
                        row["downloads"] = tasks.get("items", [])
                except (scheduler.Rejected, ValueError):
                    continue
            return {"nodes": nodes, "deployments": deployments}

        response = await forwarded(action)
        await gateway.distributed_workers(login.subject)
        return response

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

    app.router.add_get(BASE + "compute/placements", placements)
    app.router.add_post(BASE + "compute/jobs", run_job)
    app.router.add_put(BASE + "compute/uploads/{upload_id}/{name}", compute_upload)
    app.router.add_get(BASE + "compute/selection/placements", selection_placements)
    app.router.add_post(BASE + "compute/preflight", compute_preflight)
    app.router.add_get(BASE + "compute/credential", compute_credential)
    app.router.add_put(BASE + "compute/credential", compute_credential_save)
    app.router.add_post(BASE + "compute/credential/test", compute_credential_test)
    app.router.add_get(BASE + "compute/nodes", compute_nodes)
    app.router.add_post(BASE + "compute/deployments", compute_deploy)
    app.router.add_delete(BASE + "compute/deployments/{deployment}", compute_remove)
    app.router.add_post(BASE + "compute/deployments/{deployment}/{action}", compute_change)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(app(), port=8188, access_log=None)
