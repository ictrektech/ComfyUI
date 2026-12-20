"""Register the Scheduler worker routes on the gateway application."""
from __future__ import annotations

import asyncio
import hmac
import json

from aiohttp import web

from .protocol import MAX_CHUNK, MAX_GRAPH_BODY, MODEL_ID, TASK_TYPE, execution_settings


def _guard(handler, *tokens):
    accepted = ["Bearer " + token for token in tokens if token]
    async def wrapped(request):
        supplied = request.headers.get("Authorization", "")
        if not any(hmac.compare_digest(supplied, value) for value in accepted):
            raise web.HTTPUnauthorized()
        return await handler(request)
    return wrapped


async def _body(request, limit):
    if request.content_length is not None and request.content_length > limit:
        raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=request.content_length)
    data = bytearray()
    async for chunk in request.content.iter_chunked(64 * 1024):
        data.extend(chunk)
        if len(data) > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(data))
    return bytes(data)


def install(app, transfers, executions, models, token, manifest_provider=None, drive_token=""):
    """Register the worker routes on the gateway application.

    ``drive_token`` lets the deployment's owning application drive its own
    worker, so it can run graphs without becoming a schedulable compute node.
    """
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
        body = json.loads(await _body(request, MAX_GRAPH_BODY))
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

    async def delete_output(request):
        return web.json_response(await executions.delete_output(
            request.match_info["attempt"], request.match_info["file_id"]))

    async def upload_input(request):
        offset = request.query.get("offset", "")
        if not offset.isdecimal() or len(offset) > 16:
            raise web.HTTPUnprocessableEntity(reason="WORKER_REQUEST_INVALID")
        return web.json_response(await executions.upload_input(
            request.match_info["name"], int(offset), await _body(request, MAX_CHUNK)))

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
        ("DELETE", "/scheduler/executions/{attempt}/outputs/{file_id}", delete_output),
        ("PUT", "/scheduler/inputs/{name}", upload_input),
    ):
        router.add_route(method, path, _guard(handler, token, drive_token))
