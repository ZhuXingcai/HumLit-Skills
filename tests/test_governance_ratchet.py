from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src" / "humlit"

# Ratchet ceilings (2026-12-29 baseline): debt may only decrease, never grow.
MAX_FILES_OVER_400_LINES = 16
MAX_SINGLE_FILE_LINES = 1645
MAX_SILENT_EXCEPT_PASS = 77
MAX_BARE_EXCEPT = 2


def _scan_source_metrics() -> tuple[list[tuple[str, int]], int, int, int]:
    over_400: list[tuple[str, int]] = []
    max_lines = 0
    silent_pass = 0
    bare_except = 0

    for path in sorted(SRC_DIR.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        line_count = len(text.splitlines())
        if line_count > max_lines:
            max_lines = line_count
        if line_count > 400:
            over_400.append((path.relative_to(ROOT).as_posix(), line_count))

        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    bare_except += 1
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    silent_pass += 1

    return over_400, max_lines, silent_pass, bare_except


def test_source_file_size_ratchet() -> None:
    over_400, max_lines, _, _ = _scan_source_metrics()
    assert len(over_400) <= MAX_FILES_OVER_400_LINES, (
        f"Files over 400 lines grew to {len(over_400)} "
        f"(ratchet ceiling: {MAX_FILES_OVER_400_LINES}): {over_400}"
    )
    assert max_lines <= MAX_SINGLE_FILE_LINES, (
        f"Largest source file grew to {max_lines} lines "
        f"(ratchet ceiling: {MAX_SINGLE_FILE_LINES}). Split modules instead of growing monoliths."
    )


def test_exception_hygiene_ratchet() -> None:
    _, _, silent_pass, bare_except = _scan_source_metrics()
    assert silent_pass <= MAX_SILENT_EXCEPT_PASS, (
        f"Silent 'except ...: pass' count grew to {silent_pass} "
        f"(ratchet ceiling: {MAX_SILENT_EXCEPT_PASS}). Log or return structured warnings instead."
    )
    assert bare_except <= MAX_BARE_EXCEPT, (
        f"Bare 'except:' count grew to {bare_except} "
        f"(ratchet ceiling: {MAX_BARE_EXCEPT}). Catch explicit exception types."
    )


def test_agents_dev_flow_profile_has_required_keys() -> None:
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "## 开发约定（dev-flow）" in agents
    assert "- 快测：" in agents and "{target}" in agents
    assert "- 门禁：" in agents
    assert "- 高风险：" in agents
