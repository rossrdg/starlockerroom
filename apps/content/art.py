"""The picture files behind the rewards: where they are and their fingerprint.

Pictures live under ``settings.ART_DIR`` (static/). They are hashed whole, byte
for byte: unlike text, a re-saved picture is a different picture and has to be
looked at again. The hash is cached by size and modification time, so a page
that shows thirty rewards does not read thirty files on every request.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from django.conf import settings

_cache: dict[tuple[str, int, int], str] = {}


def path_of(art: str) -> Path:
    return Path(settings.ART_DIR) / art


def file_hash(art: str) -> str | None:
    """SHA-256 of the file, or None when there is no file (yet)."""
    if not art:
        return None
    path = path_of(art)
    try:
        stat = path.stat()
    except OSError:
        return None
    if not path.is_file():
        return None
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    digest = _cache.get(key)
    if digest is None:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        _cache[key] = digest
    return digest
