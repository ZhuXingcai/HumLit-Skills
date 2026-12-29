from __future__ import annotations

from pathlib import Path

import pytest


SLOW_TEST_FILES = {
    "test_platform_adversarial.py",
    "test_smoke_runner.py",
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Tag multi-process E2E, smoke, and adversarial tests as ``slow``."""
    slow_marker = pytest.mark.slow
    for item in items:
        filename = Path(str(item.fspath)).name
        if filename in SLOW_TEST_FILES or filename.endswith("_e2e.py"):
            item.add_marker(slow_marker)
