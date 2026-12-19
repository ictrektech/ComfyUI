"""Saved V-Scheduler credentials shared by gateway routes."""
import json
import os

from aiohttp import web

from . import config as cfg
from .. import scheduler

SCHEDULER_FILE = cfg.DATA / "scheduler.json"
SCHEDULER = {"url": "", "token": "", "source": "none", "saved_at": None}


def reload_scheduler_credentials():
    """Saved credentials win, so a token entered in the panel applies immediately."""
    url, token, saved_at, info = "", "", None, None
    try:
        info = SCHEDULER_FILE.stat()
        value = json.loads(SCHEDULER_FILE.read_text())
    except (OSError, ValueError, AttributeError):
        value = {}
    if isinstance(value, dict):
        url = value.get("url") if isinstance(value.get("url"), str) else ""
        token = value.get("token") if isinstance(value.get("token"), str) else ""
        saved_at = info.st_mtime if info and url and token else None
    source = "saved" if url and token else "none"
    if not token:
        url = (os.getenv("COMFYUI_SCHEDULER_URL") or "").rstrip("/")
        token = os.getenv("COMFYUI_SCHEDULER_TOKEN") or ""
        source = "environment" if token else "none"
    SCHEDULER.update(url=url.rstrip("/"), token=token, source=source, saved_at=saved_at)


def save_scheduler_credentials(url, token):
    SCHEDULER_FILE.parent.mkdir(parents=True, exist_ok=True)
    pending = SCHEDULER_FILE.with_name("scheduler.json.tmp")
    pending.unlink(missing_ok=True)
    with os.fdopen(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump({"url": url, "token": token}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(SCHEDULER_FILE)
    reload_scheduler_credentials()


def credential_status():
    """What the panel shows; the token itself never leaves the gateway."""
    return {"configured": bool(SCHEDULER["url"]) and len(SCHEDULER["token"]) >= 32,
            "url": SCHEDULER["url"], "source": SCHEDULER["source"],
            "saved_at": SCHEDULER["saved_at"]}


def scheduler_client():
    if not SCHEDULER["url"] or len(SCHEDULER["token"]) < 32:
        raise web.HTTPServiceUnavailable(reason="V-Scheduler credentials are not configured")
    return scheduler.Client(SCHEDULER["url"], SCHEDULER["token"])


reload_scheduler_credentials()
