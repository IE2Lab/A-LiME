"""Atomic persistence and process/thread-safe locks (macOS/Linux)."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


def paper_directory(root, doi):
    slug = re.sub(r"[^a-zA-Z0-9.-]+", "_", doi)[:130]
    return Path(root) / f"{slug}--{hashlib.sha256(doi.encode()).hexdigest()[:12]}"


@contextmanager
def locked(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield handle
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def save(path, manifest, *, indent=2):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".manifest-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(manifest, handle, indent=indent, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def checksum(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(128 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def reusable(directory, asset):
    if not asset.get("path") or not asset.get("sha256"):
        return False
    path = (directory / asset["path"]).resolve()
    if not path.is_relative_to(directory.resolve()) or not path.is_file():
        return False
    return path.stat().st_size == asset.get("bytes") and checksum(path) == asset["sha256"]
