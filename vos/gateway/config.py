"""Runtime configuration and constants for the VOS gateway."""
import os
import secrets
from pathlib import Path

from .. import scheduler

APP = "com.ictrek.comfyui"
BASE = f"/app/{APP}/"
EDITOR = BASE + "editor/"
COOKIE = "__Secure-vos-comfyui"
VOS = Path(__file__).resolve().parents[1]
ROOT = VOS.parent
WORKER = scheduler.worker_config()
WORKER_SUBJECT = "v-scheduler-worker"
DATA = Path(os.getenv("COMFYUI_DATA_DIR", "/data"))
# A worker runs on a compute node, where the node agent mounts the share at /modelhub-shared.
SHARED = Path(os.getenv("COMFYUI_MODEL_HUB_MOUNT", "/modelhub-shared" if WORKER else "/modelhub"))
PROJECTION = Path(os.getenv("COMFYUI_MODEL_INDEX", "/run/comfyui/models"))
# Only an application instance has a VOS identity service to validate editor sessions against.
USERINFO = "" if WORKER else os.environ["VOS_USERINFO_URL"]
HUB = os.getenv("COMFYUI_MODEL_HUB_URL", "http://v-scheduler-model-hub:6005")
IMAGE_STUDIO = (os.getenv("IMAGE_STUDIO_API_URL") or "http://image-studio-backend:5000").rstrip("/")
SLOTS = max(1, min(4, int(os.getenv("COMFYUI_MAX_WORKERS", "1"))))
# Vendored packs that load even though custom nodes are disabled. A true value means the pack writes
# next to its code, so each user gets a writable copy instead of a link into the read-only image.
PACKS = {"ComfyUI-GGUF": False, "ComfyUI-Distributed": True}
# A worker posts its results and heartbeats to these paths; the scope in the URL stands in for the session.
CALLBACK_PATHS = ("distributed/job_complete", "distributed/heartbeat")
# Deployments the gateway adds to the distributed pack's worker list, so nobody types a node address.
MANAGED_WORKER = "vsp-"
COMPUTE_UPLOADS = DATA / "compute-uploads"
MAX_COMPUTE_UPLOAD = 512 * 1024 * 1024
MAX_COMPUTE_UPLOAD_CHUNK = 1024 * 1024
MAX_COMPUTE_JSON = 2 * 1024 * 1024
COMPUTE_UPLOAD_TTL = 3600
IDLE = 600
STARTUP_TIMEOUT = 180
# asyncio keeps only a weak reference to a task, so a fire-and-forget sync must be held here.
BACKGROUND = set()
INTERNAL = secrets.token_urlsafe(32)
STATIC = frozenset({"assets", "locales", "scripts", "extensions", "templates", "docs", "favicon.ico"})
HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                 "te", "trailer", "transfer-encoding", "upgrade"})
