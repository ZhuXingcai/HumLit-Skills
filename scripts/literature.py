"""
literature.py - HumLit Skills backward-compatible CLI shim (v2.0.0rc1)

Delegates to `humlit.main:main` under `src/humlit/`.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from humlit.main import main  # noqa: E402

if __name__ == "__main__":
    main()
