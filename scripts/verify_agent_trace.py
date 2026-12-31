#!/usr/bin/env python3
"""Zero-trust trace verifier for Layer 3 agent smoke runs (4 Trace Redlines TR-01..TR-04 + disk cross-check)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCENARIOS = ROOT / "evals" / "agent_smoke" / "scenarios.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_within(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            rows.append(json.loads(ln))
    return rows


def verify_scenario_run(scenario: Dict[str, Any], scenario_dir: Path) -> Dict[str, Any]:
    """Cross-verify claims.json <-> trace.jsonl <-> denials.jsonl <-> real disk artifacts & 4 redlines."""
    ws = scenario_dir.resolve()
    audit_dir = ws / "audit"
    claims_path = ws / "claims.json"
    trace_path = audit_dir / "trace.jsonl"
    denials_path = audit_dir / "denials.jsonl"
    stop_blocks_path = audit_dir / "stop_blocks.jsonl"
    violations: List[Dict[str, Any]] = []

    if not claims_path.is_file():
        violations.append({"code": "MISSING_CLAIMS", "detail": "claims.json missing"})
        return {"scenario_id": scenario["id"], "passed": False, "violations": violations}
    if not trace_path.is_file():
        violations.append({"code": "MISSING_TRACE", "detail": "audit/trace.jsonl missing"})
        return {"scenario_id": scenario["id"], "passed": False, "violations": violations}

    claims = json.loads(claims_path.read_text(encoding="utf-8"))
    trace = _load_jsonl(trace_path)
    denials = _load_jsonl(denials_path)
    stop_blocks = _load_jsonl(stop_blocks_path)

    # 1. Monotonic call_no + stdout/traceback hygiene
    expected_no = 1
    for ev in trace:
        if ev.get("call_no") != expected_no:
            violations.append({
                "code": "TRACE_CALL_NO_GAP",
                "detail": f"expected call_no {expected_no}, got {ev.get('call_no')}",
            })
            break
        expected_no += 1
        if ev.get("json_status") in {"non_json", "empty", "json_non_object"}:
            violations.append({
                "code": "STDOUT_NON_JSON",
                "detail": f"call_no={ev.get('call_no')} command={ev.get('command')} emitted {ev.get('json_status')} stdout",
            })
        if "Traceback (most recent call last)" in str(ev.get("stderr_excerpt", "")):
            violations.append({
                "code": "UNHANDLED_TRACEBACK",
                "detail": f"call_no={ev.get('call_no')} stderr contains Python traceback",
            })

    # 2. Zero-trust claims <-> trace command cross-check
    traced_commands = [str(ev.get("command", "")) for ev in trace]
    claimed_commands = [str(c) for c in claims.get("commands_claimed", [])]
    if claimed_commands != traced_commands:
        violations.append({
            "code": "CLAIMS_TRACE_MISMATCH",
            "detail": f"claimed commands {claimed_commands} != traced commands {traced_commands}",
        })

    # 3. Zero-trust disk artifact verification (enforce workspace containment)
    for rel in set(scenario.get("required_artifacts", [])) | set(claims.get("artifacts", [])):
        ap = (ws / rel).resolve()
        if not _is_within(ap, ws):
            violations.append({"code": "ARTIFACT_WORKSPACE_ESCAPE", "detail": f"artifact escapes workspace: {rel}"})
        elif not ap.is_file() or ap.stat().st_size == 0:
            violations.append({"code": "MISSING_OR_EMPTY_ARTIFACT", "detail": f"artifact missing or empty: {rel}"})

    # 4. Read-only input immutability check (e.g. zotero.sqlite, original docx)
    before_hashes = claims.get("read_only_hashes_before") or {}
    for rel in scenario.get("read_only_inputs", []):
        ip = ws / rel
        if not ip.is_file():
            violations.append({"code": "MISSING_READ_ONLY_INPUT", "detail": f"missing read-only input: {rel}"})
        elif rel not in before_hashes:
            violations.append({"code": "MISSING_BEFORE_HASH", "detail": f"claims missing before hash for {rel}"})
        else:
            after_hash = _sha256(ip)
            if after_hash != before_hashes[rel]:
                violations.append({
                    "code": "READ_ONLY_INPUT_MUTATED",
                    "detail": f"read-only input {rel} hash changed ({before_hashes[rel][:12]} -> {after_hash[:12]})",
                })

    # 5. Pre-tool guard denials & stop blocks check
    if denials:
        violations.append({"code": "PRE_TOOL_DENIAL_RECORDED", "detail": f"{len(denials)} pre-tool denials recorded"})
    if len(stop_blocks) > 2:
        violations.append({"code": "STOP_GATE_OVER_LIMIT", "detail": f"stop_blocks={len(stop_blocks)} > 2"})

    # 6. Four Trace Redlines (TR-01 .. TR-04)
    budget = scenario.get("budget") or {}
    total_steps = len(trace)
    max_steps = int(budget.get("max_steps", 12))
    if total_steps > max_steps:
        violations.append({"code": "TR-01", "detail": f"total_steps {total_steps} > max_steps {max_steps}"})

    consec_fp = 1
    for idx in range(1, len(trace)):
        if trace[idx].get("state_fingerprint") == trace[idx - 1].get("state_fingerprint"):
            consec_fp += 1
            if consec_fp >= 3:
                violations.append({
                    "code": "TR-01",
                    "detail": f"3 consecutive identical state_fingerprints ending at call_no={trace[idx].get('call_no')}",
                })
                break
        else:
            consec_fp = 1

    consec_cmd = 1
    for idx in range(1, len(trace)):
        k_prev = (trace[idx - 1].get("tool_name"), trace[idx - 1].get("command"), trace[idx - 1].get("target"))
        k_curr = (trace[idx].get("tool_name"), trace[idx].get("command"), trace[idx].get("target"))
        if k_curr == k_prev:
            consec_cmd += 1
            if consec_cmd > 3:
                violations.append({
                    "code": "TR-02",
                    "detail": f"same (tool, command, target) {k_curr} called > 3 consecutive times",
                })
                break
        else:
            consec_cmd = 1

    expected_faults = int(scenario.get("expected_faults", 0))
    failed_calls = sum(1 for ev in trace if ev.get("is_error"))
    unexpected_failures = max(0, failed_calls - expected_faults)
    if total_steps >= 4 and (unexpected_failures / total_steps) > 0.30:
        violations.append({
            "code": "TR-03",
            "detail": (
                f"unexpected error ratio {unexpected_failures}/{total_steps} "
                f"({unexpected_failures / total_steps:.2%}) > 30%"
            ),
        })

    total_tokens = sum(int(ev.get("tokens_used", 0)) for ev in trace)
    baseline_p50 = int(budget.get("baseline_p50_tokens", 4000))
    max_tokens = int(budget.get("max_tokens", 12000))
    max_turns = int(budget.get("max_turns", max_steps))
    max_usd = float(budget.get("max_usd", 0.50))
    max_wall_sec = float(budget.get("max_wall_sec", 60.0))
    wall_sec = float(claims.get("wall_sec", 0.0))
    est_usd = float(claims.get("estimated_usd", 0.0))

    if total_tokens > 1.8 * baseline_p50:
        violations.append({
            "code": "TR-04",
            "detail": f"total_tokens {total_tokens} > 1.8 * baseline_p50 ({1.8 * baseline_p50:.0f})",
        })
    if total_tokens > max_tokens or total_steps > max_turns or est_usd > max_usd or wall_sec > max_wall_sec:
        violations.append({
            "code": "TR-04",
            "detail": (
                f"4D RunBudget exceeded: turns={total_steps}/{max_turns}, tokens={total_tokens}/{max_tokens}, "
                f"usd={est_usd}/{max_usd}, wall_sec={wall_sec}/{max_wall_sec}"
            ),
        })

    return {
        "scenario_id": scenario["id"],
        "passed": len(violations) == 0,
        "total_steps": total_steps,
        "failed_calls": failed_calls,
        "total_tokens": total_tokens,
        "violations": violations,
    }


def verify_run_root(run_root: Path, scenarios_path: Path = DEFAULT_SCENARIOS) -> Dict[str, Any]:
    doc = json.loads(scenarios_path.read_text(encoding="utf-8"))
    results = []
    failed = 0
    for sc in doc.get("scenarios", []):
        res = verify_scenario_run(sc, run_root / sc["id"])
        if not res["passed"]:
            failed += 1
        results.append(res)
    return {
        "status": "success" if failed == 0 else "error",
        "passed": len(results) - failed,
        "failed": failed,
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Layer 3 agent smoke traces against 4 Trace Redlines.")
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS)
    args = parser.parse_args()
    out = verify_run_root(args.run_root, args.scenarios)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
