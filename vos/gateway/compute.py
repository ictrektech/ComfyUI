"""Compute routes, upload handling, and worker contract registration."""
import asyncio
import base64
import hmac
import json
import os
import re
import secrets
import shutil
import time
from urllib.parse import quote

import aiohttp
from aiohttp import web
from yarl import URL

from comfy import model_cache

from . import config as cfg
from .credentials import credential_status, save_scheduler_credentials, scheduler_client
from .model_index import refresh_worker_weights, worker_manifest
from .. import scheduler


def require_internal(request):
    if not hmac.compare_digest(request.headers.get("Authorization", ""), "Bearer " + cfg.INTERNAL):
        raise web.HTTPUnauthorized()


CREDENTIAL_URL = re.compile(r"https?://[^\s/?#]+(?::[0-9]{1,5})?(?:/[^\s?#]*)?")
CREDENTIAL_TOKEN = re.compile(r"[0-9A-Za-z_.~+/-]{32,256}")
MODEL_INPUT = re.compile(r"ckpt|checkpoint|model|vae|lora|clip|unet|control|gligen|style|upscale|embedding|diffusion|text_encoder", re.I)
MODEL_SUFFIX = tuple(scheduler.WEIGHTS)


def compute_upload_path(upload_id, name):
    if not re.fullmatch(r"[0-9a-f]{32}", upload_id) or not scheduler.ARTIFACT.fullmatch(name):
        raise web.HTTPBadRequest(reason="invalid compute upload")
    root = cfg.COMPUTE_UPLOADS.resolve()
    path = (cfg.COMPUTE_UPLOADS / upload_id / name).resolve()
    if not path.is_relative_to(root):
        raise web.HTTPBadRequest(reason="invalid compute upload")
    return path


def cleanup_compute_uploads():
    if not cfg.COMPUTE_UPLOADS.is_dir():
        return
    cutoff = time.time() - cfg.COMPUTE_UPLOAD_TTL
    for path in cfg.COMPUTE_UPLOADS.iterdir():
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
def add_compute(app, gateway):
    """Node-facing placement and job routes, plus the worker contract."""
    if cfg.WORKER:
        transfers = scheduler.Transfers(cfg.DATA / "weight-transfers", cfg.SHARED)

        async def local():
            worker = await gateway.pinned()
            return worker.port, gateway.workspace(cfg.WORKER_SUBJECT)[0]

        async def models():
            return transfers.models()

        async def select_weights(transfer_id):
            if not transfer_id:
                return
            gateway.copied_model_links = transfers.verified_links(transfer_id)
            await asyncio.to_thread(refresh_worker_weights, gateway.copied_model_links)

        scheduler.install(app, transfers, scheduler.Executions(cfg.DATA / "scheduler", local, select_weights),
                          models, os.environ.get(scheduler.CHANNEL_ENV, ""), worker_manifest,
                          (cfg.WORKER or {}).get("drive_token", ""))

        def cache_root():
            workspace, _ = gateway.workspace(cfg.WORKER_SUBJECT)
            return workspace / "model-cache"

        def require_worker_auth(request):
            supplied = request.headers.get("Authorization", "")
            tokens = (os.environ.get(scheduler.CHANNEL_ENV, ""), (cfg.WORKER or {}).get("drive_token", ""))
            if not any(token and hmac.compare_digest(supplied, "Bearer " + token) for token in tokens):
                raise web.HTTPUnauthorized()

        async def model_cache_entries(request):
            require_worker_auth(request)
            return web.json_response(await asyncio.to_thread(model_cache.list_entries, cache_root()))

        async def model_cache_clear(request):
            require_worker_auth(request)
            return web.json_response(await asyncio.to_thread(model_cache.clear_entries, cache_root()))

        async def model_cache_delete(request):
            require_worker_auth(request)
            try:
                result = await asyncio.to_thread(model_cache.delete_entry, cache_root(), request.match_info["path"])
            except ValueError:
                raise web.HTTPBadRequest(reason="invalid model cache path") from None
            return web.json_response(result)

        app.router.add_get("/scheduler/model-cache", model_cache_entries)
        app.router.add_delete("/scheduler/model-cache", model_cache_clear)
        app.router.add_delete("/scheduler/model-cache/{path:.*}", model_cache_delete)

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
            return web.json_response(await client.placements(session, cfg.APP))

    async def compute_upload(request):
        require_internal(request)
        upload_id = request.match_info["upload_id"]
        name = request.match_info["name"]
        path = compute_upload_path(upload_id, name)
        offset = request.query.get("offset", "")
        if not offset.isdecimal() or len(offset) > 16:
            raise web.HTTPBadRequest(reason="invalid upload offset")
        offset = int(offset)
        content = await read_body(request, cfg.MAX_COMPUTE_UPLOAD_CHUNK)
        if not content or offset + len(content) > cfg.MAX_COMPUTE_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(max_size=cfg.MAX_COMPUTE_UPLOAD_CHUNK, actual_size=len(content))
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
        body = await read_json(request, cfg.MAX_COMPUTE_JSON)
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
                    async with client.session():
                        outputs = await client.run_subgraph(placement, graph, input_files, artifacts, timeout)
                except (RuntimeError, scheduler.Rejected, aiohttp.ClientError, TimeoutError) as error:
                    return web.json_response({"code": "COMPUTE_FAILED", "message": str(error)}, status=502)
                return web.json_response({"outputs": {name: base64.b64encode(data).decode("ascii")
                                                      for name, data in outputs.items()}})
            client = scheduler_client()
            try:
                async with client.session():
                    images = await client.run(placement, graph, timeout)
            except (RuntimeError, scheduler.Rejected, aiohttp.ClientError, TimeoutError) as error:
                return web.json_response({"code": "COMPUTE_FAILED", "message": str(error)}, status=502)
            return web.json_response({"images": [base64.b64encode(image).decode("ascii") for image in images]})
        finally:
            for upload_id in upload_ids:
                shutil.rmtree(cfg.COMPUTE_UPLOADS / upload_id, ignore_errors=True)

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
                rows = await client.placements(session, cfg.APP)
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
        body = await read_json(request, cfg.MAX_COMPUTE_JSON)
        deployment_id = body.get("deployment") if isinstance(body, dict) else None
        graph = body.get("graph") if isinstance(body, dict) else None
        typed = bool(body.get("typed")) if isinstance(body, dict) else False
        if not isinstance(deployment_id, str) or not isinstance(graph, dict) or not graph:
            raise web.HTTPBadRequest(reason="deployment and graph are required")
        client = scheduler_client()
        try:
            async with client.session() as session:
                rows = await client.placements(session, cfg.APP)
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
                report = await client.diagnose(session, cfg.APP)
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
            nodes, deployments = await asyncio.gather(client.nodes(session, cfg.APP), client.deployments(session, cfg.APP))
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
            nodes = await client.nodes(session, cfg.APP)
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

    app.router.add_get(cfg.BASE + "compute/placements", placements)
    app.router.add_post(cfg.BASE + "compute/jobs", run_job)
    app.router.add_put(cfg.BASE + "compute/uploads/{upload_id}/{name}", compute_upload)
    app.router.add_get(cfg.BASE + "compute/selection/placements", selection_placements)
    app.router.add_post(cfg.BASE + "compute/preflight", compute_preflight)
    app.router.add_get(cfg.BASE + "compute/credential", compute_credential)
    app.router.add_put(cfg.BASE + "compute/credential", compute_credential_save)
    app.router.add_post(cfg.BASE + "compute/credential/test", compute_credential_test)
    app.router.add_get(cfg.BASE + "compute/nodes", compute_nodes)
    app.router.add_post(cfg.BASE + "compute/deployments", compute_deploy)
    app.router.add_delete(cfg.BASE + "compute/deployments/{deployment}", compute_remove)
    app.router.add_post(cfg.BASE + "compute/deployments/{deployment}/{action}", compute_change)
