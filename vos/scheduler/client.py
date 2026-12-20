"""Call the V-Scheduler control plane with the ComfyUI service identity."""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import time
import uuid
from urllib.parse import quote

import aiohttp

from .protocol import APPLICATION, MODE, UPLOAD_CHUNK, Rejected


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
        """Running deployments of this application; one row per deployed node."""
        deployments = await self.call(session, "GET", "backend-deployments")
        inventory = await self.inventory(session)
        rows = []
        for row in deployments.get("items") or []:
            if (row.get("app_id") != app_id or row.get("state") != "running"
                    or row.get("weight_reconfiguring") or not row.get("endpoint")):
                continue
            config = row.get("config") or {}
            # Deployments created before the owner credential existed cannot be driven.
            if config.get("application") != APPLICATION or not config.get("drive_token"):
                continue
            node = inventory.get((row.get("target_kind"), row.get("target_id"))) or {}
            rows.append({
                "deployment_id": row["id"], "node_id": row["target_id"],
                "node_name": node.get("name") or node.get("hostname") or row["target_id"],
                "profile": row.get("profile"), "endpoint": row["endpoint"],
                "drive_token": config.get("drive_token") or "",
            })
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
            "config": {"mode": MODE, "application": APPLICATION, "profile": node["profile"],
                       "drive_token": hmac.new(self.token.encode(), request_key.encode(), "sha256").hexdigest()},
        })

    async def change(self, session, deployment_id, action):
        return await self.call(
            session, "POST", f"backend-deployments/{quote(deployment_id, safe='')}/{action}")

    async def remove(self, session, deployment_id):
        return await self.call(session, "DELETE", f"backend-deployments/{quote(deployment_id, safe='')}")

    @staticmethod
    async def _worker(worker, token, method, url, payload=None):
        async with worker.request(method, url, json=payload,
                                  headers={"Authorization": "Bearer " + token}) as response:
            body = await response.json(content_type=None)
            if response.status >= 400:
                reason = body.get("reason") if isinstance(body, dict) else None
                raise RuntimeError(f"worker rejected the request ({response.status}"
                                   f"{': ' + reason if reason else ''})")
            return body

    @staticmethod
    async def _worker_upload(worker, token, url, content):
        async with worker.request("PUT", url, data=content,
                                  headers={"Authorization": "Bearer " + token}) as response:
            text = await response.text()
            try:
                body = json.loads(text)
            except ValueError:
                body = {}
            if response.status >= 400:
                reason = body.get("reason") if isinstance(body, dict) else None
                details = reason or text.strip()[:200] or "no details"
                raise RuntimeError(f"worker rejected the request ({response.status}: {details})")
            return body

    async def _wait(self, worker, token, base, attempt, timeout):
        deadline = time.monotonic() + timeout
        while True:
            state = await self._worker(worker, token, "POST", f"{base}/scheduler/executions/{attempt}/inspect", {})
            if state.get("status") in {"succeeded", "failed", "cancelled"} and state.get("stopped"):
                return state
            if time.monotonic() >= deadline:
                await self._worker(worker, token, "POST", f"{base}/scheduler/executions/{attempt}/cancel", {"fence": 0})
                raise RuntimeError("remote execution timed out")
            await asyncio.sleep(1)

    async def _download(self, worker, token, base, attempt, name):
        path = f"{base}/scheduler/executions/{attempt}/outputs/{quote(name, safe='')}"
        chunks, offset, size = [], 0, None
        while size is None or offset < size:
            chunk = await self._worker(worker, token, "GET", f"{path}?offset={offset}")
            size = chunk["size_bytes"]
            data = base64.b64decode(chunk["data_b64"])
            if not data:
                break
            chunks.append(data)
            offset += len(data)
        return b"".join(chunks)

    async def run_images(self, placement, graph, images, timeout):
        """Upload input images to the worker, then run a graph that saves images."""
        token = placement["drive_token"]
        if not token:
            raise RuntimeError("deployment is missing its drive credential; redeploy it")
        base = str(placement["endpoint"]).rstrip("/")
        if images:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, connect=5)) as worker:
                for name, content in images.items():
                    form = aiohttp.FormData()
                    form.add_field("image", content, filename=name, content_type="image/png")
                    form.add_field("overwrite", "true")
                    form.add_field("type", "input")
                    async with worker.post(f"{base}/upload/image", data=form,
                                           headers={"Authorization": "Bearer " + token}) as response:
                        text = await response.text()
                        if response.status >= 400:
                            raise RuntimeError(f"worker rejected the input image ({response.status}: {text.strip()[:200]})")
                        try:
                            body = json.loads(text)
                        except ValueError:
                            body = {}
                        uploaded = body.get("name") if isinstance(body, dict) else None
                        if uploaded and uploaded != name:
                            raise RuntimeError(f"worker renamed the input image to {uploaded!r}")
        return await self.run(placement, graph, timeout)

    async def run(self, placement, graph, timeout):
        """Run the graph on the deployed worker and return its output files."""
        token = placement["drive_token"]
        if not token:
            raise RuntimeError("deployment is missing its drive credential; redeploy it")
        attempt, base = uuid.uuid4().hex, str(placement["endpoint"]).rstrip("/")
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, connect=5)) as worker:
            start = {"task_id": attempt, "fence": 0, "model_id": "graph", "parameters": graph}
            await self._worker(worker, token, "POST", f"{base}/scheduler/executions/{attempt}/start", start)
            state = await self._wait(worker, token, base, attempt, timeout)
            if state["status"] != "succeeded":
                error = (state.get("result") or {}).get("error")
                raise RuntimeError(f"remote execution {state['status']}: {error or 'no error reported'}")
            images = []
            for name in (state.get("result") or {}).get("outputs") or []:
                images.append(await self._download(worker, token, base, attempt, name))
        return images

    async def run_subgraph(self, placement, graph, inputs, artifacts, timeout):
        """Run a graph with uploaded inputs and named output artifacts."""
        token = placement["drive_token"]
        if not token:
            raise RuntimeError("deployment is missing its drive credential; redeploy it")
        attempt, base = uuid.uuid4().hex, str(placement["endpoint"]).rstrip("/")
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, connect=5)) as worker:
            for name, content in inputs.items():
                offset = 0
                while offset < len(content) or (offset == 0 and not content):
                    chunk = content[offset:offset + UPLOAD_CHUNK]
                    url = f"{base}/scheduler/inputs/{quote(name, safe='')}?offset={offset}"
                    await self._worker_upload(worker, token, url, chunk)
                    if not chunk:
                        break
                    offset += len(chunk)
            start = {"task_id": attempt, "fence": 0, "model_id": "graph", "parameters": graph,
                     "inputs": list(inputs), "artifacts": list(artifacts)}
            await self._worker(worker, token, "POST", f"{base}/scheduler/executions/{attempt}/start", start)
            state = await self._wait(worker, token, base, attempt, timeout)
            if state["status"] != "succeeded":
                error = (state.get("result") or {}).get("error")
                raise RuntimeError(f"remote execution {state['status']}: {error or 'no error reported'}")
            outputs = {}
            for name in artifacts:
                outputs[name] = await self._download(worker, token, base, attempt, name)
            for name in artifacts:
                try:
                    await self._worker(worker, token, "DELETE",
                                       f"{base}/scheduler/executions/{attempt}/outputs/{quote(name, safe='')}")
                except (RuntimeError, aiohttp.ClientError, TimeoutError, ValueError):
                    pass
        return outputs
