"""The fingerprint of a piece of content.

A verified day carries the hash of the exact text that was read and signed off.
Whitespace is normalised so that reflowing a paragraph in an editor does not
unverify a day, while any change to a word does.
"""

from __future__ import annotations

import hashlib
import re

_WHITESPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def content_hash(text: str) -> str:
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()
