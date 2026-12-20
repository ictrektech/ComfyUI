"""Drive local ComfyUI for Scheduler attempts."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from pathlib import Path

import aiohttp
from aiohttp import web

from .hashing import _sha256
from .protocol import ARTIFACT, ATTEMPT, MAX_CHUNK, MODEL_ID, POLL

LOGGER = logging.getLogger(__name__)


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

    @staticmethod
    def _names(value):
        if value is None:
            return []
        if (not isinstance(value, list) or len(value) > 64
                or any(not isinstance(name, str) or not ARTIFACT.fullmatch(name) for name in value)
                or len(set(value)) != len(value)):
            raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
        return list(value)

    @staticmethod
    def _workspace_file(workspace, folder, name):
        if not ARTIFACT.fullmatch(name):
            raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
        root = (Path(workspace) / folder).resolve()
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
        return path

    async def upload_input(self, name, offset, content):
        if not ARTIFACT.fullmatch(name) or not content or len(content) > MAX_CHUNK:
            raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
        port, workspace = await self.local()
        path = self._workspace_file(workspace, "input", name)
        received = path.stat().st_size if path.is_file() else 0
        if offset > received:
            raise web.HTTPConflict(reason="WORKER_INPUT_CONFLICT")
        if offset < received:
            with path.open("rb") as stream:
                stream.seek(offset)
                if offset + len(content) > received or stream.read(len(content)) != content:
                    raise web.HTTPConflict(reason="WORKER_INPUT_CONFLICT")
            return {"name": name, "received_bytes": received}
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as stream:
            stream.write(content)
        return {"name": name, "received_bytes": offset + len(content)}

    async def _remove_inputs(self, names):
        if not names:
            return
        try:
            _, workspace = await self.local()
        except (OSError, RuntimeError, web.HTTPException, TimeoutError):
            return
        for name in names:
            try:
                self._workspace_file(workspace, "input", name).unlink(missing_ok=True)
            except (OSError, ValueError, web.HTTPException):
                pass

    @staticmethod
    def _input_names(body):
        names = body.get("inputs") if isinstance(body, dict) else None
        if not isinstance(names, list):
            return []
        return [name for name in names if isinstance(name, str) and ARTIFACT.fullmatch(name)]

    async def start(self, attempt, body):
        path = self._path(attempt)
        failure = None
        async with self.lock:
            record = self._read(path)
            if record:
                if record.get("fence") != body.get("fence"):
                    raise web.HTTPConflict(reason="WORKER_FENCE_CONFLICT")
                return record
            try:
                graph = body.get("parameters")
                fence = body.get("fence")
                inputs = self._names(body.get("inputs"))
                artifacts = self._names(body.get("artifacts"))
                if not isinstance(graph, dict) or not graph:
                    raise web.HTTPUnprocessableEntity(reason="WORKER_PARAMETERS_INVALID")
                if type(fence) is not int or not MODEL_ID.fullmatch(str(body.get("model_id") or "")):
                    raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
                record = {"attempt_id": attempt, "task_id": body.get("task_id"), "fence": fence,
                          "model_id": body["model_id"], "status": "running", "progress": {"percent": 0.0},
                          "result": {}, "stopped": False, "cancel_requested": False, "artifacts": artifacts}
                self._write(path, record)
                self.pending[attempt] = record
                self.tasks[attempt] = asyncio.create_task(
                    self._run(path, record, graph, body.get("transfer_id"), inputs, artifacts))
                return record
            except Exception as error:
                failure = error
        if failure is not None:
            await self._remove_inputs(self._input_names(body))
            raise failure

    async def _run(self, path, record, graph, transfer_id, inputs=(), artifacts=()):
        port = None
        prompt_id = None
        workspace = None
        try:
            if self.select_weights is not None:
                await self.select_weights(transfer_id)
            port, workspace = await self.local()
            prompt_id = await self._submit(port, graph)
            record["prompt_id"] = prompt_id
            self._write(path, record)
            while True:
                await asyncio.sleep(POLL)
                entry = await self._history(port, prompt_id, bool(artifacts))
                if entry is None:
                    continue
                record["status"], result = entry
                files = self._collect(workspace, result.get("images") or [], artifacts) if record["status"] == "succeeded" else {}
                if artifacts and record["status"] == "succeeded" and any(name not in files for name in artifacts):
                    raise RuntimeError("remote output is missing")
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
            if inputs and workspace is None:
                try:
                    _, workspace = await self.local()
                except (OSError, RuntimeError, web.HTTPException, TimeoutError):
                    workspace = None
            if workspace is not None:
                for name in inputs:
                    try:
                        self._workspace_file(workspace, "input", name).unlink(missing_ok=True)
                    except (OSError, ValueError, web.HTTPException):
                        pass
                if record.get("status") != "succeeded":
                    for name in record.get("artifacts") or artifacts:
                        try:
                            self._workspace_file(workspace, "output", name).unlink(missing_ok=True)
                        except (OSError, ValueError, web.HTTPException):
                            pass
            record["stopped"] = await self._stopped(port, prompt_id)
            if record["cancel_requested"]:
                record["status"] = "cancelled"
            self._write(path, record)
            self.pending.pop(record["attempt_id"], None)

    @staticmethod
    def _collect(workspace, images, artifacts=()):
        files = {}
        for index, image in enumerate(images):
            path = Path(workspace) / "output" / image.get("subfolder", "") / image.get("filename", "")
            if not path.is_file():
                continue
            name = f"image_{index:02d}{path.suffix}"
            files[name] = {"path": str(path), "size": path.stat().st_size, "sha256": _sha256(path)}
        for name in artifacts:
            path = Executions._workspace_file(workspace, "output", name)
            if not path.is_file():
                continue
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

    async def delete_output(self, attempt, file_id):
        record = self._read(self._path(attempt))
        files = self._read(self._files(attempt))
        if (record.get("status") != "succeeded" or record.get("stopped") is not True
                or file_id not in (record.get("artifacts") or [])):
            raise web.HTTPNotFound(reason="WORKER_OUTPUT_NOT_FOUND")
        entry = files.get(file_id)
        if entry:
            Path(entry["path"]).unlink(missing_ok=True)
        return {"file_id": file_id, "deleted": True}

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

    async def _history(self, port, prompt_id, allow_no_images=False):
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
        if status.get("status_str") != "success" or (not images and not allow_no_images):
            return "failed", {"error": "Local execution failed"}
        return "succeeded", {"images": images}
