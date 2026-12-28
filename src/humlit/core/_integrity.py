"""Cross-platform text integrity helpers (LF-normalized SHA-256)."""

from __future__ import annotations

import hashlib
from pathlib import Path


def normalized_text_sha256_str(text: str) -> str:
    """Return SHA-256 hex digest of UTF-8 text normalized to LF line endings."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def normalized_text_sha256(path: Path) -> str:
    """Return SHA-256 hex digest of a UTF-8 file normalized to LF line endings."""
    return normalized_text_sha256_str(path.read_text(encoding="utf-8"))
