"""VOS authentication and per-account ComfyUI workers."""
from urllib.parse import urlsplit

from .. import models
from ..downloads import Downloads
from . import compute, config
from .app import Gateway, app
from .auth import Login
from .compute import cleanup_compute_uploads
from .config import APP, BASE, COOKIE, EDITOR, INTERNAL, USERINFO
from .credentials import SCHEDULER, SCHEDULER_FILE, reload_scheduler_credentials
from .workspace import distributed_config, shared_model_gid, workspace_scope

MANAGED_WORKER = config.MANAGED_WORKER

__all__ = [
    "APP", "BASE", "COOKIE", "EDITOR", "INTERNAL", "USERINFO", "Downloads", "Gateway", "Login",
    "SCHEDULER", "SCHEDULER_FILE", "cleanup_compute_uploads", "compute", "config", "distributed_config",
    "app", "models", "reload_scheduler_credentials", "shared_model_gid", "urlsplit", "workspace_scope",
]
