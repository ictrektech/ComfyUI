"""Per-account workspaces and bundled node setup."""
import hashlib
import json
import os
import shutil
import stat
from pathlib import Path

import aiohttp
from aiohttp import web
from urllib.parse import urlsplit

from . import config as cfg
from .credentials import scheduler_client
from .. import scheduler


def workspace_scope(subject):
    return hashlib.sha256(("comfyui-workspace:" + subject).encode()).hexdigest()[:32]


def distributed_config(workspace):
    return workspace / "custom_nodes" / "ComfyUI-Distributed" / "gpu_config.json"


def cuda_device_groups():
    groups = set()
    for pattern in ("nvmap", "nvidia*", "dri/renderD*"):
        for path in Path("/dev").glob(pattern):
            try:
                node = path.stat()
            except FileNotFoundError:
                continue
            if stat.S_ISCHR(node.st_mode) and node.st_gid and node.st_mode & stat.S_IRGRP:
                groups.add(node.st_gid)
    return sorted(groups)


def shared_model_groups():
    groups = set()
    for path in (cfg.SHARED, cfg.SHARED / "export"):
        try:
            directory = path.stat()
        except OSError:
            continue
        if stat.S_ISDIR(directory.st_mode) and directory.st_gid and directory.st_mode & stat.S_IXGRP:
            groups.add(directory.st_gid)
    return groups


def shared_model_gid():
    """Group the model reader must run in; NFSv4 does not grant supplementary groups."""
    try:
        directory = cfg.SHARED.stat()
    except OSError:
        return None
    return directory.st_gid or None


class WorkspaceMixin:
    def workspace(self, subject):
        name = hashlib.sha256(subject.encode()).hexdigest()
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO accounts(subject) VALUES (?)", (name,))
            uid = self.db.execute("SELECT uid FROM accounts WHERE subject = ?", (name,)).fetchone()[0] + 20000
        workspace = cfg.DATA / name
        if not workspace.exists():
            workspace.mkdir(mode=0o700)
            os.chown(workspace, uid, uid)
        if workspace.is_symlink() or workspace.stat().st_uid != uid:
            raise web.HTTPServiceUnavailable(reason="Workspace ownership mismatch")
        tmp = workspace / "tmp"
        if not tmp.exists():
            tmp.mkdir(mode=0o700)
            os.chown(tmp, uid, uid)
        return workspace, uid

    def bundled_nodes(self, workspace, uid, origin, subject):
        """Custom-node directory for one ComfyUI process: read-only packs are linked, stateful ones are copied."""
        nodes = workspace / "custom_nodes"
        if not nodes.exists():
            nodes.mkdir(mode=0o700)
            os.chown(nodes, uid, uid)
        for source in (cfg.VOS / "vendor").iterdir():
            target = nodes / source.name
            if not cfg.PACKS.get(source.name):
                if not target.exists():
                    target.symlink_to(source)
                continue
            stamp_file = nodes / f".{source.name}.stamp"
            stamp = str(max(path.stat().st_mtime_ns for path in (source, *source.rglob("*"))))
            # The pack writes gpu_config.json inside its own directory, so the copy's mtime is no stamp.
            if target.is_dir() and stamp_file.exists() and stamp_file.read_text() == stamp:
                continue
            config = target / "gpu_config.json"
            saved = config.read_bytes() if config.is_file() else None
            if target.is_symlink():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)
            shutil.copytree(source, target)
            for path in [target, *target.rglob("*")]:
                os.chown(path, uid, uid)
            if saved is not None:
                config.write_bytes(saved)
                os.chmod(config, 0o600)
                os.chown(config, uid, uid)
            stamp_file.write_text(stamp)
            os.chown(stamp_file, uid, uid)
        # ComfyUI-Distributed posts worker results here, so the compute node must be able to reach it.
        config = distributed_config(workspace)
        if origin and config.parent.is_dir():
            settings = json.loads(config.read_text()) if config.exists() else {}
            settings.setdefault("master", {})["host"] = f"{origin}/editor/workspace/{workspace_scope(subject)}"
            config.write_text(json.dumps(settings, indent=2))
            os.chmod(config, 0o600)
            os.chown(config, uid, uid)
        return nodes

    async def distributed_workers(self, subject):
        """Point the pack's worker list at this application's running deployments.

        The pack rewrites the whole file on every save, so this runs on each editor open and panel
        refresh to put the entries back. A worker keeps its own enabled flag, and a deployment that
        is gone loses its entry. Best effort: the editor works without it.
        """
        try:
            workspace, uid = self.workspace(subject)
            config = distributed_config(workspace)
            if not config.is_file():
                return
            client = scheduler_client()
            async with client.session() as session:
                rows = await client.placements(session, cfg.APP)
            settings = json.loads(config.read_text())
            known = {worker.get("id"): worker for worker in settings.get("workers") or [] if isinstance(worker, dict)}
            workers = [worker for worker_id, worker in known.items()
                       if not str(worker_id or "").startswith(cfg.MANAGED_WORKER)]
            typed = {(worker.get("host"), worker.get("port")) for worker in workers}
            for row in rows:
                address = urlsplit(row["endpoint"])
                if not address.hostname or not address.port or (address.hostname, address.port) in typed:
                    continue
                worker_id = cfg.MANAGED_WORKER + row["deployment_id"]
                workers.append({"id": worker_id, "name": row["node_name"], "host": address.hostname,
                                "port": address.port, "cuda_device": 0,
                                "enabled": (known.get(worker_id) or {}).get("enabled", True),
                                "extra_args": "", "type": "remote"})
            if workers == settings.get("workers"):
                return
            settings["workers"] = workers
            pending = config.with_name(config.name + ".tmp")
            pending.write_text(json.dumps(settings, indent=2))
            os.chmod(pending, 0o600)
            os.chown(pending, uid, uid)
            os.replace(pending, config)
        except (web.HTTPServiceUnavailable, scheduler.Rejected, aiohttp.ClientError, TimeoutError,
                OSError, TypeError, ValueError):
            return
