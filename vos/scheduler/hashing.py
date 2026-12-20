"""Weight file checksums cached by the shared manifest receipt."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache

from .protocol import HEX64, MAX_CHUNK


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(MAX_CHUNK):
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=512)
def _current_sha256(path, fingerprint):
    return _sha256(path)


def source_sha256(snapshot, path):
    stat = path.stat()
    fingerprint = (stat.st_dev, stat.st_ino, stat.st_size, *divmod(stat.st_mtime_ns, 1_000_000_000),
                   *divmod(stat.st_ctime_ns, 1_000_000_000))
    try:
        receipt = json.loads((snapshot / ".vos-weight-checksums.lock").read_text())[path.relative_to(snapshot).as_posix()]
        if receipt["fingerprint"] == list(fingerprint) and HEX64.fullmatch(receipt["sha256"]):
            return receipt["sha256"]
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return _current_sha256(path, fingerprint)
