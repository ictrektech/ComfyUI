"""The compute panel routes and the V-Scheduler control-plane client."""

import asyncio
import json
import os
import stat
import sys
import tempfile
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

sys.path.insert(0, str(ROOT / "vos"))

import gateway  # noqa: E402
import scheduler  # noqa: E402

TOKEN = "a" * 64
DEPLOYMENT = "a" * 32
PREFIX = "/app/com.ictrek.comfyui/compute"
CONTROL = {"state": "ok", "requests": []}


async def control(request):
    CONTROL["requests"].append((request.method, request.path, await request.text()))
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
             "config": {"application": "comfyui"}},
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
    if request.path.endswith("/transfers") and request.method == "POST":
        return web.json_response({"code": "OK", "data": {"transfer_id": "d" * 64}})
    if request.path.endswith("/model-hub"):
        mode = "local" if state == "node_local" else "nfs"
        return web.json_response({"code": "OK", "data": {
            "state": "ready", "weight_transport": mode, "configured_transport": mode}})
    if request.method == "GET" and request.path in {
        f"/backend-deployments/{DEPLOYMENT}/models",
        f"/backend-deployments/{DEPLOYMENT}/model-hub/models",
    }:
        return web.json_response({"code": "OK", "data": {"items": []}})
    if request.path == f"/backend-deployments/{DEPLOYMENT}/model-hub/downloads" and request.method == "POST":
        return web.json_response({"code": "OK", "data": {"task_id": "download-1"}})
    if request.path.endswith("/complete"):
        return web.json_response({"code": "OK", "data": {"verified": True}})
    if request.path.endswith("/models") and request.method == "POST":
        if state == "not_ready":
            return web.json_response({"code": "BACKEND_EXECUTOR_TARGET_NOT_READY"}, status=409)
        return web.json_response({"code": "OK", "data": {"executor_id": "exec-1", "node_id": "node-1"}})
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
    gateway.HUB = f"http://127.0.0.1:{server.port}"
    CONTROL["state"] = "ok"
    CONTROL["requests"].clear()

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
    return response.status, (json.loads(text) if text.startswith("{") else text)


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
        assert sent[0]["config"] == {"mode": "application-backend-v1",
                                     "application": "comfyui", "profile": "amd-cuda"}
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


async def test_register_passes_the_scheduler_business_code_through():
    setup = await build()
    try:
        CONTROL["state"] = "not_ready"
        status, body = await call(setup, "post", "/models",
                                  {"deployment_id": DEPLOYMENT, "model_id": "hf://Org/demo"})
        assert status == 409
        assert body["code"] == "BACKEND_EXECUTOR_TARGET_NOT_READY"
    finally:
        await close(setup)


async def test_downloads_model_into_selected_node_model_hub():
    setup = await build()
    try:
        CONTROL["state"] = "node_local"
        status, body = await call(setup, "post", "/models",
                                  {"deployment_id": DEPLOYMENT, "model_id": "hf://Org/demo"})
        assert status == 202
        assert body == {"state": "downloading", "task_id": "download-1"}
        path = f"/backend-deployments/{DEPLOYMENT}"
        requests = [(method, route, json.loads(body) if body else None)
                    for method, route, body in CONTROL["requests"] if route.startswith(path)]
        assert requests == [
            ("GET", f"{path}/model-hub", None),
            ("GET", f"{path}/models", None),
            ("GET", f"{path}/model-hub/models", None),
            ("POST", f"{path}/model-hub/downloads",
             {"source": "hf", "model_id": "hf://Org/demo", "files": ["model.safetensors"]}),
        ]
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


async def test_model_list_comes_from_the_ready_hub_catalog():
    setup = await build()
    try:
        status, body = await call(setup, "get", "/models")
        assert status == 200
        assert body["models"] == ["hf://Org/demo"]
    finally:
        await close(setup)


async def test_model_list_reports_an_unreachable_hub():
    setup = await build()
    try:
        gateway.HUB = "http://127.0.0.1:1"
        status, body = await call(setup, "get", "/models")
        assert status == 502
        assert body["code"] == "MODEL_HUB_UNREACHABLE"
    finally:
        await close(setup)


async def test_register_requires_both_identifiers():
    setup = await build()
    try:
        assert (await call(setup, "post", "/models", {"deployment_id": "", "model_id": "x"}))[0] == 400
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
