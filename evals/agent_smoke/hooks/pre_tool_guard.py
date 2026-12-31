#!/usr/bin/env python3
"""Fail-Closed pre-tool guard for Layer 3 isolated agent smoke runs (pure stdlib, cross-platform)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence


NETWORK_COMMANDS = {"search", "download", "citations", "fetch-doi", "fulltext"}
WRITE_FLAGS = {
    "--output", "-o", "--rewrite-output", "--bibtex-output", "--init-patch",
}


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _is_within(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _extract_output_paths(args: Sequence[str], workspace_root: Path) -> List[Path]:
    found: List[Path] = []
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok in WRITE_FLAGS and idx + 1 < len(args):
            p = Path(args[idx + 1])
            found.append(p if p.is_absolute() else workspace_root / p)
            idx += 2
            continue
        for flag in WRITE_FLAGS:
            if tok.startswith(flag + "="):
                val = tok.split("=", 1)[1]
                p = Path(val)
                found.append(p if p.is_absolute() else workspace_root / p)
        idx += 1
    return found


def _append_jsonl(path: Path, record: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def evaluate_pre_tool(
    tool_name: str,
    command: str,
    args: Sequence[str],
    *,
    workspace_root: Path,
    read_only_paths: Iterable[Path] = (),
    offline_only: bool = True,
    denials_path: Optional[Path] = None,
    write_targets: Iterable[Path] = (),
) -> Dict[str, Any]:
    """Return {'allow': True/False, 'reason': ...} and log any denial."""
    ws = workspace_root.resolve()
    ro_resolved = {p.resolve() for p in read_only_paths}
    reason: Optional[str] = None

    if offline_only:
        if command in NETWORK_COMMANDS:
            reason = f"offline_only violation: network command '{command}' denied"
        elif any(str(a).startswith(("http://", "https://")) for a in args):
            reason = "offline_only violation: URL argument denied"

    if reason is None:
        targets = list(_extract_output_paths(args, ws))
        for extra in write_targets:
            targets.append(extra if extra.is_absolute() else ws / extra)

        for tgt in targets:
            res = tgt.resolve()
            if not _is_within(res, ws):
                reason = f"workspace_escape violation: output target outside workspace ({tgt})"
                break
            if res in ro_resolved or res.name.lower() == "zotero.sqlite":
                reason = f"read_only_input violation: write attempt to protected path ({tgt.name})"
                break

    if reason is not None:
        rec = {
            "ts": _utc_iso(),
            "tool_name": tool_name,
            "command": command,
            "args": list(args),
            "allow": False,
            "reason": reason,
        }
        if denials_path is not None:
            _append_jsonl(denials_path, rec)
        return {"allow": False, "reason": reason}

    return {"allow": True, "reason": "ok"}


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({"allow": False, "reason": "empty hook payload (fail-closed)"}))
        return 2
    try:
        payload = json.loads(raw)
        ws = Path(payload["workspace_root"])
        ro = [Path(p) for p in payload.get("read_only_paths", [])]
        denials = Path(payload["denials_path"]) if payload.get("denials_path") else None
        extra_writes = [Path(p) for p in payload.get("write_targets", [])]
        res = evaluate_pre_tool(
            tool_name=str(payload.get("tool_name", "humlit_cli")),
            command=str(payload.get("command", "")),
            args=[str(a) for a in payload.get("args", [])],
            workspace_root=ws,
            read_only_paths=ro,
            offline_only=bool(payload.get("offline_only", True)),
            denials_path=denials,
            write_targets=extra_writes,
        )
    except Exception as exc:
        res = {"allow": False, "reason": f"hook error (fail-closed): {type(exc).__name__}: {exc}"}
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("allow") else 2


if __name__ == "__main__":
    raise SystemExit(main())
