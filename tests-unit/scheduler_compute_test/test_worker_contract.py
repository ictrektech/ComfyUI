"""The worker side of the V-Scheduler contract that ComfyUI implements in a node."""

import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

pytestmark = pytest.mark.asyncio

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.mkdtemp(prefix="comfyui-scheduler-"))
SHARED = WORK / "shared"
DATA = WORK / "data"
WORKSPACE = WORK / "workspace"
for directory in (SHARED, DATA, WORKSPACE / "output", WORKSPACE / "input"):
    directory.mkdir(parents=True, exist_ok=True)

os.environ.setdefault("VOS_USERINFO_URL", "http://127.0.0.1:1")
os.environ["COMFYUI_DATA_DIR"] = str(DATA)
os.environ["COMFYUI_MODEL_INDEX"] = str(WORK / "projection")
os.environ["COMFYUI_MODEL_HUB_MOUNT"] = str(SHARED)
os.environ["COMFYUI_MODEL_HUB_URL"] = "http://127.0.0.1:1"

sys.path.insert(0, str(ROOT))

import vos.scheduler as scheduler  # noqa: E402

TOKEN = "a" * 64
DRIVE = "b" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}
GRAPH = {"1": {"class_type": "KSampler", "inputs": {"seed": 1}}}
PIXELS = b"\x89PNG\r\n\x1a\n" + b"0" * 40


def attempt():
    return str(uuid.uuid4())


@pytest.fixture(autouse=True)
def clean_state():
    """Each test gets a fresh attempt store and weight-transfer directory."""
    shutil.rmtree(DATA / "scheduler", ignore_errors=True)
    shutil.rmtree(DATA / "weight-transfers", ignore_errors=True)
    yield


def weight_file():
    path = SHARED / "export" / "hf" / "Org" / "demo" / "current" / "model.safetensors"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"weights" * 100)
    return path


def shared_manifest(path, model_id="demo-model"):
    return {"model_id": model_id, "source": "shared", "files": [{
        "file_id": "model", "path": path.name, "size_bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "shared_path": "export/hf/Org/demo/current/model.safetensors"}]}


class FakeComfy:
    """Stand-in for the local ComfyUI the worker drives."""

    def __init__(self, image):
        self.image = image
        self.interrupts = 0
        self.fail = False
        self.no_images = False

    async def handle(self, request):
        if request.path == "/prompt":
            return web.json_response({"prompt_id": "p1"})
        if request.path == "/history/p1":
            if self.fail:
                return web.json_response({"p1": {"status": {"completed": False, "status_str": "error"}}})
            outputs = {} if self.no_images else {"7": {"images": [{"filename": self.image.name,
                                                                   "subfolder": "", "type": "output"}]}}
            return web.json_response({"p1": {
                "status": {"completed": True, "status_str": "success"},
                "outputs": outputs}})
        if request.path == "/queue":
            return web.json_response({"queue_running": [], "queue_pending": []})
        if request.path == "/interrupt":
            self.interrupts += 1
            return web.json_response({})
        raise web.HTTPNotFound()


class Worker:
    def __init__(self, comfy, upstream, executions, transfers):
        self.comfy = comfy
        self.upstream = upstream
        self.executions = executions
        self.transfers = transfers
        self.client = None

    async def stop(self):
        for task in list(self.executions.tasks.values()):
            task.cancel()
        await asyncio.gather(*self.executions.tasks.values(), return_exceptions=True)
        await self.client.close()
        await self.upstream.close()


async def make_worker(models):
    image = WORKSPACE / "output" / "shot.png"
    image.write_bytes(PIXELS)
    comfy = FakeComfy(image)
    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", comfy.handle)
    upstream = TestServer(application)
    await upstream.start_server()

    async def local():
        return upstream.port, WORKSPACE

    async def catalog():
        return models

    transfers = scheduler.Transfers(DATA / "weight-transfers", SHARED)
    executions = scheduler.Executions(DATA / "scheduler", local)
    app = web.Application()
    scheduler.install(app, transfers, executions, catalog, TOKEN, drive_token=DRIVE)
    client = TestClient(TestServer(app))
    await client.start_server()
    worker = Worker(comfy, upstream, executions, transfers)
    worker.client = client
    return worker


async def test_rejects_missing_channel_token():
    worker = await make_worker({})
    try:
        assert (await worker.client.get("/scheduler/capabilities")).status == 401
        assert (await worker.client.get("/scheduler/model-hub")).status == 401
    finally:
        await worker.stop()


async def test_capabilities_describe_protocol_and_models():
    worker = await make_worker({"demo-model": {"model_id": "hf://Org/demo"}})
    try:
        body = await (await worker.client.get("/scheduler/capabilities", headers=AUTH)).json()
        assert body["protocol_version"] == 1
        assert body["weight_model_delete"] is True
        assert body["async_models"] == [{"id": "demo-model", "task_type": scheduler.TASK_TYPE}]
        assert body["execution_settings"]
    finally:
        await worker.stop()


async def test_worker_advertises_only_verified_transfers():
    path = weight_file()
    transfers = scheduler.Transfers(DATA / "weight-transfers", SHARED)
    receipt = transfers.create(shared_manifest(path))
    assert transfers.models() == {}
    transfers.complete(receipt["transfer_id"])
    assert list(transfers.models()) == ["demo-model"]


async def test_model_hub_reports_share_state():
    worker = await make_worker({})
    try:
        body = await (await worker.client.get("/scheduler/model-hub", headers=AUTH)).json()
        assert body["state"] == "ready"
    finally:
        await worker.stop()


async def test_transfer_without_file_manifest_is_rejected():
    worker = await make_worker({})
    try:
        response = await worker.client.post("/scheduler/transfers", headers=AUTH,
                                            json={"model_id": "demo", "files": []})
        assert response.status == 422
    finally:
        await worker.stop()


async def test_copy_resumes_and_projects_the_registered_file(tmp_path):
    transfers = scheduler.Transfers(tmp_path / "transfers", SHARED)
    data = b"verified model file"
    manifest = {"model_id": "demo-model", "files": [{
        "file_id": "checkpoint", "path": "demo.safetensors",
        "runtime_path": "checkpoints/demo.safetensors", "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }]}
    transfer = transfers.create(manifest)["transfer_id"]
    assert transfers.write(transfer, "checkpoint", 0, data[:6]) == {"received_bytes": 6}
    assert transfers.create(manifest)["files"][0]["received_bytes"] == 6
    assert transfers.write(transfer, "checkpoint", 6, data[6:]) == {"received_bytes": len(data)}
    assert transfers.complete(transfer)["verified"]
    assert transfers.verified_links(transfer)[Path("checkpoints/demo.safetensors")].read_bytes() == data


async def test_transfer_verifies_then_deletes():
    path = weight_file()
    worker = await make_worker({})
    try:
        receipt = await (await worker.client.post("/scheduler/transfers", headers=AUTH,
                                                 json=shared_manifest(path))).json()
        assert receipt["verified"] is False
        verified = await (await worker.client.post(
            f"/scheduler/transfers/{receipt['transfer_id']}/complete", headers=AUTH)).json()
        assert verified["verified"] is True
        again = await (await worker.client.get(
            f"/scheduler/transfers/{receipt['transfer_id']}", headers=AUTH)).json()
        assert again["verified"] is True
        removed = await (await worker.client.delete(
            "/scheduler/transfers/models/demo-model", headers=AUTH)).json()
        assert removed["deleted_transfers"] == 1
    finally:
        await worker.stop()


async def test_transfer_rejects_wrong_checksum():
    path = weight_file()
    manifest = shared_manifest(path)
    manifest["files"][0]["sha256"] = "b" * 64
    worker = await make_worker({})
    try:
        receipt = await (await worker.client.post("/scheduler/transfers", headers=AUTH,
                                                 json=manifest)).json()
        response = await worker.client.post(
            f"/scheduler/transfers/{receipt['transfer_id']}/complete", headers=AUTH)
        assert response.status == 422
    finally:
        await worker.stop()


async def test_unknown_transfer_is_not_found():
    worker = await make_worker({})
    try:
        assert (await worker.client.get(
            f"/scheduler/transfers/{'d' * 64}", headers=AUTH)).status == 404
    finally:
        await worker.stop()


async def test_execution_runs_and_serves_output():
    attempt_id = attempt()
    worker = await make_worker({"demo-model": {"model_id": "hf://Org/demo"}})
    try:
        started = await (await worker.client.post(
            f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "demo-model",
                  "parameters": GRAPH})).json()
        assert started["status"] == "running"
        assert started["progress"] == {"percent": 0.0}
        await asyncio.sleep(1.4)
        state = await (await worker.client.post(
            f"/scheduler/executions/{attempt_id}/inspect", headers=AUTH, json={})).json()
        assert state["status"] == "succeeded"
        assert state["stopped"] is True
        assert state["progress"] == {"percent": 1.0}
        assert state["result"]["outputs"] == ["image_00.png"]
        chunk = await (await worker.client.get(
            f"/scheduler/executions/{attempt_id}/outputs/image_00.png?offset=0", headers=AUTH)).json()
        assert chunk["size_bytes"] == len(PIXELS)
        assert len(__import__("base64").b64decode(chunk["data_b64"])) == len(PIXELS)
    finally:
        await worker.stop()


async def test_inspect_normalizes_saved_numeric_progress():
    attempt_id = attempt()
    worker = await make_worker({})
    try:
        path = worker.executions._path(attempt_id)
        worker.executions._write(path, {"status": "succeeded", "stopped": True, "progress": 0})
        response = await worker.client.post(
            f"/scheduler/executions/{attempt_id}/inspect", headers=AUTH, json={})
        assert (await response.json())["progress"] == {"percent": 1.0}
    finally:
        await worker.stop()


async def test_workflow_error_reports_terminal_failure():
    attempt_id = attempt()
    worker = await make_worker({"demo-model": {"model_id": "hf://Org/demo"}})
    try:
        worker.comfy.fail = True
        await worker.client.post(f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "demo-model", "parameters": GRAPH})
        await asyncio.wait_for(worker.executions.tasks[attempt_id], timeout=2)
        response = await worker.client.post(
            f"/scheduler/executions/{attempt_id}/inspect", headers=AUTH, json={})
        state = await response.json()
        assert state["status"] == "failed" and state["stopped"] is True
        assert state["result"]["outputs"] == []
    finally:
        await worker.stop()


async def test_execution_rejects_conflicting_fence():
    attempt_id = attempt()
    worker = await make_worker({})
    try:
        await worker.client.post(f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
                                 json={"task_id": "t1", "fence": 1, "model_id": "demo-model",
                                       "parameters": GRAPH})
        response = await worker.client.post(
            f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 2, "model_id": "demo-model", "parameters": GRAPH})
        assert response.status == 409
    finally:
        await worker.stop()


async def test_execution_rejects_empty_parameters():
    worker = await make_worker({})
    try:
        response = await worker.client.post(
            f"/scheduler/executions/{attempt()}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "demo-model", "parameters": {}})
        assert response.status == 422
    finally:
        await worker.stop()


async def test_output_missing_before_success():
    worker = await make_worker({})
    try:
        assert (await worker.client.get(
            f"/scheduler/executions/{attempt()}/outputs/image_00.png?offset=0",
            headers=AUTH)).status == 404
    finally:
        await worker.stop()


async def test_cancel_interrupts_the_local_run():
    attempt_id = attempt()
    worker = await make_worker({})
    try:
        await worker.client.post(f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
                                 json={"task_id": "t1", "fence": 1, "model_id": "demo-model",
                                       "parameters": GRAPH})
        state = await (await worker.client.post(
            f"/scheduler/executions/{attempt_id}/cancel", headers=AUTH, json={"fence": 1})).json()
        assert state["cancel_requested"] is True
        assert worker.comfy.interrupts >= 1
    finally:
        await worker.stop()


async def test_model_identifier_is_scheduler_safe():
    assert scheduler.model_identifier(
        {"access_path": "/data/export/hf/Comfy-Org/lotus/current"}) == "hf-comfy-org-lotus"
    assert scheduler.model_identifier({"access_path": "", "model_id": "x"}).startswith("model-")


async def test_worker_config_selects_only_comfyui():
    os.environ.pop(scheduler.CONFIG_ENV, None)
    assert scheduler.worker_config() is None
    encode = __import__("base64").b64encode
    os.environ[scheduler.CONFIG_ENV] = encode(
        json.dumps({"mode": "application-backend-v1", "application": "other"}).encode()).decode()
    try:
        assert scheduler.worker_config() is None
        os.environ[scheduler.CONFIG_ENV] = encode(
            json.dumps({"mode": "application-backend-v1", "application": "comfyui"}).encode()).decode()
        assert scheduler.worker_config()["application"] == "comfyui"
    finally:
        os.environ.pop(scheduler.CONFIG_ENV, None)


async def test_deployment_owner_drives_its_worker_with_the_drive_credential():
    worker = await make_worker({})
    attempt_id = attempt()
    try:
        assert (await worker.client.get("/scheduler/capabilities",
                                        headers={"Authorization": "Bearer " + DRIVE})).status == 200
        started = await worker.client.post(f"/scheduler/executions/{attempt_id}/start",
                                          headers={"Authorization": "Bearer " + DRIVE},
                                          json={"task_id": attempt_id, "fence": 0,
                                                "model_id": "graph", "parameters": {"1": {}}})
        assert started.status == 200
        await asyncio.wait_for(worker.executions.tasks[attempt_id], timeout=2)
        inspected = await worker.client.post(f"/scheduler/executions/{attempt_id}/inspect",
                                            headers={"Authorization": "Bearer " + DRIVE}, json={})
        body = await inspected.json()
        assert body["status"] == "succeeded" and body["stopped"] is True
        assert body["result"]["outputs"] == ["image_00.png"]
        image = await worker.client.get(
            f"/scheduler/executions/{attempt_id}/outputs/image_00.png?offset=0",
            headers={"Authorization": "Bearer " + DRIVE})
        assert image.status == 200 and (await image.json())["size_bytes"] == len(PIXELS)
    finally:
        await worker.stop()


async def test_drive_credential_is_rejected_when_the_deployment_has_none():
    worker = await make_worker({})
    try:
        assert (await worker.client.get("/scheduler/capabilities",
                                        headers={"Authorization": "Bearer " + "c" * 64})).status == 401
    finally:
        await worker.stop()


async def test_subgraph_uploads_inputs_and_collects_artifacts():
    attempt_id = attempt()
    worker = await make_worker({})
    artifact = WORKSPACE / "output" / "vos_out_0.pt"
    artifact.write_bytes(b"result")
    worker.comfy.no_images = True
    try:
        uploaded = await (await worker.client.put(
            "/scheduler/inputs/vos_in_0.pt?offset=0", headers=AUTH, data=b"input")).json()
        assert uploaded["received_bytes"] == len(b"input")
        assert (WORKSPACE / "input" / "vos_in_0.pt").read_bytes() == b"input"
        await worker.client.post(f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "graph", "parameters": GRAPH,
                  "inputs": ["vos_in_0.pt"], "artifacts": ["vos_out_0.pt"]})
        await asyncio.wait_for(worker.executions.tasks[attempt_id], timeout=2)
        state = await (await worker.client.post(
            f"/scheduler/executions/{attempt_id}/inspect", headers=AUTH, json={})).json()
        assert state["status"] == "succeeded"
        assert state["result"]["outputs"] == ["vos_out_0.pt"]
        chunk = await (await worker.client.get(
            f"/scheduler/executions/{attempt_id}/outputs/vos_out_0.pt?offset=0", headers=AUTH)).json()
        assert __import__("base64").b64decode(chunk["data_b64"]) == b"result"
        assert not (WORKSPACE / "input" / "vos_in_0.pt").exists()
        deleted = await worker.client.delete(
            f"/scheduler/executions/{attempt_id}/outputs/vos_out_0.pt", headers=AUTH)
        assert deleted.status == 200
        assert not artifact.exists()
    finally:
        artifact.unlink(missing_ok=True)
        await worker.stop()


async def test_subgraph_rejects_unsafe_artifact_names():
    worker = await make_worker({})
    try:
        response = await worker.client.post(
            f"/scheduler/executions/{attempt()}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "graph", "parameters": GRAPH,
                  "artifacts": ["../escape.pt"]})
        assert response.status == 422
        response = await worker.client.put(
            "/scheduler/inputs/bad%2Fname.pt?offset=0", headers=AUTH, data=b"x")
        assert response.status in (404, 422)
    finally:
        await worker.stop()


async def test_subgraph_reports_missing_artifact_failure():
    attempt_id = attempt()
    worker = await make_worker({})
    worker.comfy.no_images = True
    try:
        await worker.client.post(f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "graph", "parameters": GRAPH,
                  "artifacts": ["vos_missing.pt"]})
        await asyncio.wait_for(worker.executions.tasks[attempt_id], timeout=2)
        state = await (await worker.client.post(
            f"/scheduler/executions/{attempt_id}/inspect", headers=AUTH, json={})).json()
        assert state["status"] == "failed"
    finally:
        await worker.stop()


async def test_subgraph_start_failure_cleans_uploaded_input():
    worker = await make_worker({})
    try:
        uploaded = await worker.client.put(
            "/scheduler/inputs/vos_in_0.pt?offset=0", headers=AUTH, data=b"input")
        assert uploaded.status == 200
        assert (WORKSPACE / "input" / "vos_in_0.pt").is_file()
        response = await worker.client.post(
            f"/scheduler/executions/{attempt()}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "graph", "parameters": {},
                  "inputs": ["vos_in_0.pt"]})
        assert response.status == 422
        assert not (WORKSPACE / "input" / "vos_in_0.pt").exists()
    finally:
        await worker.stop()


async def test_subgraph_failed_run_removes_artifacts():
    artifact = WORKSPACE / "output" / "vos_failed_0.pt"
    artifact.write_bytes(b"partial")
    attempt_id = attempt()
    worker = await make_worker({})
    worker.comfy.fail = True
    try:
        await worker.client.post(f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "graph", "parameters": GRAPH,
                  "artifacts": ["vos_failed_0.pt"]})
        await asyncio.wait_for(worker.executions.tasks[attempt_id], timeout=2)
        state = await (await worker.client.post(
            f"/scheduler/executions/{attempt_id}/inspect", headers=AUTH, json={})).json()
        assert state["status"] == "failed"
        assert not artifact.exists()
    finally:
        artifact.unlink(missing_ok=True)
        await worker.stop()


async def test_subgraph_start_accepts_large_graph():
    attempt_id = attempt()
    worker = await make_worker({})
    try:
        graph = {"1": {"class_type": "Fixture", "inputs": {"text": "x" * 70000}}}
        response = await worker.client.post(
            f"/scheduler/executions/{attempt_id}/start", headers=AUTH,
            json={"task_id": "t1", "fence": 1, "model_id": "graph", "parameters": graph})
        assert response.status == 200
        await asyncio.wait_for(worker.executions.tasks[attempt_id], timeout=2)
        state = await (await worker.client.post(
            f"/scheduler/executions/{attempt_id}/inspect", headers=AUTH, json={})).json()
        assert state["status"] == "succeeded"
    finally:
        await worker.stop()
