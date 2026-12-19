"""V-Scheduler worker protocol: settings, identifiers, and the business error."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from pathlib import Path

import aiohttp

LOGGER = logging.getLogger(__name__)

MODE = "application-backend-v1"
APPLICATION = "comfyui"
TASK_TYPE = "comfyui.workflow"
CONFIG_ENV = "V_SCHEDULER_BACKEND_CONFIG_B64"
CHANNEL_ENV = "V_SCHEDULER_BACKEND_CHANNEL_TOKEN"
MAX_CHUNK = 1024 * 1024
UPLOAD_CHUNK = 512 * 1024
MAX_GRAPH_BODY = 2 * 1024 * 1024
POLL = 0.5
ATTEMPT = re.compile(r"[0-9a-f][0-9a-f-]{0,95}")
HEX64 = re.compile(r"[0-9a-f]{64}")
MODEL_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}")
ARTIFACT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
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


class Rejected(RuntimeError):
    """V-Scheduler refused the request; ``code`` is its business code."""

    def __init__(self, code, status):
        super().__init__(code)
        self.code = code
        self.status = status
