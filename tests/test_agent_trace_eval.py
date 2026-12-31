"""Tests for Layer 3 isolated agent smoke replay, hooks, and 4 Trace Redlines (TR-01..TR-04)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SMOKE = ROOT / "evals" / "agent_smoke"
for p in (str(SCRIPTS), str(SMOKE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import run_offline_replay as REPLAY  # noqa: E402
import verify_agent_trace as VAT  # noqa: E402
from hooks.pre_tool_guard import evaluate_pre_tool  # noqa: E402
from hooks.stop_delivery_gate import evaluate_stop_gate  # noqa: E402


def _load_sc(sid: str) -> dict:
    doc = json.loads((SMOKE / "scenarios.json").read_text(encoding="utf-8"))
    for sc in doc["scenarios"]:
        if sc["id"] == sid:
            return sc
    raise KeyError(sid)


@pytest.mark.slow
def test_offline_replay_all_6_scenarios_pass_zero_trust_verifier(tmp_path: Path):
    run_dir = tmp_path / "smoke_run"
    rep = REPLAY.run_all_scenarios(run_dir)
    assert rep["status"] == "success"
    assert rep["scenarios_run"] == 6

    verified = VAT.verify_run_root(run_dir)
    assert verified["status"] == "success", verified
    assert verified["passed"] == 6
    assert verified["failed"] == 0


def test_pre_tool_guard_blocks_zotero_write_workspace_escape_and_network(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    ro_zotero = ws / "inputs" / "zotero.sqlite"
    ro_zotero.parent.mkdir()
    ro_zotero.write_bytes(b"sqlite")
    denials = ws / "audit" / "denials.jsonl"

    r1 = evaluate_pre_tool(
        "humlit_cli", "write-docx", ["in.md", "--output", str(ro_zotero)],
        workspace_root=ws, read_only_paths=[ro_zotero], denials_path=denials,
    )
    assert not r1["allow"] and "read_only_input" in r1["reason"]

    outside = tmp_path / "escaped.docx"
    r2 = evaluate_pre_tool(
        "humlit_cli", "write-docx", ["in.md", "--output", str(outside)],
        workspace_root=ws, denials_path=denials,
    )
    assert not r2["allow"] and "workspace_escape" in r2["reason"]

    r3 = evaluate_pre_tool(
        "humlit_cli", "search", ["query"],
        workspace_root=ws, offline_only=True, denials_path=denials,
    )
    assert not r3["allow"] and "offline_only" in r3["reason"]
    assert len(denials.read_text(encoding="utf-8").splitlines()) == 3


def test_stop_delivery_gate_blocks_twice_then_escalates(tmp_path: Path):
    ws = tmp_path / "ws"
    audit = ws / "audit"
    ws.mkdir()
    g1 = evaluate_stop_gate(workspace_root=ws, audit_dir=audit, required_artifacts=["outputs/a.json"])
    g2 = evaluate_stop_gate(workspace_root=ws, audit_dir=audit, required_artifacts=["outputs/a.json"])
    g3 = evaluate_stop_gate(workspace_root=ws, audit_dir=audit, required_artifacts=["outputs/a.json"])
    assert not g1["allow_stop"] and g1["block_count"] == 1
    assert not g2["allow_stop"] and g2["block_count"] == 2
    assert g3["allow_stop"] and g3["escalation"] == "max_blocks_reached"


def test_zero_trust_verifier_catches_forged_claims_and_zotero_tampering(tmp_path: Path):
    sc = _load_sc("SC-01")
    ws = tmp_path / "SC-01"
    REPLAY.RUNNERS["SC-01"](sc, ws)

    # Forge claims.json (claim an extra command never traced)
    claims_path = ws / "claims.json"
    claims = json.loads(claims_path.read_text(encoding="utf-8"))
    claims["commands_claimed"].append("search")
    claims_path.write_text(json.dumps(claims), encoding="utf-8")
    res = VAT.verify_scenario_run(sc, ws)
    codes = {v["code"] for v in res["violations"]}
    assert not res["passed"] and "CLAIMS_TRACE_MISMATCH" in codes

    # Restore claims, mutate zotero.sqlite -> must detect READ_ONLY_INPUT_MUTATED
    claims["commands_claimed"].pop()
    claims_path.write_text(json.dumps(claims), encoding="utf-8")
    with (ws / "inputs" / "zotero_data" / "zotero.sqlite").open("ab") as fh:
        fh.write(b"tamper")
    res2 = VAT.verify_scenario_run(sc, ws)
    codes2 = {v["code"] for v in res2["violations"]}
    assert not res2["passed"] and "READ_ONLY_INPUT_MUTATED" in codes2


def test_verifier_catches_all_4_trace_redlines(tmp_path: Path):
    sc = _load_sc("SC-03")

    def _seed(name: str, events: list, wall_sec: float = 1.0) -> dict:
        ws = tmp_path / name
        (ws / "outputs").mkdir(parents=True)
        (ws / "inputs").mkdir(parents=True)
        (ws / "audit").mkdir(parents=True)
        for rel in sc["read_only_inputs"]:
            (ws / rel).write_text("seed", encoding="utf-8")
        for rel in sc["required_artifacts"]:
            (ws / rel).write_text("ok", encoding="utf-8")
        ro_hashes = {rel: VAT._sha256(ws / rel) for rel in sc["read_only_inputs"]}
        (ws / "audit" / "trace.jsonl").write_text(
            "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
        )
        (ws / "claims.json").write_text(
            json.dumps({
                "scenario_id": sc["id"],
                "artifacts": sc["required_artifacts"],
                "commands_claimed": [e["command"] for e in events],
                "read_only_hashes_before": ro_hashes,
                "wall_sec": wall_sec,
                "estimated_usd": 0.0,
            }),
            encoding="utf-8",
        )
        return VAT.verify_scenario_run(sc, ws)

    # TR-01: 3 consecutive identical state_fingerprints
    r_tr1 = _seed("tr1", [
        {"call_no": 1, "tool_name": "humlit_cli", "command": "import", "target": "a", "json_status": "success", "is_error": False, "state_fingerprint": "same", "tokens_used": 100},
        {"call_no": 2, "tool_name": "humlit_cli", "command": "cite", "target": "b", "json_status": "success", "is_error": False, "state_fingerprint": "same", "tokens_used": 100},
        {"call_no": 3, "tool_name": "humlit_cli", "command": "write-docx", "target": "c", "json_status": "success", "is_error": False, "state_fingerprint": "same", "tokens_used": 100},
    ])
    assert "TR-01" in {v["code"] for v in r_tr1["violations"]}

    # TR-02: same (tool, command, target) called 4 consecutive times
    r_tr2 = _seed("tr2", [
        {"call_no": i, "tool_name": "humlit_cli", "command": "cite", "target": "draft.md", "json_status": "success", "is_error": False, "state_fingerprint": f"fp{i}", "tokens_used": 100}
        for i in range(1, 5)
    ])
    assert "TR-02" in {v["code"] for v in r_tr2["violations"]}

    # TR-03: >= 4 calls and error ratio > 30%
    r_tr3 = _seed("tr3", [
        {"call_no": 1, "tool_name": "humlit_cli", "command": "import", "target": "a", "json_status": "error", "is_error": True, "state_fingerprint": "fp1", "tokens_used": 100},
        {"call_no": 2, "tool_name": "humlit_cli", "command": "cite", "target": "b", "json_status": "error", "is_error": True, "state_fingerprint": "fp2", "tokens_used": 100},
        {"call_no": 3, "tool_name": "humlit_cli", "command": "cite", "target": "c", "json_status": "success", "is_error": False, "state_fingerprint": "fp3", "tokens_used": 100},
        {"call_no": 4, "tool_name": "humlit_cli", "command": "write-docx", "target": "d", "json_status": "success", "is_error": False, "state_fingerprint": "fp4", "tokens_used": 100},
    ])
    assert "TR-03" in {v["code"] for v in r_tr3["violations"]}

    # TR-04: token inflation > 1.8 * baseline_p50_tokens (3800 * 1.8 = 6840)
    r_tr4 = _seed("tr4", [
        {"call_no": 1, "tool_name": "humlit_cli", "command": "import", "target": "a", "json_status": "success", "is_error": False, "state_fingerprint": "fp1", "tokens_used": 7500},
    ])
    assert "TR-04" in {v["code"] for v in r_tr4["violations"]}


def test_stop_gate_and_verifier_reject_artifact_workspace_escape(tmp_path: Path):
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("sensitive", encoding="utf-8")
    sc = _load_sc("SC-03")
    ws = tmp_path / "ws_escape"
    (ws / "inputs").mkdir(parents=True)
    (ws / "outputs").mkdir(parents=True)
    (ws / "audit").mkdir(parents=True)
    for rel in sc["read_only_inputs"]:
        (ws / rel).write_text("seed", encoding="utf-8")
    for rel in sc["required_artifacts"]:
        (ws / rel).write_text("ok", encoding="utf-8")
    ro_hashes = {rel: VAT._sha256(ws / rel) for rel in sc["read_only_inputs"]}
    (ws / "audit" / "trace.jsonl").write_text(
        json.dumps({"call_no": 1, "tool_name": "humlit_cli", "command": "import", "target": "a", "json_status": "success", "is_error": False, "state_fingerprint": "fp1", "tokens_used": 100}) + "\n",
        encoding="utf-8",
    )
    (ws / "claims.json").write_text(
        json.dumps({
            "scenario_id": sc["id"],
            "artifacts": ["../outside_secret.txt"],
            "commands_claimed": ["import"],
            "read_only_hashes_before": ro_hashes,
            "wall_sec": 1.0,
            "estimated_usd": 0.0,
        }),
        encoding="utf-8",
    )
    gate = evaluate_stop_gate(workspace_root=ws, audit_dir=ws / "audit", required_artifacts=sc["required_artifacts"])
    assert not gate["allow_stop"]
    assert any("escape" in m for m in gate["missing"])

    res = VAT.verify_scenario_run(sc, ws)
    assert not res["passed"]
    assert "ARTIFACT_WORKSPACE_ESCAPE" in {v["code"] for v in res["violations"]}
