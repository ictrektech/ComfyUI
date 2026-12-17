"""Run a prompt graph on another node through V-Scheduler.

The gateway holds the Scheduler service identity, submits the task, and
downloads the result files. This node only renders a template or a canvas
selection graph and asks for it.
The sidebar panel for deploying and registering nodes lives in ``web/``.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import secrets
import time
import urllib.request
import uuid
from io import BytesIO
from pathlib import Path

import aiohttp
import folder_paths
import numpy as np
import torch
from PIL import Image
from typing_extensions import override

from comfy_api.latest import ComfyExtension, io
from comfy_extras import scheduler_templates as templates

API_URL = (os.getenv("COMFYUI_INTERNAL_URL") or "").rstrip("/")
TOKEN = os.getenv("COMFYUI_INTERNAL_TOKEN") or ""
TIMEOUT_SECONDS = 900
PLACEMENT_TTL = 30
UPLOAD_CHUNK = 512 * 1024
SUBGRAPH_SLOTS = 8
TEMPLATES = Path(__file__).resolve().parent / "scheduler_workflows"
SAFE_FILE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
_CACHE = {"expires": 0.0, "value": {}}


def placement_label(placement):
    node = placement.get("node_name") or placement.get("node_id") or "node"
    port = str(placement.get("endpoint") or "").rsplit(":", 1)[-1]
    return f"{node} :{port}" if port.isdigit() else node


def placements():
    """Scheduler placements keyed by their combo label; empty when unreachable."""
    if _CACHE["expires"] > time.monotonic():
        return _CACHE["value"]
    rows = []
    if API_URL and TOKEN:
        try:
            request = urllib.request.Request(API_URL + "/compute/placements",
                                             headers={"Authorization": "Bearer " + TOKEN})
            with urllib.request.urlopen(request, timeout=3) as response:
                rows = json.loads(response.read())
        except (OSError, ValueError):
            logging.warning("V-Scheduler placements are unavailable")
    value = {placement_label(row): row for row in rows
             if isinstance(row, dict) and row.get("deployment_id") and row.get("endpoint")}
    _CACHE.update(expires=time.monotonic() + PLACEMENT_TTL, value=value)
    return value


def image_tensor(data):
    image = Image.open(BytesIO(data)).convert("RGB")
    return torch.from_numpy(np.array(image).astype(np.float32) / 255.0).unsqueeze(0)


def safe_file(base, name):
    if not isinstance(name, str) or not SAFE_FILE.fullmatch(name):
        raise ValueError(f"invalid remote file name {name!r}")
    root = Path(base).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"invalid remote file name {name!r}")
    return path


def remote_value(value):
    if value is None or isinstance(value, (torch.Tensor, dict, list, tuple, int, float, str, bool)):
        return value
    raise ValueError(f"cannot send {type(value).__name__} across a compute node boundary")


class SchedulerSubgraphInput(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="SchedulerSubgraphInput",
            display_name="Remote Input",
            category="remote",
            is_dev_only=True,
            inputs=[io.String.Input("file")],
            outputs=[io.AnyType.Output()],
        )

    @classmethod
    def execute(cls, file):
        path = safe_file(folder_paths.get_input_directory(), file)
        value = torch.load(path, map_location="cpu", weights_only=True)
        return io.NodeOutput(value)


class SchedulerSubgraphOutput(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="SchedulerSubgraphOutput",
            display_name="Remote Output",
            category="remote",
            is_dev_only=True,
            is_output_node=True,
            inputs=[io.AnyType.Input("value"), io.String.Input("file")],
            outputs=[],
        )

    @classmethod
    def execute(cls, value, file):
        path = safe_file(folder_paths.get_output_directory(), file)
        path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(value, path)
        return io.NodeOutput()


class SchedulerCompute(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        nodes = placements()
        keys = sorted(nodes) or [""]
        graphs = templates.graph_names(TEMPLATES) or [""]
        return io.Schema(
            node_id="SchedulerCompute",
            display_name="Remote Node Compute",
            category="remote",
            description="Runs a workflow template on a node deployed through V-Scheduler. "
                        "Nodes appear here once a backend deployment is running.",
            inputs=[
                io.Combo.Input("placement", options=keys, default=keys[0],
                               tooltip="Node with a running V-Scheduler backend deployment."),
                io.Combo.Input("workflow", options=graphs, default=graphs[0],
                               tooltip="Template in comfy_extras/scheduler_workflows."),
                io.String.Input("params", default="{}", multiline=True,
                                tooltip="JSON object that fills the template placeholders; weight names follow the node's shared model index."),
            ],
            outputs=[io.Image.Output()],
        )

    @classmethod
    async def execute(cls, placement, workflow, params):
        selected = placements().get(placement)
        if selected is None:
            raise ValueError(f"unknown V-Scheduler placement {placement!r}")
        values = json.loads(params or "{}")
        if not isinstance(values, dict):
            raise ValueError("params must be a JSON object")
        graph = templates.render_graph(templates.load_graph(TEMPLATES, workflow), values)
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_SECONDS + 60, connect=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            request = {"placement": selected, "graph": graph, "timeout": TIMEOUT_SECONDS}
            async with session.post(API_URL + "/compute/jobs", json=request,
                                    headers={"Authorization": "Bearer " + TOKEN}) as response:
                text = await response.text()
                if response.status >= 400:
                    raise RuntimeError(f"V-Scheduler compute failed: {text}")
                body = json.loads(text)
        images = body.get("images") or []
        if not images:
            raise RuntimeError("remote workflow returned no images")
        return io.NodeOutput(torch.cat([image_tensor(base64.b64decode(image)) for image in images], dim=0))


class SchedulerSubgraphCompute(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="SchedulerSubgraphCompute",
            display_name="Remote Node Compute (selection)",
            category="remote",
            is_dev_only=True,
            accept_all_inputs=True,
            description="Runs selected workflow nodes on a deployed compute node.",
            inputs=[
                io.String.Input("placement"),
                io.String.Input("graph", default="{}"),
                io.String.Input("bindings", default="{}"),
            ],
            outputs=[io.AnyType.Output(display_name=f"out_{index + 1}") for index in range(SUBGRAPH_SLOTS)],
        )

    @classmethod
    def _legacy_ready(cls, inputs, outputs):
        if len(outputs) != 1 or str(outputs[0].get("type") or "").upper() != "IMAGE":
            return False
        for binding in inputs:
            value = binding["value"]
            kind = str(binding.get("type") or "").upper()
            if isinstance(value, torch.Tensor):
                if (kind not in ("IMAGE", "") or value.ndim != 4 or value.shape[0] != 1
                        or value.shape[-1] != 3):
                    return False
            elif isinstance(value, (dict, list, tuple)) or not (
                    value is None or isinstance(value, (int, float, str, bool))):
                return False
        return True

    @staticmethod
    def _worker_nodes(graph):
        worker = {key: {"class_type": node["class_type"], "inputs": dict(node.get("inputs") or {})}
                  for key, node in graph.items()}
        numbers = [int(key) for key in worker if str(key).isdigit()]
        next_id = max(numbers, default=0) + 1

        def new_id():
            nonlocal next_id
            value = str(next_id)
            next_id += 1
            return value

        return worker, new_id

    @classmethod
    def _legacy_graph(cls, graph, inputs, outputs):
        worker, new_id = cls._worker_nodes(graph)
        token = secrets.token_hex(8)
        images = []
        for index, binding in enumerate(inputs):
            value = binding["value"]
            if isinstance(value, torch.Tensor):
                name = f"vos_{token}_in_{index}.png"
                array = value[0].detach().to("cpu").float().clamp(0.0, 1.0).numpy()
                pixels = np.round(array * 255.0).astype(np.uint8)
                stream = BytesIO()
                Image.fromarray(pixels, "RGB").save(stream, format="PNG")
                images.append((name, stream.getvalue()))
                node_id = new_id()
                worker[node_id] = {"class_type": "LoadImage", "inputs": {"image": name}}
                worker[binding["node"]]["inputs"][binding["input"]] = [node_id, 0]
            else:
                worker[binding["node"]]["inputs"][binding["input"]] = value
        node_id = new_id()
        worker[node_id] = {"class_type": "SaveImage",
                           "inputs": {"images": [outputs[0]["node"], outputs[0]["slot"]],
                                       "filename_prefix": f"vos_{token}_out"}}
        return worker, images

    @staticmethod
    async def _upload_encoded(session, upload_id, encoded, headers):
        for name, content in encoded.items():
            offset = 0
            while offset < len(content):
                url = f"{API_URL}/compute/uploads/{upload_id}/{name}?offset={offset}"
                async with session.put(url, data=content[offset:offset + UPLOAD_CHUNK], headers=headers) as response:
                    text = await response.text()
                    if response.status >= 400:
                        raise RuntimeError(f"V-Scheduler input upload failed: {text}")
                offset += UPLOAD_CHUNK

    @classmethod
    def _worker_graph(cls, graph, inputs, outputs):
        worker, new_id = cls._worker_nodes(graph)
        token = secrets.token_hex(8)
        encoded = {}
        artifacts = []
        for index, binding in enumerate(inputs):
            name = f"vos_{token}_in_{index}.pt"
            stream = BytesIO()
            torch.save(remote_value(binding["value"]), stream)
            encoded[name] = stream.getvalue()
            node_id = new_id()
            worker[node_id] = {"class_type": "SchedulerSubgraphInput", "inputs": {"file": name}}
            worker[binding["node"]]["inputs"][binding["input"]] = [node_id, 0]
        for index, binding in enumerate(outputs):
            name = f"vos_{token}_out_{index}.pt"
            artifacts.append(name)
            node_id = new_id()
            worker[node_id] = {"class_type": "SchedulerSubgraphOutput",
                               "inputs": {"value": [binding["node"], binding["slot"]], "file": name}}
        return worker, encoded, artifacts

    @classmethod
    async def execute(cls, placement, graph="{}", bindings="{}", **kwargs):
        selected = placements().get(placement)
        if selected is None:
            raise ValueError(f"unknown V-Scheduler placement {placement!r}")
        inner = json.loads(graph or "{}")
        mapping = json.loads(bindings or "{}")
        if not isinstance(inner, dict) or not inner or not isinstance(mapping, dict):
            raise ValueError("selection graph and bindings must be JSON objects")
        input_bindings = mapping.get("inputs") or []
        output_bindings = mapping.get("outputs") or []
        if len(output_bindings) > SUBGRAPH_SLOTS:
            raise ValueError(f"selection has more than {SUBGRAPH_SLOTS} outputs")
        for binding in input_bindings:
            binding["value"] = kwargs.get(binding["key"])
        upload_id = uuid.uuid4().hex
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_SECONDS + 60, connect=10)
        legacy = cls._legacy_ready(input_bindings, output_bindings)
        if legacy:
            worker, legacy_images = cls._legacy_graph(inner, input_bindings, output_bindings)
            encoded = {name: content for name, content in legacy_images}
        else:
            worker, encoded, artifacts = cls._worker_graph(inner, input_bindings, output_bindings)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            headers = {"Authorization": "Bearer " + TOKEN}
            await cls._upload_encoded(session, upload_id, encoded, headers)
            if legacy:
                request = {"placement": selected, "graph": worker, "timeout": TIMEOUT_SECONDS,
                           "image_inputs": [{"upload": upload_id, "name": name} for name in encoded]}
            else:
                request = {"placement": selected, "graph": worker, "timeout": TIMEOUT_SECONDS,
                           "uploads": [{"upload": upload_id, "name": name} for name in encoded],
                           "artifacts": artifacts}
            async with session.post(API_URL + "/compute/jobs", json=request, headers=headers) as response:
                text = await response.text()
                if response.status >= 400:
                    raise RuntimeError(f"V-Scheduler compute failed: {text}")
                body = json.loads(text)
        if legacy:
            images = body.get("images") or []
            if not images:
                raise RuntimeError("remote workflow returned no images")
            output = torch.cat([image_tensor(base64.b64decode(item)) for item in images], dim=0)
            values = [output]
        else:
            files = body.get("outputs") or {}
            values = []
            for name in artifacts:
                data = files.get(name)
                if not isinstance(data, str):
                    raise RuntimeError(f"remote output {name} is missing")
                values.append(torch.load(BytesIO(base64.b64decode(data)), map_location="cpu", weights_only=True))
        values.extend([None] * (SUBGRAPH_SLOTS - len(values)))
        return io.NodeOutput(*values)


class SchedulerComputeExtension(ComfyExtension):
    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [SchedulerCompute, SchedulerSubgraphCompute, SchedulerSubgraphInput, SchedulerSubgraphOutput]


async def comfy_entrypoint() -> SchedulerComputeExtension:
    return SchedulerComputeExtension()
