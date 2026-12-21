"""The compute panel routes and the V-Scheduler control-plane client."""

import asyncio
import base64
import json
import os
import re
import stat
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

pytestmark = pytest.mark.asyncio

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.mkdtemp(prefix="comfyui-compute-"))
DATA = WORK / "data"
SHARED = WORK / "shared"
DATA.mkdir(parents=True, exist_ok=True)
SHARED.mkdir(parents=True, exist_ok=True)

os.environ.setdefault("VOS_USERINFO_URL", "http://127.0.0.1:1")
os.environ["COMFYUI_DATA_DIR"] = str(DATA)
os.environ["COMFYUI_MODEL_INDEX"] = str(WORK / "projection")
os.environ["COMFYUI_MODEL_HUB_MOUNT"] = str(SHARED)
os.environ["COMFYUI_MODEL_HUB_URL"] = "http://127.0.0.1:1"
os.environ.pop("COMFYUI_SCHEDULER_URL", None)
os.environ.pop("COMFYUI_SCHEDULER_TOKEN", None)

sys.path.insert(0, str(ROOT))

import vos.gateway as gateway  # noqa: E402
import vos.scheduler as scheduler  # noqa: E402

TOKEN = "a" * 64
DEPLOYMENT = "a" * 32
DRIVE_TOKEN = "d" * 64
DRIVE_URL = "http://127.0.0.1:1"
PREFIX = "/app/com.ictrek.comfyui/compute"
CONTROL = {"state": "ok", "requests": []}


STUDIO_MODELS = [
    {"key": "sd-turbo", "name": "SD Turbo", "description": "fast", "family": "sd-turbo",
     "capabilities": ["txt2img"], "source": "hf", "status": "ready", "size": 860,
     "sources": [{"source": "hf", "model_id": "stabilityai/sd-turbo", "files": ["sd_turbo.safetensors"]}],
     "runtime": {"defaults": {"steps": 4}}},
    {"key": "flux-dev", "name": "Flux Dev", "family": "flux-dev", "capabilities": ["txt2img"],
     "source": "hf", "status": "missing",
     "sources": [{"source": "hf", "model_id": "black-forest-labs/FLUX.1-dev", "files": ["flux1-dev.safetensors"]}],
     "variants": [{"id": "q4", "name": "Q4", "source": "ms", "status": "missing",
                   "sources": [{"source": "ms", "model_id": "org/flux", "files": ["flux-q4.gguf"]}]}]},
    {"key": "v-router/foo", "name": "foo", "family": "V-Router", "capabilities": ["txt2img"],
     "source": "v-router", "status": "ready", "sources": []},
]


async def control(request):
    CONTROL["requests"].append((request.method, request.path, await request.text()))
    if request.path == "/api/v1/models" and request.headers.get("X-Vos-Sub"):
        return web.json_response(CONTROL.get("studio_models", STUDIO_MODELS))
    if request.path == "/api/v1/models/pull" and request.method == "POST":
        return web.json_response({"task_id": "task-1"})
    if request.path.startswith("/api/v1/models"):
        # The Model Hub is read without the Scheduler credential.
        if request.path.endswith("repository-files"):
            return web.json_response({"files": [{"path": "model.safetensors", "size": 700,
                                                "sha256": "e" * 64}]})
        return web.json_response([{"model_id": "hf://Org/demo", "status": "ready",
                                  "access_path": "/data/export/hf/Org/demo/current"}])
    if request.headers.get("Authorization") != "Bearer " + TOKEN:
        return web.json_response({"code": "UNAUTHENTICATED"}, status=401)
    state = CONTROL["state"]
    if request.path == "/managed-nodes":
        items = [] if state == "no_nodes" else [
            {"id": "node-1", "profile": "amd-cuda", "name": "gpu"},
            {"id": "node-2", "profile": "amd-thor", "name": "other-profile"}]
        return web.json_response({"code": "OK", "data": {"items": items, "cluster_nodes": []}})
    if request.path.startswith("/backend-deployment-access/"):
        targets = [] if state == "no_targets" else [
            {"kind": "ssh", "id": "node-1", "profile": "amd-cuda"}]
        images = {} if state == "no_images" else {"amd-cuda": "registry/comfyui:amd"}
        return web.json_response({"code": "OK", "data": {
            "targets": targets, "images": images, "repositories": ["registry/comfyui"],
            "automatic": bool(images)}})
    if request.path == "/backend-deployments" and request.method == "GET":
        return web.json_response({"code": "OK", "data": {"items": [
            {"id": DEPLOYMENT, "app_id": "com.ictrek.comfyui", "state": "running",
             "target_kind": "ssh", "target_id": "node-1", "profile": "amd-cuda",
             "endpoint": CONTROL.get("endpoint", DRIVE_URL),
             "config": {"application": "comfyui", "drive_token": DRIVE_TOKEN}},
            {"id": "b" * 32, "app_id": "other", "state": "running"},
            {"id": "c" * 32, "app_id": "com.ictrek.comfyui", "state": "removed"},
            {"id": "d" * 32, "app_id": "com.ictrek.comfyui", "state": "deleting"}]}})
    if request.path == "/backend-deployments" and request.method == "POST":
        return web.json_response({"code": "OK", "data": {"id": DEPLOYMENT, "state": "pending"}})
    if request.path == f"/backend-deployments/{DEPLOYMENT}" and request.method == "DELETE":
        return web.json_response({"code": "OK", "data": {"id": DEPLOYMENT, "state": "deleting"}})
    if request.path in (f"/backend-deployments/{DEPLOYMENT}/start",
                        f"/backend-deployments/{DEPLOYMENT}/stop") and request.method == "POST":
        if state == "busy":
            return web.json_response({"code": "BACKEND_TASKS_ACTIVE"}, status=409)
        action = request.path.rsplit("/", 1)[1]
        return web.json_response({"code": "OK", "data": {
            "id": DEPLOYMENT, "state": "pending" if action == "start" else "stopping"}})
    raise web.HTTPNotFound()


class Setup:
    def __init__(self, client, admin=True):
        self.client = client
        self.admin = admin


async def build(admin=True):
    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", control)
    server = TestServer(application)
    await server.start_server()

    gateway.SCHEDULER.update(url=f"http://127.0.0.1:{server.port}", token=TOKEN, source="saved")
    gateway.config.HUB = f"http://127.0.0.1:{server.port}"
    gateway.config.IMAGE_STUDIO = f"http://127.0.0.1:{server.port}"
    CONTROL["state"] = "ok"
    CONTROL["requests"].clear()
    CONTROL.pop("studio_models", None)

    async def authenticate(_self, _request):
        return gateway.Login("subject", "token", 0.0, admin=admin)

    gateway.Gateway.authenticate = authenticate
    client = TestClient(TestServer(gateway.app()))
    await client.start_server()
    setup = Setup(client, admin)
    setup.server = server
    return setup


async def close(setup):
    await setup.client.close()
    await setup.server.close()


async def call(setup, method, path, body=None):
    request = getattr(setup.client, method)
    response = await (request(PREFIX + path, json=body) if body is not None
                      else request(PREFIX + path))
    text = await response.text()
    return response.status, (json.loads(text) if text.startswith(("{", "[")) else text)


async def test_remote_compute_modules_are_served_as_javascript():
    setup = await build()
    try:
        response = await setup.client.get(gateway.BASE + "remote-compute/entry.js")
        assert response.status == 200
        assert "javascript" in response.headers["Content-Type"]
        assert "selection.js" in await response.text()
        response = await setup.client.get(gateway.BASE + "remote-compute/package.json")
        assert response.status == 404
    finally:
        await close(setup)


async def test_credential_status_never_returns_the_token():
    setup = await build()
    try:
        gateway.reload_scheduler_credentials()
        status, body = await call(setup, "get", "/credential")
        assert status == 200
        assert body["configured"] is False
        assert "token" not in body
    finally:
        await close(setup)


async def test_saving_credentials_applies_immediately():
    setup = await build()
    try:
        status, body = await call(setup, "put", "/credential",
                                  {"url": "http://v-scheduler:38120/api/v1", "token": "b" * 64})
        assert status == 200
        assert body["source"] == "saved"
        assert "token" not in body
        assert gateway.SCHEDULER["token"] == "b" * 64
        mode = stat.S_IMODE(gateway.SCHEDULER_FILE.stat().st_mode)
        assert mode == 0o600
        saved = json.loads(gateway.SCHEDULER_FILE.read_text())
        assert saved == {"url": "http://v-scheduler:38120/api/v1", "token": "b" * 64}
    finally:
        gateway.SCHEDULER_FILE.unlink(missing_ok=True)
        gateway.reload_scheduler_credentials()
        await close(setup)


async def test_saving_rejects_bad_url_and_short_token():
    setup = await build()
    try:
        gateway.reload_scheduler_credentials()
        assert (await call(setup, "put", "/credential",
                           {"url": "ftp://host", "token": "c" * 64}))[0] == 422
        assert (await call(setup, "put", "/credential",
                           {"url": "http://host/api", "token": "c" * 8}))[0] == 422
        assert gateway.SCHEDULER["token"] == ""
    finally:
        gateway.SCHEDULER_FILE.unlink(missing_ok=True)
        gateway.reload_scheduler_credentials()
        await close(setup)


@pytest.mark.parametrize("state,expected", [
    ("ok", None),
    ("no_nodes", "NO_NODES"),
    ("no_images", "NO_PUBLISHED_IMAGES"),
    ("no_targets", "NO_MATCHING_NODES"),
])
async def test_diagnose_reports_the_first_blocking_cause(state, expected):
    setup = await build()
    try:
        CONTROL["state"] = state
        status, body = await call(setup, "post", "/credential/test")
        assert status == 200
        if expected is None:
            assert body["ok"] is True and body["code"] == "OK"
        else:
            assert body["ok"] is False and body["code"] == expected
    finally:
        await close(setup)


async def test_diagnose_reports_rejected_token_and_unreachable_host():
    setup = await build()
    try:
        gateway.SCHEDULER["token"] = "z" * 64
        assert (await call(setup, "post", "/credential/test"))[1]["code"] == "UNAUTHENTICATED"
        gateway.SCHEDULER["token"] = TOKEN
        gateway.SCHEDULER["url"] = "http://127.0.0.1:1"
        assert (await call(setup, "post", "/credential/test"))[1]["code"] == "UNREACHABLE"
    finally:
        await close(setup)


async def test_nodes_only_lists_targets_with_a_published_image():
    setup = await build()
    try:
        status, body = await call(setup, "get", "/nodes")
        assert status == 200
        assert [row["id"] for row in body["nodes"]] == ["node-1"]
        assert body["nodes"][0]["image"] == "registry/comfyui:amd"
        assert [row["id"] for row in body["deployments"]] == [DEPLOYMENT]
        assert body["deployments"][0]["target_name"] == "gpu"
        # The panel never reports registered models: the deployment owns no catalog.
        assert "registered_models" not in body["deployments"][0]
    finally:
        await close(setup)


async def test_the_panel_has_no_model_registration_route():
    setup = await build()
    try:
        assert (await call(setup, "get", "/models"))[0] == 404
        assert (await call(setup, "post", "/models",
                           {"deployment_id": DEPLOYMENT, "model_id": "hf://Org/demo"}))[0] == 404
    finally:
        await close(setup)


async def test_deploy_sends_the_published_image_and_channel_mode():
    setup = await build()
    try:
        status, body = await call(setup, "post", "/deployments",
                                  {"kind": "ssh", "node_id": "node-1"})
        assert status == 200
        assert body["id"] == DEPLOYMENT
        sent = [json.loads(text) for method, path, text in CONTROL["requests"]
                if method == "POST" and path == "/backend-deployments"]
        assert sent[0]["target"] == {"kind": "ssh", "id": "node-1", "profile": "amd-cuda"}
        assert sent[0]["image"] == "registry/comfyui:amd"
        assert sent[0]["container_port"] == 8188
        config = sent[0]["config"]
        assert {key: config[key] for key in ("mode", "application", "profile")} == {
            "mode": "application-backend-v1", "application": "comfyui", "profile": "amd-cuda"}
        # The worker credential is derived from the stable request key, so retries reuse it.
        assert re.fullmatch(r"[0-9a-f]{64}", config["drive_token"])
    finally:
        await close(setup)


async def test_deploy_refuses_an_unapproved_node():
    setup = await build()
    try:
        status, body = await call(setup, "post", "/deployments",
                                  {"kind": "ssh", "node_id": "missing"})
        assert status == 403
        assert body["code"] == "NODE_NOT_APPROVED"
    finally:
        await close(setup)


async def test_remove_rejects_a_malformed_deployment_id():
    setup = await build()
    try:
        assert (await call(setup, "delete", "/deployments/not-an-id"))[0] == 400
        status, body = await call(setup, "delete", f"/deployments/{DEPLOYMENT}")
        assert status == 200 and body["state"] == "deleting"
    finally:
        await close(setup)


async def test_start_and_stop_are_forwarded_as_post_actions():
    setup = await build()
    try:
        status, body = await call(setup, "post", f"/deployments/{DEPLOYMENT}/stop")
        assert status == 200 and body["state"] == "stopping"
        status, body = await call(setup, "post", f"/deployments/{DEPLOYMENT}/start")
        assert status == 200 and body["state"] == "pending"
        sent = [path for method, path, _ in CONTROL["requests"] if method == "POST"]
        assert sent == [f"/backend-deployments/{DEPLOYMENT}/stop",
                        f"/backend-deployments/{DEPLOYMENT}/start"]
    finally:
        await close(setup)


async def test_change_rejects_unknown_action_and_malformed_id():
    setup = await build()
    try:
        assert (await call(setup, "post", f"/deployments/{DEPLOYMENT}/restart"))[0] == 400
        assert (await call(setup, "post", "/deployments/not-an-id/start"))[0] == 400
    finally:
        await close(setup)


async def test_stop_passes_the_scheduler_business_code_through():
    setup = await build()
    try:
        CONTROL["state"] = "busy"
        status, body = await call(setup, "post", f"/deployments/{DEPLOYMENT}/stop")
        assert status == 409
        assert body["code"] == "BACKEND_TASKS_ACTIVE"
    finally:
        await close(setup)


async def test_non_admin_cannot_read_credentials():
    setup = await build(admin=False)
    try:
        assert (await call(setup, "get", "/credential"))[0] == 403
    finally:
        await close(setup)


async def test_client_placements_skip_other_applications_and_stopped_rows():
    setup = await build()
    try:
        client = scheduler.Client(gateway.SCHEDULER["url"], TOKEN)
        async with client.session() as session:
            rows = await client.deployments(session, "com.ictrek.comfyui")
        assert [row["id"] for row in rows] == [DEPLOYMENT]
    finally:
        await close(setup)


async def test_placements_are_running_deployments_with_their_drive_credential():
    setup = await build()
    try:
        client = scheduler.Client(gateway.SCHEDULER["url"], TOKEN)
        async with client.session() as session:
            rows = await client.placements(session, "com.ictrek.comfyui")
        assert [(row["deployment_id"], row["node_id"], row["node_name"]) for row in rows] == [
            (DEPLOYMENT, "node-1", "gpu")]
        assert rows[0]["drive_token"] == DRIVE_TOKEN and rows[0]["profile"] == "amd-cuda"
    finally:
        await close(setup)


async def test_run_drives_the_deployed_worker_and_returns_its_images():
    seen = {}

    async def worker_route(request):
        attempt = request.match_info["attempt"]
        path = request.path
        if request.headers.get("Authorization") != "Bearer " + DRIVE_TOKEN:
            return web.json_response({"reason": "UNAUTHORIZED"}, status=401)
        if path.endswith("/start"):
            seen["start"] = await request.json()
            return web.json_response({"attempt_id": attempt, "status": "running"})
        if path.endswith("/inspect"):
            return web.json_response({"attempt_id": attempt, "status": "succeeded", "stopped": True,
                                      "result": {"outputs": ["image_00.png"]}})
        if "/outputs/" in path:
            offset = int(request.query["offset"])
            payload = b"png"
            chunk = payload[offset:offset + 2]
            return web.json_response({"file_id": "image_00.png", "offset": offset, "size_bytes": len(payload),
                                      "sha256": "e" * 64, "data_b64": base64.b64encode(chunk).decode()})
        raise web.HTTPNotFound()

    application = web.Application()
    application.router.add_route("*", "/scheduler/executions/{attempt}/{tail:.*}", worker_route)
    server = TestServer(application)
    await server.start_server()
    setup = await build()
    try:
        CONTROL["endpoint"] = f"http://127.0.0.1:{server.port}"
        client = scheduler.Client(gateway.SCHEDULER["url"], TOKEN)
        async with client.session() as session:
            rows = await client.placements(session, "com.ictrek.comfyui")
            images = await client.run(rows[0], {"1": {"class_type": "Fixture"}}, 5)
        assert images == [b"png"]
        assert seen["start"]["parameters"] == {"1": {"class_type": "Fixture"}}
        assert seen["start"]["fence"] == 0
    finally:
        CONTROL.pop("endpoint")
        await close(setup)
        await server.close()


async def test_model_reader_runs_in_the_shared_mount_group():
    # NFSv4 grants weight access through the primary group only, so the reader
    # process must start in the mount's group rather than its own.
    assert gateway.shared_model_gid() == gateway.config.SHARED.stat().st_gid
    original = gateway.config.SHARED
    gateway.config.SHARED = Path(tempfile.mkdtemp()) / "absent"
    try:
        assert gateway.shared_model_gid() is None
    finally:
        gateway.config.SHARED = original


def test_master_origin_uses_the_internal_gateway_port_of_the_forwarded_host():
    # The public entrypoint is self-signed, so a node cannot POST its results there.
    request = type("Request", (), {
        "headers": {"X-Forwarded-Host": "10.0.0.9:1180"}, "host": "127.0.0.1:8188",
    })()
    assert gateway.Gateway.master_origin(request) == (
        f"http://10.0.0.9:{gateway.urlsplit(gateway.USERINFO).port}/app/com.ictrek.comfyui")


def test_bundled_nodes_points_the_distributed_master_at_the_editor_scope(tmp_path, monkeypatch):
    vendor = tmp_path / "vendor"
    pack = vendor / "ComfyUI-Distributed"
    pack.mkdir(parents=True)
    (pack / "gpu_config.json").write_text(json.dumps({"workers": [{"id": "kept"}]}))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    original = gateway.config.VOS
    gateway.config.VOS = type("Vos", (), {"__truediv__": lambda self, name: vendor})()
    gateway.config.PACKS = {"ComfyUI-GGUF": False, "ComfyUI-Distributed": True}
    monkeypatch.setattr(os, "chown", lambda *args: None)
    try:
        uid = os.getuid()
        nodes = gateway.Gateway.bundled_nodes(gateway.Gateway.__new__(gateway.Gateway), workspace, uid,
                                              "https://10.0.0.9:1180/app/com.ictrek.comfyui", "user@example")
        settings = json.loads((nodes / "ComfyUI-Distributed" / "gpu_config.json").read_text())
    finally:
        gateway.config.VOS = original
    assert settings["master"]["host"] == (
        "https://10.0.0.9:1180/app/com.ictrek.comfyui/editor/workspace/"
        + gateway.workspace_scope("user@example"))
    assert settings["workers"] == [{"id": "kept"}]


def test_distributed_callback_matches_a_running_workspace_scope():
    instance = gateway.Gateway.__new__(gateway.Gateway)
    instance.workers = {"user@example": object()}
    login = instance.distributed_callback(gateway.workspace_scope("user@example"))
    assert login.subject == "user@example"
    assert instance.distributed_callback("0" * 32) is None


async def test_distributed_result_post_reaches_the_editor_worker(monkeypatch):
    # A worker on another machine posts its images to the scope URL in its own
    # configuration, without a session or a bearer token.
    received = {}

    async def worker_api(request):
        received["path"] = request.path
        received["body"] = await request.text()
        return web.json_response({"status": "success"})

    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", worker_api)
    server = TestServer(application)
    await server.start_server()

    created = {}
    original_init = gateway.Gateway.__init__

    def init(self):
        original_init(self)
        created["gateway"] = self

    async def no_ready(_self, _worker):
        return None

    async def unauthorized(_self, _request):
        raise web.HTTPUnauthorized()

    async def no_refresh(_self, _http):
        return None

    async def no_stop(_self, _worker):
        return None

    monkeypatch.setattr(gateway.Gateway, "__init__", init)
    monkeypatch.setattr(gateway.Gateway, "ready", no_ready)
    monkeypatch.setattr(gateway.Gateway, "authenticate", unauthorized)
    monkeypatch.setattr(gateway.Downloads, "refresh", no_refresh)
    monkeypatch.setattr(gateway.Gateway, "stop", no_stop)
    client = TestClient(TestServer(gateway.app()))
    await client.start_server()
    try:
        scope = gateway.workspace_scope("subject")
        created["gateway"].workers["subject"] = type("Worker", (), {
            "port": server.port, "inflight": 0, "touched": 0.0, "ready": True,
            "process": type("Process", (), {"returncode": None})()})()
        response = await client.post(f"{gateway.EDITOR}workspace/{scope}/distributed/job_complete",
                                     data=b'{"image": "data"}')
        assert response.status == 200
        assert received == {"path": "/distributed/job_complete", "body": '{"image": "data"}'}
        stranger = await client.post(f"{gateway.EDITOR}workspace/{'0' * 32}/distributed/job_complete",
                                     data=b"{}")
        assert stranger.status == 401
        # The scope is a capability for results only: the rest of the pack's API needs a session.
        admin_call = await client.post(
            f"{gateway.EDITOR}workspace/{scope}/distributed/config/delete_worker", data=b'{"worker_id": "x"}')
        assert admin_call.status == 401
    finally:
        await client.close()
        await server.close()


def test_bundled_nodes_keeps_the_worker_list(tmp_path, monkeypatch):
    # The pack saves gpu_config.json inside its own copy, which changes that directory's mtime.
    vendor = tmp_path / "vendor"
    pack = vendor / "ComfyUI-Distributed"
    pack.mkdir(parents=True)
    (pack / "web").mkdir()
    (pack / "web" / "main.js").write_text("// pack")
    os.utime(pack / "web" / "main.js", (1, 1))  # a pack shipped long before the workspace exists
    os.utime(pack / "web", (1, 1))
    os.utime(pack, (1, 1))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    original = gateway.config.VOS
    gateway.config.VOS = type("Vos", (), {"__truediv__": lambda self, name: vendor})()
    gateway.config.PACKS = {"ComfyUI-GGUF": False, "ComfyUI-Distributed": True}
    monkeypatch.setattr(os, "chown", lambda *args: None)
    instance = gateway.Gateway.__new__(gateway.Gateway)
    origin = "http://10.0.0.9:1182/app/com.ictrek.comfyui"
    try:
        nodes = gateway.Gateway.bundled_nodes(instance, workspace, os.getuid(), origin, "user@example")
        config = nodes / "ComfyUI-Distributed" / "gpu_config.json"
        config.write_text(json.dumps({"master": {}, "workers": [{"id": "kept"}]}))
        gateway.Gateway.bundled_nodes(instance, workspace, os.getuid(), origin, "user@example")
        assert json.loads(config.read_text())["workers"] == [{"id": "kept"}]
        os.utime(pack / "web" / "main.js", (2, 2))  # a refreshed pack must still keep the user's workers
        gateway.Gateway.bundled_nodes(instance, workspace, os.getuid(), origin, "user@example")
        assert json.loads(config.read_text())["workers"] == [{"id": "kept"}]
    finally:
        gateway.config.VOS = original


async def test_distributed_workers_follow_running_deployments(tmp_path, monkeypatch):
    # A deployment keeps its port across recreation, so the entry follows the control plane instead.
    setup = await build()
    CONTROL["endpoint"] = "http://10.0.0.9:42967"
    workspace = tmp_path / "workspace"
    config = gateway.distributed_config(workspace)
    config.parent.mkdir(parents=True)
    managed = gateway.MANAGED_WORKER
    config.write_text(json.dumps({
        "master": {"host": "http://10.0.0.9:1182/app/com.ictrek.comfyui/editor/workspace/scope"},
        "workers": [{"id": "typed", "name": "typed", "host": "10.0.0.7", "port": 8188, "enabled": True},
                    {"id": managed + DEPLOYMENT, "name": "old", "host": "10.0.0.9", "port": 42209,
                     "enabled": False},
                    {"id": managed + "c" * 32, "name": "gone", "host": "10.0.0.9", "port": 1, "enabled": True}]}))
    monkeypatch.setattr(os, "chown", lambda *args: None)
    monkeypatch.setattr(gateway.Gateway, "workspace", lambda self, subject: (workspace, os.getuid()))
    try:
        await gateway.Gateway.distributed_workers(gateway.Gateway.__new__(gateway.Gateway), "subject")
    finally:
        await close(setup)
        CONTROL["endpoint"] = DRIVE_URL
    workers = json.loads(config.read_text())["workers"]
    assert [worker["id"] for worker in workers] == ["typed", managed + DEPLOYMENT]
    assert (workers[1]["name"], workers[1]["host"], workers[1]["port"]) == ("gpu", "10.0.0.9", 42967)
    assert workers[1]["type"] == "remote"
    assert workers[1]["enabled"] is False


async def test_distributed_workers_skip_a_workspace_without_the_pack(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(gateway.Gateway, "workspace", lambda self, subject: (workspace, os.getuid()))
    await gateway.Gateway.distributed_workers(gateway.Gateway.__new__(gateway.Gateway), "subject")
    assert not gateway.distributed_config(workspace).exists()


async def test_the_panel_refresh_syncs_the_distributed_worker_list(monkeypatch):
    seen = []

    async def record(_self, subject):
        seen.append(subject)

    monkeypatch.setattr(gateway.Gateway, "distributed_workers", record)
    setup = await build()
    try:
        status, _ = await call(setup, "get", "/nodes")
    finally:
        await close(setup)
    assert status == 200
    assert seen == ["subject"]


async def image_studio_call(setup, method, path, body=None):
    request = getattr(setup.client, method)
    headers = {"Sec-Fetch-Site": "same-origin"}
    response = await (request(gateway.BASE + "image-studio" + path, json=body, headers=headers)
                      if body is not None else request(gateway.BASE + "image-studio" + path, headers=headers))
    text = await response.text()
    return response.status, (json.loads(text) if text.startswith(("{", "[")) else text)


async def test_image_studio_lists_all_models_without_runtime_details():
    setup = await build()
    try:
        status, body = await image_studio_call(setup, "get", "/models")
        assert status == 200
        assert [row["key"] for row in body] == ["sd-turbo", "flux-dev", "v-router/foo"]
        assert body[0]["status"] == "ready"
        assert "sources" not in body[0] and "runtime" not in body[0]
        assert body[1]["status"] == "missing" and body[1]["variants"][0]["id"] == "q4"
        assert "sources" not in body[1]
    finally:
        await close(setup)


async def test_image_studio_pull_submits_every_source_to_the_model_hub():
    setup = await build()
    try:
        status, body = await image_studio_call(setup, "post", "/models/flux-dev/pull?variant=q4")
        assert status == 200 and body["status"] == "submitted"
        sent = [json.loads(text) for method, path, text in CONTROL["requests"]
                if method == "POST" and path == "/api/v1/models/pull"]
        assert sent == [{"source": "ms", "model_id": "org/flux", "name": "Flux Dev",
                         "force": False, "files": ["flux-q4.gguf"]}]
        assert body["sources"][0]["status"] == "submitted"
    finally:
        await close(setup)


async def test_image_studio_pull_rejects_v_router_and_unknown_models():
    setup = await build()
    try:
        status, body = await image_studio_call(setup, "post", "/models/v-router/foo/pull")
        assert status == 404
        status, body = await image_studio_call(setup, "post", "/models/flux-dev/pull")
        assert status == 200 and body["sources"][0]["model_id"] == "black-forest-labs/FLUX.1-dev"
        CONTROL["studio_models"] = [STUDIO_MODELS[2]]
        status, body = await image_studio_call(setup, "post", "/models/v-router-foo/pull")
        assert status == 404
        CONTROL["studio_models"] = [{"key": "remote", "name": "Remote", "source": "v-router", "status": "ready"}]
        assert (await image_studio_call(setup, "post", "/models/remote/pull"))[0] == 409
        assert (await image_studio_call(setup, "post", "/models/flux-dev/pull?variant=missing"))[0] == 404
        assert (await image_studio_call(setup, "post", "/models/flux-dev/pull?variant=../x"))[0] == 400
    finally:
        await close(setup)


async def test_image_studio_pull_requires_a_same_origin_session():
    setup = await build()
    try:
        response = await setup.client.post(gateway.BASE + "image-studio/models/flux-dev/pull")
        assert response.status == 403
    finally:
        await close(setup)


async def test_selection_placements_hides_drive_tokens():
    setup = await build()
    try:
        response = await setup.client.get(PREFIX + "/selection/placements",
                                         headers={"Sec-Fetch-Site": "same-origin"})
        assert response.status == 200
        rows = await response.json()
        assert rows == [{"deployment_id": DEPLOYMENT, "node_name": "gpu", "profile": "amd-cuda",
                         "label": f"gpu :{gateway.urlsplit(DRIVE_URL).port}"}]
    finally:
        await close(setup)


async def test_run_subgraph_uploads_inputs_and_returns_artifacts():
    seen = {"inputs": {}, "start": {}}

    async def worker_route(request):
        attempt = request.match_info.get("attempt", "")
        path = request.path
        if request.headers.get("Authorization") != "Bearer " + DRIVE_TOKEN:
            return web.json_response({"reason": "UNAUTHORIZED"}, status=401)
        if path.startswith("/scheduler/inputs/"):
            name = path.rsplit("/", 1)[-1]
            seen["inputs"][name] = seen["inputs"].get(name, b"") + await request.read()
            return web.json_response({"name": name, "received_bytes": len(seen["inputs"][name])})
        if path.endswith("/start"):
            seen["start"] = await request.json()
            return web.json_response({"attempt_id": attempt, "status": "running"})
        if path.endswith("/inspect"):
            return web.json_response({"attempt_id": attempt, "status": "succeeded", "stopped": True,
                                      "result": {"outputs": ["vos_out.pt"]}})
        if request.method == "DELETE" and "/outputs/" in path:
            return web.json_response({"file_id": "vos_out.pt", "deleted": True})
        if "/outputs/" in path:
            offset = int(request.query["offset"])
            payload = b"outdata"
            chunk = payload[offset:offset + 4]
            return web.json_response({"file_id": "vos_out.pt", "offset": offset, "size_bytes": len(payload),
                                      "sha256": "e" * 64, "data_b64": base64.b64encode(chunk).decode()})
        raise web.HTTPNotFound()

    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", worker_route)
    server = TestServer(application)
    await server.start_server()
    setup = await build()
    upload_id = "a" * 32
    try:
        endpoint = f"http://127.0.0.1:{server.port}"
        headers = {"Authorization": "Bearer " + gateway.INTERNAL}
        uploaded = await setup.client.put(
            f"{gateway.BASE}compute/uploads/{upload_id}/vos_in.pt?offset=0",
            data=b"input-bytes", headers=headers)
        assert uploaded.status == 200
        response = await setup.client.post(f"{gateway.BASE}compute/jobs", headers=headers, json={
            "placement": {"deployment_id": DEPLOYMENT, "endpoint": endpoint, "drive_token": DRIVE_TOKEN},
            "graph": {"1": {"class_type": "Fixture", "inputs": {}}},
            "uploads": [{"upload": upload_id, "name": "vos_in.pt"}],
            "artifacts": ["vos_out.pt"], "timeout": 5})
        assert response.status == 200
        body = await response.json()
        assert body["outputs"] == {"vos_out.pt": base64.b64encode(b"outdata").decode()}
        assert seen["inputs"] == {"vos_in.pt": b"input-bytes"}
        assert seen["start"]["inputs"] == ["vos_in.pt"]
        assert seen["start"]["artifacts"] == ["vos_out.pt"]
        assert not (gateway.config.COMPUTE_UPLOADS / upload_id).exists()
    finally:
        await close(setup)
        await server.close()


async def test_preflight_lists_missing_nodes_and_models():
    async def worker_route(request):
        class_type = request.path.rsplit("/", 1)[-1]
        if class_type == "CheckpointLoaderSimple":
            return web.json_response({"CheckpointLoaderSimple": {
                "input": {"required": {"ckpt_name": [["present.safetensors"], {}]}},
                "output": ["MODEL", "CLIP", "VAE"]}})
        return web.json_response({})

    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", worker_route)
    server = TestServer(application)
    await server.start_server()
    setup = await build()
    try:
        CONTROL["endpoint"] = f"http://127.0.0.1:{server.port}"
        response = await setup.client.post(
            PREFIX + "/preflight", headers={"Sec-Fetch-Site": "same-origin"},
            json={"deployment": DEPLOYMENT, "graph": {
                "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "present.safetensors"}},
                "2": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "absent.safetensors"}},
                "3": {"class_type": "MissingNode", "inputs": {}},
            }})
        assert response.status == 200
        body = await response.json()
        assert body["ok"] is False
        assert [entry["class_type"] for entry in body["missing_nodes"]] == ["MissingNode"]
        assert [(entry["class_type"], entry["input"], entry["value"])
                for entry in body["missing_models"]] == [
                    ("CheckpointLoaderSimple", "ckpt_name", "absent.safetensors")]
    finally:
        CONTROL.pop("endpoint")
        await close(setup)
        await server.close()


async def test_run_images_uploads_input_and_returns_saved_images():
    seen = {"upload": b"", "start": {}}

    async def worker_route(request):
        attempt = request.match_info.get("attempt", "")
        path = request.path
        if request.headers.get("Authorization") != "Bearer " + DRIVE_TOKEN:
            return web.json_response({"reason": "UNAUTHORIZED"}, status=401)
        if path == "/upload/image":
            seen["upload"] = await request.read()
            return web.json_response({"name": "vos_in.png", "subfolder": "", "type": "input"})
        if path.endswith("/start"):
            seen["start"] = await request.json()
            return web.json_response({"attempt_id": attempt, "status": "running"})
        if path.endswith("/inspect"):
            return web.json_response({"attempt_id": attempt, "status": "succeeded", "stopped": True,
                                      "result": {"outputs": ["image_00.png"]}})
        if "/outputs/" in path:
            offset = int(request.query["offset"])
            payload = b"pngdata"
            chunk = payload[offset:offset + 4]
            return web.json_response({"file_id": "image_00.png", "offset": offset, "size_bytes": len(payload),
                                      "sha256": "e" * 64, "data_b64": base64.b64encode(chunk).decode()})
        raise web.HTTPNotFound()

    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", worker_route)
    server = TestServer(application)
    await server.start_server()
    setup = await build()
    upload_id = "b" * 32
    try:
        endpoint = f"http://127.0.0.1:{server.port}"
        headers = {"Authorization": "Bearer " + gateway.INTERNAL}
        uploaded = await setup.client.put(
            f"{gateway.BASE}compute/uploads/{upload_id}/vos_in.png?offset=0",
            data=b"pngupload", headers=headers)
        assert uploaded.status == 200
        response = await setup.client.post(f"{gateway.BASE}compute/jobs", headers=headers, json={
            "placement": {"deployment_id": DEPLOYMENT, "endpoint": endpoint, "drive_token": DRIVE_TOKEN},
            "graph": {"7": {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}}},
            "image_inputs": [{"upload": upload_id, "name": "vos_in.png"}], "timeout": 5})
        assert response.status == 200
        body = await response.json()
        assert body["images"] == [base64.b64encode(b"pngdata").decode()]
        assert b"vos_in.png" in seen["upload"] and b"pngupload" in seen["upload"]
        assert seen["start"]["parameters"] == {"7": {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}}}
        assert not (gateway.config.COMPUTE_UPLOADS / upload_id).exists()
    finally:
        await close(setup)
        await server.close()


async def test_single_file_pth_upscaler_is_projected(tmp_path):
    shared = tmp_path / "shared"
    snapshot = shared / "export" / "hf" / "owner" / "esrgan" / "snapshots" / "s1"
    snapshot.mkdir(parents=True)
    model = snapshot / "RealESRGAN_x4.pth"
    with zipfile.ZipFile(model, "w") as archive:
        archive.writestr("archive/data.pkl", b"conv_first.weight body.0.rdb1.conv1.weight conv_last.weight")
    (snapshot.parent.parent / "current").symlink_to(snapshot)
    links = gateway.models.catalog_links([{
        "status": "ready", "source": "hf",
        "access_path": "/data/export/hf/owner/esrgan/current"}], shared)
    assert links == {
        Path("upscale_models/hf/owner/esrgan/RealESRGAN_x4.pth"): model.resolve()
    }


async def test_single_file_checkpoint_is_projected(tmp_path):
    shared = tmp_path / "shared"
    snapshot = shared / "export" / "ms" / "owner" / "checkpoint" / "snapshots" / "s1"
    snapshot.mkdir(parents=True)
    model = snapshot / "sd.safetensors"
    header = json.dumps({"model.diffusion_model.input_blocks.0.weight": {},
                         "first_stage_model.decoder.weight": {},
                         "cond_stage_model.transformer.weight": {}}).encode()
    model.write_bytes(len(header).to_bytes(8, "little") + header)
    (snapshot.parent.parent / "current").symlink_to(snapshot)
    links = gateway.models.catalog_links([{
        "status": "ready", "source": "ms",
        "access_path": "/data/export/ms/owner/checkpoint/current"}], shared)
    assert links == {
        Path("checkpoints/ms/owner/checkpoint/sd.safetensors"): model.resolve()
    }


async def test_legacy_checkpoint_ckpt_is_projected(tmp_path):
    shared = tmp_path / "shared"
    snapshot = shared / "export" / "hf" / "owner" / "legacy" / "snapshots" / "s1"
    snapshot.mkdir(parents=True)
    model = snapshot / "model.ckpt"
    with zipfile.ZipFile(model, "w") as archive:
        archive.writestr("archive/data.pkl",
                          b"model.diffusion_model.input_blocks.0.weight first_stage_model.decoder.weight "
                          b"cond_stage_model.transformer.weight")
    (snapshot.parent.parent / "current").symlink_to(snapshot)
    links = gateway.models.catalog_links([{
        "status": "ready", "source": "hf",
        "access_path": "/data/export/hf/owner/legacy/current"}], shared)
    assert links == {
        Path("checkpoints/hf/owner/legacy/model.ckpt"): model.resolve()
    }


async def test_checkpoint_alias_keeps_workflow_path(tmp_path):
    shared = tmp_path / "shared"
    snapshot = shared / "export" / "ms" / "owner" / "checkpoint" / "snapshots" / "s1"
    snapshot.mkdir(parents=True)
    model = snapshot / "sd.safetensors"
    header = json.dumps({"first_stage_model.decoder.weight": {},
                         "cond_stage_model.transformer.weight": {}}).encode()
    model.write_bytes(len(header).to_bytes(8, "little") + header)
    (snapshot.parent.parent / "current").symlink_to(snapshot)
    links = gateway.models.catalog_links([{
        "status": "ready", "source": "ms",
        "access_path": "/data/export/ms/owner/checkpoint/current"}], shared,
        [("checkpoints", "sd.safetensors", "ms://owner/checkpoint", "sd.safetensors")])
    assert links == {
        Path("checkpoints/ms/owner/checkpoint/sd.safetensors"): model.resolve(),
        Path("checkpoints/sd.safetensors"): model.resolve(),
    }


async def test_single_file_upscaler_layout_variants(tmp_path):
    prefixed = tmp_path / "prefixed.safetensors"
    header = json.dumps({"module.conv_first.weight": {}, "module.conv_last.weight": {},
                         "module.layers.0.residual_group.blocks.0.norm1.weight": {}}).encode()
    prefixed.write_bytes(len(header).to_bytes(8, "little") + header)
    assert gateway.models.infer_category(prefixed) == "upscale_models"
    compact = tmp_path / "anime.pth"
    with zipfile.ZipFile(compact, "w") as archive:
        archive.writestr("archive/data.pkl", b"body.0.weight body.0.bias body.1.weight body.2.weight body.2.bias")
    assert gateway.models.infer_category(compact) == "upscale_models"
    legacy = tmp_path / "legacy.pth"
    legacy.write_bytes(b"conv_first.weight body.0.rdb1.conv1.weight conv_last.weight")
    assert gateway.models.infer_category(legacy) == "upscale_models"


async def test_run_job_cleans_uploads_on_bad_request():
    setup = await build()
    upload_id = "c" * 32
    headers = {"Authorization": "Bearer " + gateway.INTERNAL}
    try:
        uploaded = await setup.client.put(
            f"{gateway.BASE}compute/uploads/{upload_id}/vos_in.pt?offset=0",
            data=b"input", headers=headers)
        assert uploaded.status == 200
        response = await setup.client.post(f"{gateway.BASE}compute/jobs", headers=headers, json={
            "placement": {"deployment_id": DEPLOYMENT, "endpoint": DRIVE_URL, "drive_token": DRIVE_TOKEN},
            "graph": {"1": {"class_type": "Fixture", "inputs": {}}},
            "uploads": [{"upload": upload_id, "name": "vos_in.pt"}],
            "artifacts": ["../escape.pt"]})
        assert response.status == 400
        assert not (gateway.config.COMPUTE_UPLOADS / upload_id).exists()
    finally:
        await close(setup)


async def test_cleanup_compute_uploads_removes_only_old_directories(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    old = root / ("a" * 32)
    new = root / ("b" * 32)
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    old_file = old / "vos_in.pt"
    new_file = new / "vos_in.pt"
    old_file.write_bytes(b"old")
    new_file.write_bytes(b"new")
    old_time = 100
    os.utime(old_file, (old_time, old_time))
    monkeypatch.setattr(gateway.config, "COMPUTE_UPLOADS", root)
    gateway.cleanup_compute_uploads()
    assert not old.exists()
    assert new_file.read_bytes() == b"new"


async def test_preflight_accepts_large_json_bodies():
    async def worker_route(request):
        class_type = request.path.rsplit("/", 1)[-1]
        if class_type == "Fixture":
            return web.json_response({"Fixture": {"input": {"required": {}}}})
        return web.json_response({})

    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", worker_route)
    server = TestServer(application)
    await server.start_server()
    setup = await build()
    try:
        CONTROL["endpoint"] = f"http://127.0.0.1:{server.port}"
        response = await setup.client.post(
            PREFIX + "/preflight", headers={"Sec-Fetch-Site": "same-origin"},
            json={"deployment": DEPLOYMENT, "graph": {
                "1": {"class_type": "Fixture", "inputs": {"text": "x" * 70000}}}})
        assert response.status == 200
        body = await response.json()
        assert body["ok"] is True
    finally:
        CONTROL.pop("endpoint")
        await close(setup)
        await server.close()


async def test_preflight_checks_internal_nodes_for_typed_boundaries():
    async def worker_route(request):
        class_type = request.path.rsplit("/", 1)[-1]
        if class_type == "Fixture":
            return web.json_response({"Fixture": {"input": {"required": {}}}})
        return web.json_response({})

    application = web.Application()
    application.router.add_route("*", "/{tail:.*}", worker_route)
    server = TestServer(application)
    await server.start_server()
    setup = await build()
    try:
        CONTROL["endpoint"] = f"http://127.0.0.1:{server.port}"
        response = await setup.client.post(
            PREFIX + "/preflight", headers={"Sec-Fetch-Site": "same-origin"},
            json={"deployment": DEPLOYMENT, "typed": True,
                  "graph": {"1": {"class_type": "Fixture", "inputs": {}}}})
        assert response.status == 200
        body = await response.json()
        assert body["ok"] is False
        assert {entry["class_type"] for entry in body["missing_nodes"]} == {
            "SchedulerSubgraphInput", "SchedulerSubgraphOutput"}
    finally:
        CONTROL.pop("endpoint")
        await close(setup)
        await server.close()


async def test_corrupt_pth_does_not_break_model_classification(tmp_path):
    model = tmp_path / "bad.pth"
    with zipfile.ZipFile(model, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("archive/data.pkl", b"x" * 10000)
    raw = bytearray(model.read_bytes())
    header = raw.find(b"PK\x03\x04")
    name_len, extra_len = struct.unpack_from("<HH", raw, header + 26)
    data_offset = header + 30 + name_len + extra_len
    for index in range(5):
        raw[data_offset + 10 + index] ^= 0xFF
    model.write_bytes(raw)
    assert gateway.models.infer_category(model) is None


async def test_compute_upload_accepts_chunk_larger_than_app_limit():
    setup = await build()
    upload_id = "d" * 32
    headers = {"Authorization": "Bearer " + gateway.INTERNAL}
    try:
        content = b"x" * (100 * 1024)
        response = await setup.client.put(
            f"{gateway.BASE}compute/uploads/{upload_id}/vos_in.pt?offset=0",
            data=content, headers=headers)
        assert response.status == 200
        assert (gateway.config.COMPUTE_UPLOADS / upload_id / "vos_in.pt").read_bytes() == content
    finally:
        await close(setup)
