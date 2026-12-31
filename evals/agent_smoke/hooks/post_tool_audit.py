#!/usr/bin/env python3
"""Post-tool audit hook with cross-platform monotonic call_no and state_fingerprint (pure stdlib)."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional, Sequence


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _append_locked_trace(audit_dir: Path, builder) -> Dict[str, Any]:
    """Assign strictly monotonic call_no and append trace.jsonl under one cross-platform lockfile."""
    audit_dir.mkdir(parents=True, exist_ok=True)
    seq_file = audit_dir / ".call_seq"
    lock_file = audit_dir / ".call_seq.lock"
    deadline = time.monotonic() + 5.0
    fd = None
    while time.monotonic() < deadline:
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            time.sleep(0.01)
    try:
        current = 0
        if seq_file.is_file():
            raw = seq_file.read_text(encoding="utf-8").strip()
            if raw.isdigit():
                current = int(raw)
        nxt = current + 1
        tmp_fd, tmp_name = tempfile.mkstemp(prefix=".seq_", dir=str(audit_dir))
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(str(nxt))
            os.replace(tmp_name, seq_file)
        except Exception:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        record = builder(nxt)
        trace_path = audit_dir / "trace.jsonl"
        with trace_path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record
    finally:
        if fd is not None:
            os.close(fd)
            lock_file.unlink(missing_ok=True)


def compute_state_fingerprint(workspace_root: Path, exclude_dirs: Sequence[str] = ("audit",)) -> str:
    """Hash relative paths, byte lengths, and file digests across workspace_root."""
    ws = workspace_root.resolve()
    excl = set(exclude_dirs)
    h = hashlib.sha256()
    entries = []
    if ws.exists():
        for path in sorted(ws.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ws)
            if rel.parts and rel.parts[0] in excl:
                continue
            file_hash = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            entries.append(f"{rel.as_posix()}:{path.stat().st_size}:{file_hash}")
    for line in entries:
        h.update((line + "\n").encode("utf-8"))
    return h.hexdigest()[:24]


def _classify_json_status(stdout_text: str) -> str:
    stripped = stdout_text.strip()
    if not stripped:
        return "empty"
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return str(parsed.get("status", "unknown"))
        return "json_non_object"
    except json.JSONDecodeError:
        return "non_json"


def record_post_tool(
    *,
    audit_dir: Path,
    workspace_root: Path,
    run_id: str,
    tool_name: str,
    command: str,
    args: Sequence[str],
    target: str,
    exit_code: int,
    stdout_text: str,
    duration_ms: int,
    tokens_used: int = 350,
    stderr_text: str = "",
) -> Dict[str, Any]:
    """Append one audited tool-call event to audit_dir/trace.jsonl under a single lockfile."""
    args_hash = hashlib.sha256(json.dumps(list(args), ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    json_status = _classify_json_status(stdout_text)
    is_error = (exit_code != 0) or (json_status in {"error", "non_json", "empty", "json_non_object"})
    state_fp = compute_state_fingerprint(workspace_root)

    def _build(call_no: int) -> Dict[str, Any]:
        return {
            "ts": _utc_iso(),
            "run_id": run_id,
            "call_no": call_no,
            "tool_name": tool_name,
            "command": command,
            "target": target,
            "args_hash": args_hash,
            "exit_code": int(exit_code),
            "json_status": json_status,
            "is_error": bool(is_error),
            "duration_ms": int(duration_ms),
            "stdout_bytes": len(stdout_text.encode("utf-8")),
            "stderr_excerpt": stderr_text.strip()[:240],
            "state_fingerprint": state_fp,
            "tokens_used": int(tokens_used),
        }

    return _append_locked_trace(audit_dir, _build)


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({"status": "error", "message": "empty payload"}))
        return 1
    p = json.loads(raw)
    rec = record_post_tool(
        audit_dir=Path(p["audit_dir"]),
        workspace_root=Path(p["workspace_root"]),
        run_id=str(p["run_id"]),
        tool_name=str(p.get("tool_name", "humlit_cli")),
        command=str(p.get("command", "")),
        args=[str(a) for a in p.get("args", [])],
        target=str(p.get("target", "")),
        exit_code=int(p.get("exit_code", 0)),
        stdout_text=str(p.get("stdout_text", "")),
        duration_ms=int(p.get("duration_ms", 0)),
        tokens_used=int(p.get("tokens_used", 350)),
        stderr_text=str(p.get("stderr_text", "")),
    )
    print(json.dumps(rec, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
