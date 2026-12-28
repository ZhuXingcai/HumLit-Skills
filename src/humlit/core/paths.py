"""Runtime paths for HumLit Skills."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Union


PathPart = Union[str, Path]
STATE_DIR_NAME = ".humlit"


def _find_git_root(start: Path) -> Optional[Path]:
    """Return the enclosing Git repository root, stopping before home/fs root."""
    try:
        home = Path.home().resolve()
    except RuntimeError:
        home = None

    cur = start
    while True:
        if (cur / ".git").exists():
            return cur
        if home is not None and cur == home:
            return None
        if cur.parent == cur:
            return None
        cur = cur.parent


def state_dir(base: Path | None = None) -> Path:
    """Return the active HumLit state directory.

    Resolution order when ``base`` is omitted:
    1. ``HUMLIT_STATE_DIR`` environment override.
    2. ``cwd / ".humlit"`` if it already exists.
    3. Nearest ancestor ``.humlit/`` strictly inside the enclosing Git repo
       (never crossing into or above ``Path.home()``).
    4. Default ``cwd / ".humlit"``.
    """
    if base is not None:
        return base.resolve() / STATE_DIR_NAME

    env_override = os.environ.get("HUMLIT_STATE_DIR", "").strip()
    if env_override:
        return Path(env_override).expanduser().resolve()

    cwd = Path.cwd().resolve()
    direct = cwd / STATE_DIR_NAME
    if direct.exists():
        return direct

    git_root = _find_git_root(cwd)
    if git_root is not None and cwd != git_root:
        try:
            home = Path.home().resolve()
        except RuntimeError:
            home = None
        cur = cwd.parent
        while True:
            if home is not None and cur == home:
                break
            candidate = cur / STATE_DIR_NAME
            if candidate.exists():
                return candidate
            if cur == git_root or cur.parent == cur:
                break
            cur = cur.parent

    return direct


def state_path(*parts: PathPart, base: Path | None = None) -> Path:
    """Resolve a path below the active state directory."""
    path = state_dir(base)
    for part in parts:
        path /= part
    return path
