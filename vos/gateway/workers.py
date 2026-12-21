"""ComfyUI worker processes for each VOS account."""
import asyncio
import os
import signal
import sys
import time
from dataclasses import dataclass

import aiohttp
from aiohttp import web

from . import config as cfg
from .auth import Login
from .compute import cleanup_compute_uploads
from .model_index import refresh_worker_weights
from .workspace import cuda_device_groups, shared_model_gid, shared_model_groups


@dataclass
class Worker:
    process: asyncio.subprocess.Process
    port: int
    touched: float
    inflight: int = 0
    sockets: int = 0
    ready: bool = False
    pinned: bool = False


class WorkerMixin:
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
            if len(self.workers) >= cfg.SLOTS:
                for subject, candidate in sorted(self.workers.items(), key=lambda item: item[1].touched):
                    if await self.idle(candidate):
                        await self.stop(candidate)
                        self.workers.pop(subject)
                        break
                else:
                    raise web.HTTPServiceUnavailable(reason="All ComfyUI workers are busy", headers={"Retry-After": "10"})
            port = next(port for port in range(18300, 18300 + cfg.SLOTS)
                        if all(worker.port != port for worker in self.workers.values()))
            workspace, uid = self.workspace(login.subject)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("VOS_", "COMFYUI_"))}
            env.update(HOME=str(workspace), USER=f"comfyui-{uid}", LOGNAME=f"comfyui-{uid}",
                       XDG_CACHE_HOME=str(workspace / ".cache"), TMPDIR=str(workspace / "tmp"),
                       TORCHINDUCTOR_CACHE_DIR=str(workspace / ".cache" / "torchinductor"),
                       VOS_COMFYUI_BUNDLED_NODES=str(self.bundled_nodes(workspace, uid, self.origins.get(login.subject),
                                                                         login.subject)),
                       COMFYUI_VOS_SUB=login.subject,
                       COMFYUI_INTERNAL_URL=f"http://127.0.0.1:8188{cfg.BASE}",
                       COMFYUI_INTERNAL_TOKEN=cfg.INTERNAL,
                       PYTHONDONTWRITEBYTECODE="1")
            if cfg.WORKER:
                env["COMFYUI_MODEL_CACHE"] = str(workspace / "model-cache")
                env["COMFYUI_MODEL_CACHE_SOURCE"] = str(cfg.SHARED)
            device = os.getenv("COMFYUI_DEVICE", "cpu")
            groups = shared_model_groups()
            if device in {"cuda", "l4t"}:
                groups.update(cuda_device_groups())
            flags = ["--cpu"] if device == "cpu" else []
            if cfg.WORKER:
                # Workers answer direct browser requests from another app's editor, which needs CORS.
                flags.append("--enable-cors-header")
            if device == "l4t":
                flags += ["--disable-dynamic-vram", "--disable-pinned-memory"]
            worker = Worker(await asyncio.create_subprocess_exec(
                sys.executable, str(cfg.ROOT / "main.py"), "--listen", "127.0.0.1", "--port", str(port),
                "--base-directory", str(workspace), "--models-directory", str(cfg.PROJECTION),
                "--disable-all-custom-nodes", "--whitelist-custom-nodes", *cfg.PACKS,
                "--disable-auto-launch", *flags,
                cwd=workspace, env=env, user=uid, group=shared_model_gid() or uid,
                extra_groups=sorted(groups), umask=0o077,
                start_new_session=True), port, time.monotonic(), inflight=1)
            self.workers[login.subject] = worker
            return worker

    async def pinned(self):
        """One long-lived ComfyUI process for Scheduler work, kept out of the idle sweep."""
        worker = await self.worker(Login(cfg.WORKER_SUBJECT, "", float("inf")))
        worker.pinned = True
        await self.ready(worker)
        return worker

    async def ready(self, worker):
        if worker.ready:
            return
        deadline = time.monotonic() + cfg.STARTUP_TIMEOUT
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
    async def wait_worker(self, login):
        worker = await self.worker(login)
        try:
            await self.ready(worker)
        finally:
            worker.inflight -= 1
    async def background(self, app):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=900), auto_decompress=False,
                                         cookie_jar=aiohttp.DummyCookieJar()) as self.http:
            async def maintain():
                while True:
                    if cfg.WORKER:
                        await asyncio.to_thread(refresh_worker_weights, self.copied_model_links)
                    else:
                        await self.downloads.refresh(self.http)
                        await asyncio.to_thread(cleanup_compute_uploads)
                    async with self.lock:
                        for subject, worker in list(self.workers.items()):
                            if worker.pinned:
                                continue
                            if worker.process.returncode is not None or (
                                time.monotonic() - worker.touched > cfg.IDLE and await self.idle(worker)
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
