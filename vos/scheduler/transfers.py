"""Verify read-only Model Hub weights or resumable private copies."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from aiohttp import web

from ..models import ALIASES, CATEGORIES, infer_category
from .hashing import _sha256
from .protocol import HEX64, MODEL_ID, WEIGHTS


class Transfers:
    """Verify read-only Model Hub weights or resumable private copies."""

    def __init__(self, root, shared):
        self.root = Path(root)
        self.shared = Path(shared)

    def _dir(self, transfer_id):
        if not HEX64.fullmatch(transfer_id):
            raise web.HTTPNotFound(reason="BACKEND_TRANSFER_NOT_FOUND")
        return self.root / transfer_id

    def _record(self, transfer_id):
        path = self._dir(transfer_id) / "manifest.json"
        if not path.is_file():
            raise web.HTTPNotFound(reason="BACKEND_TRANSFER_NOT_FOUND")
        return json.loads(path.read_text())

    def _write(self, transfer_id, receipt):
        directory = self._dir(transfer_id)
        directory.mkdir(parents=True, exist_ok=True)
        pending = directory / "receipt.tmp"
        pending.write_text(json.dumps(receipt))
        pending.replace(directory / "receipt.json")

    def shared_ready(self):
        return self.shared.is_dir() and os.access(self.shared, os.R_OK)

    def models(self):
        """Models this worker holds: transfers already verified against the shared mount."""
        available = {}
        for manifest in self.root.glob("*/manifest.json"):
            try:
                row = json.loads(manifest.read_text())
                receipt = json.loads((manifest.parent / "receipt.json").read_text())
            except (OSError, ValueError):
                continue
            if receipt.get("verified") is True and MODEL_ID.fullmatch(str(row.get("model_id") or "")):
                available[row["model_id"]] = row
        return available

    def create(self, manifest):
        source = manifest.get("source", "copy")
        if source not in {"shared", "copy"}:
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        model_id = manifest.get("model_id")
        if not MODEL_ID.fullmatch(str(model_id or "")):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        files = manifest.get("files")
        if not isinstance(files, list) or not 1 <= len(files) <= 32:
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        transfer_id = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        receipt_file = self._dir(transfer_id) / "receipt.json"
        if receipt_file.is_file():
            return self.read(transfer_id)
        receipt = {"transfer_id": transfer_id, "model_id": model_id, "source": source,
                   "verified": False, "files": []}
        for row in files:
            location = self._shared_path(row) if source == "shared" else self._copied_path(transfer_id, row)
            receipt["files"].append({
                "file_id": row["file_id"],
                "received_bytes": location.stat().st_size if location.is_file() else 0,
            })
        self._dir(transfer_id).mkdir(parents=True, exist_ok=True)
        (self._dir(transfer_id) / "manifest.json").write_text(json.dumps(manifest))
        self._write(transfer_id, receipt)
        return receipt

    def _shared_path(self, row):
        relative = row.get("shared_path")
        if not isinstance(relative, str) or not relative:
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        path = (self.shared / relative).resolve()
        if not path.is_relative_to(self.shared.resolve()):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        return path

    def _copied_path(self, transfer_id, row):
        relative = str(row.get("runtime_path") or "")
        file_id = str(row.get("file_id") or "")
        parts = relative.split("/")
        if (not MODEL_ID.fullmatch(file_id) or len(parts) < 2 or
            parts[0] not in CATEGORIES
            or any(not part or part in {".", ".."} or "\\" in part for part in parts)
            or parts[-1] != row.get("path") or Path(parts[-1]).suffix.lower() not in WEIGHTS):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        return self._dir(transfer_id) / "files" / file_id / parts[-1]

    def verified_links(self, transfer_id):
        manifest = self._record(transfer_id)
        if not self.read(transfer_id)["verified"]:
            raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
        if manifest.get("source") != "shared":
            return {Path(row["runtime_path"]): self._copied_path(transfer_id, row) for row in manifest["files"]}
        links = {}
        for row in manifest["files"]:
            parts = Path(row["shared_path"]).parts
            if len(parts) < 6 or parts[0] != "export":
                continue
            relative = parts[6:] if parts[4] == "snapshots" else parts[5:]
            if not relative:
                continue
            location = self._shared_path(row)
            if not location.is_file() or location.stat().st_size != row["size_bytes"]:
                raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
            categories = [ALIASES.get(name, name) for name in relative[:-1]]
            category = next((name for name in reversed(categories) if name in CATEGORIES), None)
            if category is None and len(relative) == 1:
                try:
                    category = infer_category(location)
                except Exception:
                    category = None
            if category:
                links[Path(category, *parts[1:4], *relative)] = location
        return links

    def read(self, transfer_id):
        file = self._dir(transfer_id) / "receipt.json"
        if not file.is_file():
            raise web.HTTPNotFound(reason="BACKEND_TRANSFER_NOT_FOUND")
        receipt = json.loads(file.read_text())
        if receipt["source"] == "copy":
            for row, item in zip(self._record(transfer_id)["files"], receipt["files"], strict=True):
                path = self._copied_path(transfer_id, row)
                item["received_bytes"] = path.stat().st_size if path.is_file() else 0
        return receipt

    def write(self, transfer_id, file_id, offset, content):
        manifest = self._record(transfer_id)
        row = next((row for row in manifest["files"] if row["file_id"] == file_id), None)
        if row is None or manifest.get("source", "copy") != "copy" or not content:
            raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
        path = self._copied_path(transfer_id, row)
        received = path.stat().st_size if path.is_file() else 0
        if offset > received or offset + len(content) > row["size_bytes"]:
            raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
        if offset < received:
            with path.open("rb") as stream:
                stream.seek(offset)
                if offset + len(content) > received or stream.read(len(content)) != content:
                    raise web.HTTPConflict(reason="BACKEND_TRANSFER_CONFLICT")
            return {"received_bytes": received}
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        return {"received_bytes": offset + len(content)}

    def complete(self, transfer_id):
        manifest = self._record(transfer_id)
        receipt = self.read(transfer_id)
        primary_verified = manifest.get("primary_verified") is True
        shared = manifest.get("source") == "shared"
        if primary_verified and (not shared or not os.statvfs(self.shared).f_flag & os.ST_RDONLY):
            raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
        for row, entry in zip(manifest["files"], receipt["files"], strict=True):
            path = self._shared_path(row) if shared else self._copied_path(transfer_id, row)
            if (not path.is_file() or path.stat().st_size != row["size_bytes"]
                    or (not primary_verified and _sha256(path) != row["sha256"])):
                raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
            if primary_verified:
                with path.open("rb") as stream:
                    if not stream.read(1):
                        raise web.HTTPConflict(reason="WEIGHT_SHARED_UNAVAILABLE")
            entry["received_bytes"] = row["size_bytes"]
        receipt["verified"] = True
        self._write(transfer_id, receipt)
        return receipt

    def delete_model(self, model_id):
        if not MODEL_ID.fullmatch(model_id):
            raise web.HTTPUnprocessableEntity(reason="BACKEND_TRANSFER_INVALID")
        removed = 0
        for directory in self.root.glob("*"):
            manifest = directory / "manifest.json"
            try:
                if json.loads(manifest.read_text()).get("model_id") != model_id:
                    continue
            except (OSError, ValueError):
                continue
            for child in sorted(directory.rglob("*"), reverse=True):
                child.unlink(missing_ok=True)
            directory.rmdir()
            removed += 1
        return {"deleted_transfers": removed}
