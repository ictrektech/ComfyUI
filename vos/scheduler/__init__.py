"""V-Scheduler worker contract and control-plane client for VOS deployments."""
from .client import Client
from .executions import Executions
from .hashing import source_sha256
from .protocol import (
    APPLICATION, ARTIFACT, ATTEMPT, CHANNEL_ENV, CONFIG_ENV, HEX64, MAX_CHUNK, MAX_GRAPH_BODY,
    MODEL_ID, MODE, POLL, TASK_TYPE, UPLOAD_CHUNK, WEIGHTS, Rejected, execution_settings,
    hub_models, model_identifier, worker_config,
)
from .transfers import Transfers
from .worker_routes import install

__all__ = [
    "APPLICATION", "ARTIFACT", "ATTEMPT", "CHANNEL_ENV", "CONFIG_ENV", "HEX64", "MAX_CHUNK",
    "MAX_GRAPH_BODY", "MODEL_ID", "MODE", "POLL", "TASK_TYPE", "UPLOAD_CHUNK", "WEIGHTS",
    "Rejected", "execution_settings", "hub_models", "model_identifier", "worker_config",
    "Client", "Executions", "Transfers", "install", "source_sha256",
]
