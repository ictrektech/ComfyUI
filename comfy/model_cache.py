"""Container-local cache for model files loaded from a read-only shared mount."""

import hashlib
import json
import logging
import os
import shutil
import stat as stat_module
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None

LOGGER = logging.getLogger(__name__)
_CHUNK = 1024 * 1024
_PROGRESS_STEP = 64 * 1024 * 1024
_THREAD_LOCK = threading.Lock()


def root():
    value = os.getenv("COMFYUI_MODEL_CACHE")
    return os.path.abspath(value) if value else None


def source_root():
    value = os.getenv("COMFYUI_MODEL_CACHE_SOURCE")
    return os.path.abspath(value) if value else None


def _within(path, directory):
    try:
        return os.path.commonpath(
            [os.path.abspath(path), os.path.abspath(directory)]
        ) == os.path.abspath(directory)
    except ValueError:
        return False


def fingerprint(path):
    state = os.stat(path)
    return [
        state.st_dev,
        state.st_ino,
        state.st_size,
        state.st_mtime_ns,
        state.st_ctime_ns,
    ]


def source_allowed(source):
    scope = source_root()
    if scope is None:
        return True
    try:
        scope = os.path.realpath(scope)
        target = os.path.realpath(source)
        if not _within(target, scope):
            return False
        if hasattr(os, "statvfs") and hasattr(os, "ST_RDONLY"):
            if not os.statvfs(scope).f_flag & os.ST_RDONLY:
                return False
    except (OSError, ValueError):
        return False
    return True


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _write_json(path, value):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix=".meta-", dir=directory, delete=False
        ) as temp:
            temp_path = temp.name
            json.dump(value, temp)
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def _remove(paths):
    for path in paths:
        try:
            os.unlink(path)
        except OSError:
            pass


def valid(cache):
    if os.path.islink(cache) or not os.path.isfile(cache):
        return False
    meta = _read_json(cache + ".meta.json")
    if not meta:
        return False
    try:
        size = os.path.getsize(cache)
    except OSError:
        return False
    if meta.get("size_bytes") != size:
        return False
    digest = meta.get("sha256")
    if not isinstance(digest, str) or len(digest) != 64:
        return False
    recorded = meta.get("cache_fingerprint")
    if not isinstance(recorded, list):
        return False
    try:
        current = fingerprint(cache)
    except OSError:
        return False
    return current == recorded


@contextmanager
def _lock(cache):
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with _THREAD_LOCK:
        if fcntl is None:
            yield
            return
        with open(cache + ".lock", "a+b") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)


def _write_part_meta(path, source, source_fingerprint, size, received):
    _write_json(
        path,
        {
            "source": os.path.realpath(source),
            "fingerprint": source_fingerprint,
            "size_bytes": size,
            "received_bytes": received,
        },
    )


def _part_size(part, part_meta, source_fingerprint, size):
    if os.path.islink(part) or not os.path.isfile(part):
        _remove((part, part_meta))
        return 0
    meta = _read_json(part_meta)
    try:
        current = os.path.getsize(part)
    except OSError:
        _remove((part, part_meta))
        return 0
    if (
        not meta
        or meta.get("fingerprint") != source_fingerprint
        or meta.get("size_bytes") != size
        or current > size
    ):
        _remove((part, part_meta))
        return 0
    return current


def cache_file(source, cache):
    try:
        with _lock(cache):
            if valid(cache):
                return cache
            if not source_allowed(source):
                LOGGER.warning(
                    "Model cache skipped outside read-only shared scope: %s", source
                )
                return source
            source_state = os.stat(source)
            if not stat_module.S_ISREG(source_state.st_mode):
                return source
            source_fingerprint = fingerprint(source)
            size = source_state.st_size
            directory = os.path.dirname(cache)
            os.makedirs(directory, exist_ok=True)
            _remove((cache, cache + ".meta.json"))
            part = cache + ".part"
            part_meta = cache + ".part.json"
            offset = _part_size(part, part_meta, source_fingerprint, size)
            required = max(0, size - offset)
            try:
                free = shutil.disk_usage(directory).free
            except OSError:
                free = None
            if free is not None and free < required:
                LOGGER.warning(
                    "Model cache disk space is insufficient for %s; using shared file",
                    source,
                )
                return source
            _write_part_meta(part_meta, source, source_fingerprint, size, offset)
            LOGGER.info(
                "Model cache %s: %s (%d/%d bytes)",
                "resume" if offset else "copy",
                source,
                offset,
                size,
            )
            hasher = hashlib.sha256()
            if offset:
                with open(part, "rb") as existing:
                    while chunk := existing.read(_CHUNK):
                        hasher.update(chunk)
            next_meta = offset + _PROGRESS_STEP
            with open(source, "rb") as stream, open(part, "ab") as output:
                if offset:
                    stream.seek(offset)
                while chunk := stream.read(_CHUNK):
                    output.write(chunk)
                    hasher.update(chunk)
                    offset += len(chunk)
                    if offset >= next_meta:
                        output.flush()
                        _write_part_meta(
                            part_meta, source, source_fingerprint, size, offset
                        )
                        next_meta = offset + _PROGRESS_STEP
                output.flush()
                os.fsync(output.fileno())
            try:
                current_fingerprint = fingerprint(source)
            except OSError:
                current_fingerprint = None
            if current_fingerprint != source_fingerprint or offset != size:
                _remove((part, part_meta))
                LOGGER.warning("Model cache source changed during copy: %s", source)
                return source
            meta_path = cache + ".meta.json"
            try:
                os.replace(part, cache)
            except OSError:
                _remove((meta_path,))
                raise
            _write_json(
                meta_path,
                {
                    "source": os.path.realpath(source),
                    "size_bytes": size,
                    "fingerprint": source_fingerprint,
                    "cache_fingerprint": fingerprint(cache),
                    "sha256": hasher.hexdigest(),
                },
            )
            _remove((part_meta,))
            LOGGER.info("Model cache ready: %s", cache)
            return cache
    except OSError:
        LOGGER.warning("Model cache copy failed for %s; using shared file", source)
        return source


def list_entries(cache_root):
    root_path = Path(os.path.abspath(cache_root))
    entries = {}
    if not root_path.is_dir():
        return {"items": [], "total_bytes": 0}
    for meta_file in root_path.rglob("*.meta.json"):
        if meta_file.is_symlink() or not meta_file.is_file():
            continue
        relative_meta = meta_file.relative_to(root_path).as_posix()
        relative = relative_meta[: -len(".meta.json")]
        if not relative or relative in entries:
            continue
        meta = _read_json(meta_file) or {}
        cache = str(root_path / relative)
        cached_bytes = 0
        if os.path.isfile(cache) and not os.path.islink(cache):
            try:
                cached_bytes = os.path.getsize(cache)
            except OSError:
                cached_bytes = 0
        entries[relative] = {
            "path": relative,
            "cached": cached_bytes > 0,
            "size_bytes": meta.get("size_bytes", cached_bytes),
            "cached_bytes": cached_bytes,
            "partial_bytes": _partial_size(cache),
            "source": meta.get("source"),
            "sha256": meta.get("sha256"),
        }
    for part_meta in root_path.rglob("*.part.json"):
        if part_meta.is_symlink() or not part_meta.is_file():
            continue
        relative_part = part_meta.relative_to(root_path).as_posix()
        relative = relative_part[: -len(".part.json")]
        if not relative or relative in entries:
            continue
        meta = _read_json(part_meta) or {}
        cache = str(root_path / relative)
        entries[relative] = {
            "path": relative,
            "cached": os.path.isfile(cache) and not os.path.islink(cache),
            "size_bytes": meta.get("size_bytes", 0),
            "cached_bytes": 0,
            "partial_bytes": _partial_size(cache),
            "source": meta.get("source"),
            "sha256": None,
        }
    items = sorted(entries.values(), key=lambda item: item["path"])
    return {
        "items": items,
        "total_bytes": sum(
            item["cached_bytes"] + item["partial_bytes"] for item in items
        ),
    }


def _partial_size(cache):
    part = cache + ".part"
    if os.path.isfile(part) and not os.path.islink(part):
        try:
            return os.path.getsize(part)
        except OSError:
            return 0
    return 0


def delete_entry(cache_root, relative):
    if (
        not isinstance(relative, str)
        or not relative
        or os.path.isabs(relative)
        or "\\" in relative
    ):
        raise ValueError("invalid model cache path")
    parts = relative.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("invalid model cache path")
    root_path = os.path.abspath(cache_root)
    root_real = os.path.realpath(root_path)
    cache = os.path.abspath(os.path.join(root_path, *parts))
    if not _within(cache, root_path):
        raise ValueError("invalid model cache path")
    parent = os.path.dirname(cache)
    if not os.path.isdir(parent):
        return {"deleted": False}
    if not _within(os.path.realpath(parent), root_real):
        raise ValueError("invalid model cache path")
    deleted = False
    try:
        with _lock(cache):
            for path in (
                cache,
                cache + ".meta.json",
                cache + ".part",
                cache + ".part.json",
            ):
                if os.path.islink(path) or os.path.isfile(path):
                    os.unlink(path)
                    deleted = True
    except OSError:
        return {"deleted": deleted}
    return {"deleted": deleted}


def clear_entries(cache_root):
    removed = 0
    for entry in list_entries(cache_root)["items"]:
        try:
            if delete_entry(cache_root, entry["path"]).get("deleted"):
                removed += 1
        except ValueError:
            continue
    return {"deleted": removed}
