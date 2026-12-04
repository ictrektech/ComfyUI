"""V-Scheduler worker contract and control-plane client for VOS deployments.

Worker mode is selected by ``V_SCHEDULER_BACKEND_CONFIG_B64`` whose
``application`` field is ``comfyui``; ``mode`` stays ``application-backend-v1``
because V-Scheduler only opens its channel for that protocol. The routes under
``/scheduler`` implement that contract. In normal mode only :class:`Client` is
used, to reach nodes through the control plane.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
import uuid
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import aiohttp
from aiohttp import web
from models import ALIASES, CATEGORIES, infer_category

LOGGER = logging.getLogger(__name__)

MODE = "application-backend-v1"
APPLICATION = "comfyui"
TASK_TYPE = "comfyui.workflow"
CONFIG_ENV = "V_SCHEDULER_BACKEND_CONFIG_B64"
CHANNEL_ENV = "V_SCHEDULER_BACKEND_CHANNEL_TOKEN"
MAX_CHUNK = 1024 * 1024
POLL = 0.5
ATTEMPT = re.compile(r"[0-9a-f][0-9a-f-]{0,95}")
HEX64 = re.compile(r"[0-9a-f]{64}")
MODEL_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}")
WEIGHTS = frozenset({".safetensors", ".sft", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".onnx"})


def worker_config():
    """Return worker settings when this container runs as a Scheduler backend."""
    encoded = os.environ.get(CONFIG_ENV)
    if not encoded:
        return None
    config = json.loads(base64.b64decode(encoded, validate=True))
    if not isinstance(config, dict) or config.get("application") != APPLICATION:
        return None
    return config


def execution_settings():
    """Runtime settings the calibration and the deployment must agree on."""
    return {"device": os.getenv("COMFYUI_DEVICE", "cpu")}


def model_identifier(model):
    """Scheduler-safe id for one Model Hub entry."""
    parts = [part for part in Path(str(model.get("access_path") or "")).parts
             if part not in {"/", "current", "export"}]
    name = re.sub(r"[^a-z0-9]+", "-", "-".join(parts[-3:]).lower()).strip("-")[:96]
    if MODEL_ID.fullmatch(name or ""):
        return name
    return "model-" + hashlib.sha256(str(model.get("model_id") or "").encode()).hexdigest()[:12]


async def hub_models(session, url):
    try:
        async with session.get(url + "/api/v1/models?status=ready", allow_redirects=False,
                               timeout=aiohttp.ClientTimeout(total=8)) as response:
            response.raise_for_status()
            models = await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError):
        LOGGER.warning("Model Hub catalog unavailable")
        return {}
    if not isinstance(models, list):
        return {}
    return {model_identifier(model): model for model in models if isinstance(model, dict)}


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(MAX_CHUNK):
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=512)
def _current_sha256(path, fingerprint):
    return _sha256(path)


def source_sha256(snapshot, path):
    stat = path.stat()
    fingerprint = (stat.st_dev, stat.st_ino, stat.st_size, *divmod(stat.st_mtime_ns, 1_000_000_000),
                   *divmod(stat.st_ctime_ns, 1_000_000_000))
    try:
        receipt = json.loads((snapshot / ".vos-weight-checksums.lock").read_text())[path.relative_to(snapshot).as_posix()]
        if receipt["fingerprint"] == list(fingerprint) and HEX64.fullmatch(receipt["sha256"]):
            return receipt["sha256"]
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return _current_sha256(path, fingerprint)


class Rejected(RuntimeError):
    """V-Scheduler refused the request; ``code`` is its business code."""

    def __init__(self, code, status):
        super().__init__(code)
        self.code = code
        self.status = status


class Transfers:
    """Verify read-only Model Hub weights or resumable private copies."""

    def __init__(self, root, shared):
        self.root = Path(root)
        self.shared = Path(shared)

    def _dir(self, transfer_id):
        if not HEX64.fullmatch(transfer_id):
            raise web.HTTPNotFound(reason="BACKEND_TRANSFER_NOT_FOUND")
        return self.root / transfer_id

    def _record(self, transfer_id):
        path = self._dir(transfer_id) / "manifest.json"
        if not path.is_file():
            raise web.HTTPNotFound(reason="BACKEND_TRANSFER_NOT_FOUND")
        return json.loads(path.read_text())

    def _write(self, transfer_id, receipt):
        directory = self._dir(transfer_id)
        directory.mkdir(parents=True, exist_ok=True)
        pending = directory / "receipt.tmp"
        pending.write_text(json.dumps(receipt))
        pending.replace(directory / "receipt.json")

    def shared_ready(self):
        return self.shared.is_dir() and os.access(self.shared, os.R_OK)

    def models(self):
        """Models this worker holds: transfers already verified against the shared mount."""
        available = {}
        for manifest in self.root.glob("*/manifest.json"):
            try:
                row = json.loads(manifest.read_text())
                receipt = json.loads((manifest.parent / "receipt.json").read_text())
            except (OSError, ValueError):
                continue
            if receipt.get("verified") is True and MODEL_ID.fullmatch(str(row.get("model_id") or "")):
                available[row["model_id"]] = row
        return available

    def create(self, manifest):
        source = manifest.get("source", "copy")
        if source not in {"shared", "copy"}:
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        model_id = manifest.get("model_id")
        if not MODEL_ID.fullmatch(str(model_id or "")):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        files = manifest.get("files")
        if not isinstance(files, list) or not 1 <= len(files) <= 32:
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        transfer_id = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        receipt_file = self._dir(transfer_id) / "receipt.json"
        if receipt_file.is_file():
            return self.read(transfer_id)
        receipt = {"transfer_id": transfer_id, "model_id": model_id, "source": source,
                   "verified": False, "files": []}
        for row in files:
            location = self._shared_path(row) if source == "shared" else self._copied_path(transfer_id, row)
            receipt["files"].append({
                "file_id": row["file_id"],
                "received_bytes": location.stat().st_size if location.is_file() else 0,
            })
        self._dir(transfer_id).mkdir(parents=True, exist_ok=True)
        (self._dir(transfer_id) / "manifest.json").write_text(json.dumps(manifest))
        self._write(transfer_id, receipt)
        return receipt

    def _shared_path(self, row):
        relative = row.get("shared_path")
        if not isinstance(relative, str) or not relative:
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        path = (self.shared / relative).resolve()
        if not path.is_relative_to(self.shared.resolve()):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        return path

    def _copied_path(self, transfer_id, row):
        relative = str(row.get("runtime_path") or "")
        file_id = str(row.get("file_id") or "")
        parts = relative.split("/")
        if (not MODEL_ID.fullmatch(file_id) or len(parts) < 2 or
            parts[0] not in CATEGORIES
            or any(not part or part in {".", ".."} or "\\" in part for part in parts)
            or parts[-1] != row.get("path") or Path(parts[-1]).suffix.lower() not in WEIGHTS):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        return self._dir(transfer_id) / "files" / file_id / parts[-1]

    def verified_links(self, transfer_id):
        manifest = self._record(transfer_id)
        if not self.read(transfer_id)["verified"]:
            raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
        if manifest.get("source") != "shared":
            return {Path(row["runtime_path"]): self._copied_path(transfer_id, row) for row in manifest["files"]}
        links = {}
        for row in manifest["files"]:
            parts = Path(row["shared_path"]).parts
            if len(parts) < 6 or parts[0] != "export":
                continue
            relative = parts[6:] if parts[4] == "snapshots" else parts[5:]
            if not relative:
                continue
            location = self._shared_path(row)
            if not location.is_file() or location.stat().st_size != row["size_bytes"]:
                raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
            categories = [ALIASES.get(name, name) for name in relative[:-1]]
            category = next((name for name in reversed(categories) if name in CATEGORIES), None)
            if category is None and len(relative) == 1 and location.suffix in {".safetensors", ".sft"}:
                category = infer_category(location)
            if category:
                links[Path(category, *parts[1:4], *relative)] = location
        return links

    def read(self, transfer_id):
        file = self._dir(transfer_id) / "receipt.json"
        if not file.is_file():
            raise web.HTTPNotFound(reason="BACKEND_TRANSFER_NOT_FOUND")
        receipt = json.loads(file.read_text())
        if receipt["source"] == "copy":
            for row, item in zip(self._record(transfer_id)["files"], receipt["files"], strict=True):
                path = self._copied_path(transfer_id, row)
                item["received_bytes"] = path.stat().st_size if path.is_file() else 0
        return receipt

    def write(self, transfer_id, file_id, offset, content):
        manifest = self._record(transfer_id)
        row = next((row for row in manifest["files"] if row["file_id"] == file_id), None)
        if row is None or manifest.get("source", "copy") != "copy" or not content:
            raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
        path = self._copied_path(transfer_id, row)
        received = path.stat().st_size if path.is_file() else 0
        if offset > received or offset + len(content) > row["size_bytes"]:
            raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
        if offset < received:
            with path.open("rb") as stream:
                stream.seek(offset)
                if offset + len(content) > received or stream.read(len(content)) != content:
                    raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
            return {"received_bytes": received}
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        return {"received_bytes": offset + len(content)}

    def complete(self, transfer_id):
        manifest = self._record(transfer_id)
        receipt = self.read(transfer_id)
        primary_verified = manifest.get("primary_verified") is True
        shared = manifest.get("source") == "shared"
        if primary_verified and (not shared or not os.statvfs(self.shared).f_flag & os.ST_RDONLY):
            raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
        for row, entry in zip(manifest["files"], receipt["files"], strict=True):
            path = self._shared_path(row) if shared else self._copied_path(transfer_id, row)
            if (not path.is_file() or path.stat().st_size != row["size_bytes"]
                    or (not primary_verified and _sha256(path) != row["sha256"])):
                raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
            if primary_verified:
                with path.open("rb") as stream:
                    if not stream.read(1):
                        raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
            entry["received_bytes"] = row["size_bytes"]
        receipt["verified"] = True
        self._write(transfer_id, receipt)
        return receipt

    def delete_model(self, model_id):
        if not MODEL_ID.fullmatch(model_id):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        removed = 0
        for directory in self.root.glob("*"):
            manifest = directory / "manifest.json"
            try:
                if json.loads(manifest.read_text()).get("model_id") != model_id:
                    continue
            except (OSError, ValueError):
                continue
            for child in sorted(directory.rglob("*"), reverse=True):
                child.unlink(missing_ok=True)
            directory.rmdir()
            removed += 1
        return {"deleted_transfers": removed}


class Executions:
    """Drive the local ComfyUI for one Scheduler attempt."""

    def __init__(self, root, local, select_weights=None):
        self.root = Path(root)
        self.local = local
        self.select_weights = select_weights
        self.tasks = {}
        self.pending = {}
        self.lock = asyncio.Lock()

    def _path(self, attempt):
        if not ATTEMPT.fullmatch(attempt):
            raise web.HTTPNotFound(reason="BACKEND_ATTEMPT_NOT_FOUND")
        return self.root / f"{attempt}.json"

    def _files(self, attempt):
        return self.root / f"{attempt}.files.json"

    @staticmethod
    def _read(path):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            return {}
        if type(record.get("progress")) in (int, float):
            record["progress"] = {"percent": 1.0 if record.get("status") == "succeeded" else 0.0}
        return record

    @staticmethod
    def _write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_name(path.name + ".tmp")
        pending.write_text(json.dumps(value))
        pending.replace(path)

    async def start(self, attempt, body):
        path = self._path(attempt)
        async with self.lock:
            record = self._read(path)
            if record:
                if record.get("fence") != body.get("fence"):
                    raise web.HTTPConflict(reason="WORKER_FENCE_CONFLICT")
                return record
            graph = body.get("parameters")
            fence = body.get("fence")
            if not isinstance(graph, dict) or not graph:
                raise web.HTTPUnprocessableEntity(reason="WORKER_PARAMETERS_INVALID")
            if type(fence) is not int or not MODEL_ID.fullmatch(str(body.get("model_id") or "")):
                raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
            record = {"attempt_id": attempt, "task_id": body.get("task_id"), "fence": fence,
                      "model_id": body["model_id"], "status": "running", "progress": {"percent": 0.0},
                      "result": {}, "stopped": False, "cancel_requested": False}
            self._write(path, record)
            self.pending[attempt] = record
            self.tasks[attempt] = asyncio.create_task(self._run(path, record, graph, body.get("transfer_id")))
            return record

    async def _run(self, path, record, graph, transfer_id):
        port = None
        prompt_id = None
        try:
            if self.select_weights is not None:
                await self.select_weights(transfer_id)
            port, workspace = await self.local()
            prompt_id = await self._submit(port, graph)
            record["prompt_id"] = prompt_id
            self._write(path, record)
            while True:
                await asyncio.sleep(POLL)
                entry = await self._history(port, prompt_id)
                if entry is None:
                    continue
                record["status"], result = entry
                files = self._collect(workspace, result.get("images") or [])
                record["result"] = {**{key: value for key, value in result.items() if key != "images"},
                                    "outputs": sorted(files)}
                if record["status"] == "succeeded":
                    record["progress"] = {"percent": 1.0}
                self._write(self._files(record["attempt_id"]), files)
                break
        except asyncio.CancelledError:
            record["status"] = "cancelled"
            raise
        except Exception as error:
            LOGGER.warning("Scheduler attempt %s failed: %s", record["attempt_id"], error)
            record["status"], record["result"] = "failed", {"error": "Local execution failed"}
        finally:
            record["stopped"] = await self._stopped(port, prompt_id)
            if record["cancel_requested"]:
                record["status"] = "cancelled"
            self._write(path, record)
            self.pending.pop(record["attempt_id"], None)

    @staticmethod
    def _collect(workspace, images):
        files = {}
        for index, image in enumerate(images):
            path = Path(workspace) / "output" / image.get("subfolder", "") / image.get("filename", "")
            if not path.is_file():
                continue
            name = f"image_{index:02d}{path.suffix}"
            files[name] = {"path": str(path), "size": path.stat().st_size, "sha256": _sha256(path)}
        return files

    async def _stopped(self, port, prompt_id):
        if port is None or prompt_id is None:
            return True
        try:
            queue = await self._json(port, "/queue")
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return False
        running = [row[1] for row in queue.get("queue_running", []) if len(row) > 1]
        pending = [row[1] for row in queue.get("queue_pending", []) if len(row) > 1]
        return prompt_id not in running and prompt_id not in pending

    async def inspect(self, attempt):
        record = self._read(self._path(attempt))
        if not record:
            raise web.HTTPNotFound(reason="BACKEND_ATTEMPT_NOT_FOUND")
        return record

    async def cancel(self, attempt, body):
        path = self._path(attempt)
        async with self.lock:
            record = self._read(path)
            if not record:
                raise web.HTTPNotFound(reason="BACKEND_ATTEMPT_NOT_FOUND")
            if body.get("fence") != record.get("fence"):
                raise web.HTTPConflict(reason="WORKER_FENCE_CONFLICT")
            if not record.get("stopped"):
                record["cancel_requested"] = True
                # The running attempt holds this same dict, so its final write keeps the flag.
                self.pending.setdefault(attempt, record)["cancel_requested"] = True
                self._write(path, record)
                port, _ = await self.local()
                await self._post(port, "/interrupt", {})
            return self._read(path)

    async def output(self, attempt, file_id, offset):
        record = self._read(self._path(attempt))
        files = self._read(self._files(attempt))
        if record.get("status") != "succeeded" or record.get("stopped") is not True:
            raise web.HTTPNotFound(reason="WORKER_OUTPUT_NOT_FOUND")
        entry = files.get(file_id)
        if not entry:
            raise web.HTTPNotFound(reason="WORKER_OUTPUT_NOT_FOUND")
        path = Path(entry["path"])
        if not path.is_file() or not 0 <= offset < entry["size"]:
            raise web.HTTPNotFound(reason="WORKER_OUTPUT_NOT_FOUND")
        with path.open("rb") as stream:
            stream.seek(offset)
            content = stream.read(MAX_CHUNK)
        return {"file_id": file_id, "offset": offset, "size_bytes": entry["size"],
                "sha256": entry["sha256"], "data_b64": base64.b64encode(content).decode("ascii")}

    @staticmethod
    async def _json(port, path):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.get(f"http://127.0.0.1:{port}{path}") as response:
                response.raise_for_status()
                return await response.json()

    @staticmethod
    async def _post(port, path, body):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post(f"http://127.0.0.1:{port}{path}", json=body) as response:
                response.raise_for_status()
                return await response.json()

    async def _submit(self, port, graph):
        reply = await self._post(port, "/prompt", {"prompt": graph, "client_id": "v-scheduler"})
        prompt_id = reply.get("prompt_id")
        if not isinstance(prompt_id, str) or not prompt_id:
            raise RuntimeError("local ComfyUI rejected the prompt")
        return prompt_id

    async def _history(self, port, prompt_id):
        try:
            history = await self._json(port, f"/history/{prompt_id}")
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None
        entry = history.get(prompt_id) if isinstance(history, dict) else None
        if not isinstance(entry, dict):
            return None
        status = entry.get("status") or {}
        if status.get("status_str") == "error":
            return "failed", {"error": "Local execution failed"}
        if not status.get("completed"):
            return None
        images = [image for node in (entry.get("outputs") or {}).values()
                  for image in node.get("images") or [] if image.get("type") == "output"]
        if status.get("status_str") != "success" or not images:
            return "failed", {"error": "Local execution failed"}
        return "succeeded", {"images": images}


def _guard(handler, token):
    async def wrapped(request):
        supplied = request.headers.get("Authorization", "")
        if not token or not hmac.compare_digest(supplied, "Bearer " + token):
            raise web.HTTPUnauthorized()
        return await handler(request)
    return wrapped


async def _body(request, limit):
    if request.content_length is not None and request.content_length > limit:
        raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=request.content_length)
    return await request.read()


def install(app, transfers, executions, models, token, manifest_provider=None):
    """Register the worker routes on the gateway application."""
    router = app.router

    async def model_hub(_request):
        return web.json_response({"state": "ready" if transfers.shared_ready() else "unavailable",
                                  "primary_verification": True})

    async def capabilities(_request):
        available = await models()
        return web.json_response({
            "protocol_version": 1, "weight_model_delete": True,
            "execution_settings": execution_settings(),
            "async_models": [{"id": key, "task_type": TASK_TYPE} for key in sorted(available)],
            "preemption_modes": [],
        })

    async def local_manifest(request):
        model_id = request.match_info["model_id"]
        if manifest_provider is None or not MODEL_ID.fullmatch(model_id):
            raise web.HTTPNotFound()
        try:
            return web.json_response(await asyncio.to_thread(manifest_provider, model_id))
        except (OSError, ValueError):
            raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE") from None

    async def create_transfer(request):
        manifest = json.loads(await _body(request, 64 * 1024))
        if not isinstance(manifest, dict):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        return web.json_response(transfers.create(manifest))

    async def read_transfer(request):
        return web.json_response(transfers.read(request.match_info["transfer_id"]))

    async def complete_transfer(request):
        return web.json_response(transfers.complete(request.match_info["transfer_id"]))

    async def write_transfer(request):
        offset = request.query.get("offset", "")
        if not offset.isdecimal() or len(offset) > 16:
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        return web.json_response(transfers.write(request.match_info["transfer_id"], request.match_info["file_id"],
                                                 int(offset), await _body(request, MAX_CHUNK)))

    async def delete_model(request):
        return web.json_response(transfers.delete_model(request.match_info["model_id"]))

    async def start(request):
        body = json.loads(await _body(request, 64 * 1024))
        if not isinstance(body, dict):
            raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
        return web.json_response(await executions.start(request.match_info["attempt"], body))

    async def inspect(request):
        return web.json_response(await executions.inspect(request.match_info["attempt"]))

    async def cancel(request):
        body = json.loads(await _body(request, 64 * 1024) or b"{}")
        return web.json_response(await executions.cancel(request.match_info["attempt"], body))

    async def output(request):
        offset = int(request.query.get("offset", "0"))
        return web.json_response(await executions.output(request.match_info["attempt"],
                                                         request.match_info["file_id"], offset))

    for method, path, handler in (
        ("GET", "/scheduler/model-hub", model_hub),
        ("GET", "/scheduler/model-hub/models/{model_id}/manifest", local_manifest),
        ("GET", "/scheduler/capabilities", capabilities),
        ("POST", "/scheduler/transfers", create_transfer),
        ("GET", "/scheduler/transfers/{transfer_id}", read_transfer),
        ("PUT", "/scheduler/transfers/{transfer_id}/files/{file_id}", write_transfer),
        ("POST", "/scheduler/transfers/{transfer_id}/complete", complete_transfer),
        ("DELETE", "/scheduler/transfers/models/{model_id}", delete_model),
        ("POST", "/scheduler/executions/{attempt}/start", start),
        ("POST", "/scheduler/executions/{attempt}/inspect", inspect),
        ("POST", "/scheduler/executions/{attempt}/cancel", cancel),
        ("GET", "/scheduler/executions/{attempt}/outputs/{file_id}", output),
    ):
        router.add_route(method, path, _guard(handler, token))


class Client:
    """Call the V-Scheduler control plane with the ComfyUI service identity."""

    def __init__(self, url, token):
        self.url = url.rstrip("/")
        self.token = token

    def session(self):
        return aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30, connect=5),
            headers={"Authorization": "Bearer " + self.token})

    async def call(self, session, method, path, **kwargs):
        async with session.request(method, f"{self.url}/{path}", **kwargs) as response:
            envelope = await response.json(content_type=None)
            status = response.status
        if not isinstance(envelope, dict):
            raise RuntimeError("V-Scheduler returned an invalid response")
        if status >= 400:
            raise Rejected(str(envelope.get("code") or "UNAUTHORIZED"), status)
        data = envelope.get("data")
        return data if isinstance(data, dict) else {}

    async def diagnose(self, session, app_id):
        """What the panel's Test button reports, without needing administrator rights."""
        inventory = await self.call(session, "GET", "managed-nodes")
        access = await self.call(session, "GET", f"backend-deployment-access/{app_id}")
        nodes = len(inventory.get("items") or []) + len(inventory.get("cluster_nodes") or [])
        targets = access.get("targets") or []
        images = access.get("images") or {}
        if not nodes:
            return {"code": "NO_NODES", "nodes": 0}
        if not images:
            # The installed package declares no image list, so no target is granted.
            return {"code": "NO_PUBLISHED_IMAGES", "nodes": nodes}
        if not targets:
            return {"code": "NO_MATCHING_NODES", "nodes": nodes, "images": sorted(images)}
        reachable = [row for row in targets if row.get("profile") in images]
        if not reachable:
            return {"code": "NO_MATCHING_NODES", "nodes": nodes, "images": sorted(images)}
        return {"code": "OK", "nodes": nodes, "targets": len(reachable)}

    async def placements(self, session, app_id):
        deployments = await self.call(session, "GET", "backend-deployments")
        rows = []
        for deployment in deployments.get("items") or []:
            if (deployment.get("app_id") != app_id or deployment.get("state") != "running"
                or deployment.get("weight_reconfiguring")):
                continue
            if (deployment.get("config") or {}).get("application") != APPLICATION:
                continue
            models = await self.call(session, "GET", f"backend-deployments/{deployment['id']}/models")
            rows.extend({**row, "deployment_id": deployment["id"]} for row in models.get("items") or [])
        return rows

    async def inventory(self, session):
        """Registered nodes keyed by target, so a deployment can be named."""
        data = await self.call(session, "GET", "managed-nodes")
        return {(kind, node.get("id")): node
                for kind, field in (("ssh", "items"), ("cluster", "cluster_nodes"))
                for node in data.get(field) or []}

    async def nodes(self, session, app_id):
        """Managed nodes this application may deploy to, with the published image."""
        inventory = await self.inventory(session)
        access = await self.call(session, "GET", f"backend-deployment-access/{app_id}")
        images = access.get("images") or {}
        approved = {(row.get("kind"), row.get("id"), row.get("profile"))
                    for row in access.get("targets") or []}
        rows = []
        for (kind, node_id), node in inventory.items():
            profile = node.get("profile")
            if (kind, node_id, profile) not in approved or profile not in images:
                continue
            rows.append({"kind": kind, "id": node_id, "profile": profile,
                         "name": node.get("name") or node.get("hostname") or profile,
                         "image": images[profile]})
        return rows

    async def deployments(self, session, app_id):
        data = await self.call(session, "GET", "backend-deployments")
        inventory = await self.inventory(session)
        rows = []
        for row in data.get("items") or []:
            if row.get("app_id") != app_id or row.get("state") in ("deleting", "removed"):
                continue
            node = inventory.get((row.get("target_kind"), row.get("target_id"))) or {}
            rows.append({**row,
                         "weight_policy": "local" if node.get("app_model_hub_local") else
                         "nfs" if node.get("app_model_hub_nfs") else "copy",
                         "target_name": node.get("name") or node.get("hostname") or row.get("target_id")})
        return rows

    async def deploy(self, session, node, request_key):
        return await self.call(session, "POST", "backend-deployments", json={
            "request_key": request_key,
            "target": {"kind": node["kind"], "id": node["id"], "profile": node["profile"]},
            "image": node["image"], "container_port": 8188,
            "config": {"mode": MODE, "application": APPLICATION, "profile": node["profile"]},
        })

    async def change(self, session, deployment_id, action):
        return await self.call(
            session, "POST", f"backend-deployments/{quote(deployment_id, safe='')}/{action}")

    async def remove(self, session, deployment_id):
        return await self.call(session, "DELETE", f"backend-deployments/{quote(deployment_id, safe='')}")

    async def register(self, session, deployment_id, model_id, files, copy_paths=None):
        path = f"backend-deployments/{quote(deployment_id, safe='')}"
        manifest = {"model_id": model_id, "files": files}
        if copy_paths is None:
            manifest["source"] = "shared"
        receipt = await self.call(session, "POST", f"{path}/transfers", json=manifest)
        transfer_id = receipt["transfer_id"]
        if copy_paths is not None:
            offsets = {row["file_id"]: row["received_bytes"] for row in receipt["files"]}
            for row in files:
                file_id = row["file_id"]
                offset = offsets[file_id]
                if not 0 <= offset <= row["size_bytes"]:
                    raise RuntimeError("V-Scheduler returned an invalid resume offset")
                with copy_paths[file_id].open("rb") as stream:
                    stream.seek(offset)
                    while offset < row["size_bytes"]:
                        chunk = await asyncio.to_thread(stream.read, min(MAX_CHUNK, row["size_bytes"] - offset))
                        if not chunk:
                            raise RuntimeError("Model weight changed during transfer")
                        reply = await self.call(session, "PUT", f"{path}/transfers/{transfer_id}/files/{file_id}",
                                                params={"offset": offset}, data=chunk,
                                                headers={"Content-Type": "application/octet-stream"})
                        if reply.get("received_bytes") != offset + len(chunk):
                            raise RuntimeError("V-Scheduler returned an invalid chunk receipt")
                        offset += len(chunk)
        verified = await self.call(session, "POST", f"{path}/transfers/{transfer_id}/complete",
                                   timeout=aiohttp.ClientTimeout(total=325, connect=5))
        if verified.get("verified") is not True:
            raise RuntimeError("V-Scheduler did not verify the model weights")
        return await self.call(session, "POST", f"{path}/models",
                               json={"model_id": model_id, "transfer_id": transfer_id})

    async def request_download(self, session, deployment_id, repository, files):
        source, _ = repository.split("://", 1)
        path = f"backend-deployments/{quote(deployment_id, safe='')}"
        registered = await self.call(session, "GET", f"{path}/models")
        target = await self.call(session, "GET", f"{path}/model-hub/models")
        existing = next((row for row in target.get("items", []) if row.get("model_id") == repository), {})
        remaining = sorted(set(files) - set(existing.get("files") or []))
        if not remaining:
            return {"state": "ready", "registered": registered.get("items", [])}
        task = await self.call(session, "POST", f"{path}/model-hub/downloads", json={
            "source": source, "model_id": repository, "files": remaining,
        })
        return {"state": "downloading", **task}

    async def run(self, session, placement, graph, timeout):
        payload = {
            "protocol_version": 1, "app_task_id": uuid.uuid4().hex,
            "executor": {"id": placement["executor_id"], "contract_version": "1",
                         "task_type": placement["task_type"]},
            "parameters": graph, "inputs": [],
        }
        task = await self.call(session, "POST", "tasks", json=payload,
                               headers={"Idempotency-Key": payload["app_task_id"]})
        task_id = task["task_id"]
        deadline = time.monotonic() + timeout
        while True:
            state = await self.call(session, "GET", f"tasks/{task_id}")
            if state.get("status") in {"succeeded", "failed", "cancelled"}:
                break
            if time.monotonic() >= deadline:
                await self.call(session, "POST", f"tasks/{task_id}/cancel", json={})
                raise RuntimeError("remote task timed out")
            await asyncio.sleep(1)
        if state.get("status") != "succeeded":
            error = (state.get("result") or {}).get("error")
            raise RuntimeError(f"remote task {state.get('status')}: {error or 'no error reported'}")
        return state

    async def outputs(self, session, deployment_id, state):
        attempt, fence = state["attempt_id"], str(state["fence"])
        results = []
        for name in (state.get("result") or {}).get("outputs") or []:
            path = f"backend-deployments/{deployment_id}/executions/{attempt}/outputs/{quote(name, safe='')}"
            chunks, offset, size = [], 0, None
            while size is None or offset < size:
                data = await self.call(session, "GET", f"{path}?offset={offset}",
                                       headers={"x-scheduler-fence": fence})
                size = data["size_bytes"]
                chunk = base64.b64decode(data["data_b64"])
                if not chunk:
                    break
                chunks.append(chunk)
                offset += len(chunk)
            results.append(b"".join(chunks))
        return results
