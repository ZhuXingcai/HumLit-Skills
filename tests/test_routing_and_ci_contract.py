import hashlib
import importlib
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import verify_release  # noqa: E402
from humlit.cli._common import __version__  # noqa: E402
from humlit.core._integrity import normalized_text_sha256  # noqa: E402


def test_release_identity_contract_is_humlit():
    assert verify_release.verify_identity() == "humlit-skills"


def test_independent_routing_gate_accepts_verified_summary():
    assert (
        verify_release.verify_routing_evaluation(
            __version__,
            require_independent=True,
        )
        == "independent_verified"
    )


def test_routing_evaluator_bundle_has_traceable_input_hashes(tmp_path):
    evaluator = importlib.import_module("evaluate_routing")
    bundle_path = tmp_path / "routing-evaluation-request.json"

    result = evaluator.build_evaluation_request(
        skill_path=ROOT / "SKILL.md",
        cases_path=ROOT / "evals" / "skill-routing-cases.json",
        rubric_path=ROOT / "evals" / "README.md",
        output_path=bundle_path,
    )

    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert result["status"] == "success"
    assert bundle["schema_version"] == 1
    assert bundle["evaluation_type"] == "independent_semantic_routing"
    assert bundle["inputs"]["skill_sha256"] == normalized_text_sha256(ROOT / "SKILL.md")
    assert bundle["inputs"]["cases_sha256"] == normalized_text_sha256(
        ROOT / "evals" / "skill-routing-cases.json"
    )
    assert bundle["inputs"]["rubric_sha256"] == normalized_text_sha256(
        ROOT / "evals" / "README.md"
    )
    assert bundle["payload"]["skill_markdown"].startswith("---")
    assert json.loads(bundle["payload"]["cases_json"])["cases"]
    assert "Independent LLM Semantic Review" in bundle["payload"]["rubric_markdown"]
    assert bundle["instructions"]["independent_evaluator_required"] is True
    assert "results" not in bundle


def test_routing_evaluator_handles_crlf_roundtrip(tmp_path):
    evaluator = importlib.import_module("evaluate_routing")
    skill_crlf = tmp_path / "SKILL.md"
    cases_crlf = tmp_path / "cases.json"
    rubric_crlf = tmp_path / "README.md"
    skill_crlf.write_bytes(b"---\r\nname: test\r\n---\r\n# Demo\r\n")
    cases_crlf.write_bytes(
        b'{\r\n  "cases": [{"id": "c1", "should_trigger": true, "fragment": "f.md", "command": "search"}]\r\n}\r\n'
    )
    rubric_crlf.write_bytes(b"# Rubric\r\nline 2\r\n")
    req_path = tmp_path / "request.json"
    res_path = tmp_path / "results.jsonl"
    out_path = tmp_path / "summary.json"
    evaluator.build_evaluation_request(
        skill_path=skill_crlf,
        cases_path=cases_crlf,
        rubric_path=rubric_crlf,
        output_path=req_path,
    )
    res_path.write_text(
        json.dumps({"id": "c1", "trigger": True, "fragment": "f.md", "command": "search", "clarify": False, "reason": "ok"}) + "\n",
        encoding="utf-8",
    )
    summary = evaluator.validate_external_results(
        request_path=req_path,
        results_path=res_path,
        evaluator_provider="test",
        evaluator_model="test-model",
        evaluator_run_id="crlf-roundtrip",
        output_path=out_path,
    )
    assert summary["trigger_accuracy"] == 1.0
    assert "\\" not in summary["artifact"]


def test_ci_matrix_covers_supported_operating_systems_and_core_checks():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )

    for runner in ("ubuntu-latest", "macos-latest", "windows-latest"):
        assert runner in workflow
    assert "runs-on: ${{ matrix.os }}" in workflow
    assert "python -m pip install --no-deps ." in workflow
    assert "run: humlit --version" in workflow
    assert "python -m pytest -q" in workflow
    assert "python scripts/verify_skill_architecture.py" in workflow
    assert "python scripts/verify_release.py --version" in workflow
    assert "--require-independent-routing-eval" in workflow
    assert "python scripts/smoke_test.py --mode offline" in workflow
