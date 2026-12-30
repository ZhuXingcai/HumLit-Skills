"""Tests for M3 CLI convergence (42 -> 32 public commands + 10 hidden aliases)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "scripts" / "literature.py"


def _run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ENTRY), *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def test_top_level_help_lists_32_public_commands_without_suppress_leak():
    proc = _run("--help")
    assert proc.returncode == 0
    assert "==SUPPRESS==" not in proc.stdout
    for hidden in (
        "format-profile",
        "review-rubric",
        "journal-profile",
        "cite-source-template",
        "qual-codebook-template",
        "theory-catalog",
        "batch-download",
        "pdf-meta",
    ):
        assert f"\n    {hidden} " not in proc.stdout


def test_converged_public_submodes_emit_valid_single_json(tmp_path):
    # 1. Template / catalog submodes
    for cmd_args in (
        ("format-check", "--init-profile"),
        ("review-signals", "--init-rubric"),
        ("journal-check", "--init-profile"),
        ("cite-source", "--init-template", "--type", "ancient"),
        ("qual-code", "--init-template"),
        ("theory-match", "--list", "--query", "资本"),
        ("library", "--list-projects"),
    ):
        proc = _run(*cmd_args, cwd=tmp_path)
        assert proc.returncode == 0, f"{cmd_args} failed: {proc.stderr}"
        parsed = json.loads(proc.stdout)
        assert isinstance(parsed, dict)

    # 2. Missing filepath returns structured JSON error instead of crashing
    for cmd in ("format-check", "review-signals", "journal-check"):
        proc = _run(cmd, cwd=tmp_path)
        assert proc.returncode == 0
        data = json.loads(proc.stdout)
        assert data["status"] == "error"
        assert data["code"] == "FILE_REQUIRED"

    # 3. Conflicting --doi + batch mode returns structured error
    proc = _run("download", "--doi", "10.1000/test", "--from-session", cwd=tmp_path)
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["status"] == "error"
    assert data["code"] == "CONFLICTING_ARGS"

    # 4. read-paper --meta on non-PDF returns NOT_PDF
    md = tmp_path / "note.md"
    md.write_text("# Demo\n", encoding="utf-8")
    proc = _run("read-paper", str(md), "--meta", cwd=tmp_path)
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["code"] == "NOT_PDF"


def test_deprecated_alias_still_runs_and_records_harness_notice(tmp_path):
    proc = _run("projects", cwd=tmp_path)
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["status"] == "success"
    assert data["_harness"]["deprecated_alias"]["alias"] == "projects"
    assert "library --list-projects" in data["_harness"]["deprecated_alias"]["replacement"]


def test_download_checkpoint_loads_legacy_batch_download_cmd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from humlit.core import ledger

    rid = ledger.save_run_checkpoint(
        "legacy-cp",
        "batch-download",
        ["https://kns.cnki.net/a"],
        [],
        [{"url": "https://kns.cnki.net/a", "error": "timeout"}],
    )
    assert rid.startswith("dl_")
    loaded = ledger.load_run_checkpoint("legacy-cp", "latest", cmd="download")
    assert loaded is not None
    assert loaded["run_id"] == rid
