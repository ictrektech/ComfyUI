"""Project shared Model Hub weights into native ComfyUI folders."""
import json
import logging
import re

from aiohttp import web

from . import config as cfg
from .. import models, scheduler


def shared_relative(entry):
    """Path of a Model Hub model relative to the shared mount root."""
    path = str(entry.get("access_path") or "")
    if not path.startswith("/data/"):
        raise web.HTTPUnprocessableEntity(reason="model is not published on the shared model hub")
    return path[len("/data/"):].rstrip("/")


def worker_repositories():
    registry_path = cfg.SHARED / "registry" / "models.json"
    if registry_path.is_file():
        registry = json.loads(registry_path.read_text())
    else:
        registry = {f"{source}://{folder.parent.parent.name}/{folder.parent.name}":
                    {"source": source, "status": "ready"}
                    for source in ("hf", "ms") for folder in (cfg.SHARED / "export" / source).glob("*/*/current")}
    for repo, row in registry.items():
        if not re.fullmatch(r"(hf|ms)://[\w.\-]+/[\w.\-]+", repo):
            continue
        source, name = repo.split("://", 1)
        if row.get("source") == source and row.get("status") == "ready":
            yield {**row, "model_id": repo, "access_path": f"/data/export/{source}/{name}/current"}


def refresh_worker_weights(copied):
    try:
        rows = list(worker_repositories())
        models.sync_links(cfg.PROJECTION, {**models.catalog_links(rows, cfg.SHARED), **copied})
    except (OSError, ValueError, AttributeError):
        logging.getLogger(__name__).debug("Shared ComfyUI model index is unavailable")


def shared_manifest_files(entry, files):
    source = (cfg.SHARED / shared_relative(entry)).resolve(strict=True)
    if not source.is_relative_to(cfg.SHARED.resolve()) or not 1 <= len(files) <= 32:
        raise web.HTTPUnprocessableEntity(reason="invalid shared weight set")
    selected = []
    for index, filename in enumerate(sorted(files)):
        path = source / filename
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(source) or not resolved.is_file():
            raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
        selected.append({"file_id": f"file_{index}", "path": path.name, "size_bytes": resolved.stat().st_size,
                         "sha256": scheduler.source_sha256(source, resolved),
                         "shared_path": path.relative_to(cfg.SHARED.resolve()).as_posix()})
    return selected


def worker_manifest(model_id):
    entry = next((row for row in worker_repositories() if scheduler.model_identifier(row) == model_id), None)
    if entry is None:
        raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
    root = (cfg.SHARED / shared_relative(entry)).resolve(strict=True)
    links = models.catalog_links([entry], cfg.SHARED)
    files = {path.relative_to(root).as_posix() for path in links.values() if path.is_file() and path.is_relative_to(root)}
    return {"source": "shared", "model_id": model_id, "files": shared_manifest_files(entry, files)}


IMAGE_STUDIO_MODEL_FIELDS = ("key", "id", "name", "description", "family", "capabilities", "source", "status",
                             "progress", "downloaded_bytes", "total_bytes", "size", "error")


def image_studio_model_list(rows):
    """Keep the fields the model dialog shows, including variant rows."""
    def item(row):
        result = {field: row.get(field) for field in IMAGE_STUDIO_MODEL_FIELDS if field in row}
        if isinstance(row.get("variants"), list):
            result["variants"] = [item(variant) for variant in row["variants"] if isinstance(variant, dict)]
        return result
    return [item(row) for row in rows if isinstance(row, dict)]
