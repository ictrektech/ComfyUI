"""Run a prompt graph on another node through V-Scheduler.

The gateway holds the Scheduler service identity, submits the task, and
downloads the result files. This node only renders a template and asks for it.
The sidebar panel for deploying and registering nodes lives in ``web/``.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
import urllib.request
from io import BytesIO
from pathlib import Path

import aiohttp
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
TEMPLATES = Path(__file__).resolve().parent / "scheduler_workflows"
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


class SchedulerComputeExtension(ComfyExtension):
    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [SchedulerCompute]


async def comfy_entrypoint() -> SchedulerComputeExtension:
    return SchedulerComputeExtension()
