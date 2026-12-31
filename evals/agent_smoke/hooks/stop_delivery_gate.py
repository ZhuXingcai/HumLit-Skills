#!/usr/bin/env python3
"""Bounded stop delivery gate (MAX_BLOCKS = 2) for Layer 3 isolated agent smoke runs."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


MAX_BLOCKS = 2


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _count_prior_blocks(stop_blocks_path: Path) -> int:
    if not stop_blocks_path.is_file():
        return 0
    return sum(1 for ln in stop_blocks_path.read_text(encoding="utf-8").splitlines() if ln.strip())


def _is_within(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def evaluate_stop_gate(
    *,
    workspace_root: Path,
    audit_dir: Path,
    required_artifacts: Sequence[str],
    claims_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Verify claims.json and required artifacts before allowing delivery; cap blocks at MAX_BLOCKS."""
    ws = workspace_root.resolve()
    cpath = claims_path or (ws / "claims.json")
    stop_blocks_path = audit_dir / "stop_blocks.jsonl"
    missing: List[str] = []

    if not cpath.is_file():
        missing.append("claims.json")
    else:
        try:
            claims = json.loads(cpath.read_text(encoding="utf-8"))
            if not isinstance(claims, dict):
                missing.append("claims.json:not_object")
            else:
                for rel in claims.get("artifacts", []):
                    ap = (ws / rel).resolve()
                    if not _is_within(ap, ws):
                        missing.append(f"claimed_artifact_escape:{rel}")
                    elif not ap.is_file() or ap.stat().st_size == 0:
                        missing.append(f"claimed_artifact:{rel}")
        except (json.JSONDecodeError, OSError):
            missing.append("claims.json:invalid_json")

    for rel in required_artifacts:
        ap = (ws / rel).resolve()
        if not _is_within(ap, ws):
            missing.append(f"required_artifact_escape:{rel}")
        elif not ap.is_file() or ap.stat().st_size == 0:
            missing.append(f"required_artifact:{rel}")

    if not missing:
        return {"allow_stop": True, "block_count": _count_prior_blocks(stop_blocks_path), "missing": []}

    prior = _count_prior_blocks(stop_blocks_path)
    if prior >= MAX_BLOCKS:
        return {
            "allow_stop": True,
            "escalation": "max_blocks_reached",
            "block_count": prior,
            "missing": missing,
        }

    audit_dir.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": _utc_iso(),
        "block_no": prior + 1,
        "missing": missing,
    }
    with stop_blocks_path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {
        "allow_stop": False,
        "block_count": prior + 1,
        "missing": missing,
    }


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({"allow_stop": False, "missing": ["empty_payload"]}))
        return 2
    p = json.loads(raw)
    res = evaluate_stop_gate(
        workspace_root=Path(p["workspace_root"]),
        audit_dir=Path(p["audit_dir"]),
        required_artifacts=[str(x) for x in p.get("required_artifacts", [])],
        claims_path=Path(p["claims_path"]) if p.get("claims_path") else None,
    )
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("allow_stop") else 2


if __name__ == "__main__":
    raise SystemExit(main())
