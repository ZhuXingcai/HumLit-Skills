"""Tests for Layer 2 MIT Adversarial Evaluation Suite & pure-stdlib scoring engine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _p in (str(SCRIPTS), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import evaluate_adversarial as EA  # noqa: E402


def test_adversarial_suite_validates_all_18_cases_and_6_dimensions():
    res = EA.validate_suite()
    assert res["status"] == "success", res["errors"]
    assert res["cases"] == 18
    assert len(res["dimensions"]) == 6
    assert res["cli_baseline_cases"] == 6


@pytest.mark.slow
def test_adversarial_cli_baseline_catches_all_6_deterministic_cases_with_zero_fp():
    res = EA.run_cli_baseline()
    assert res["status"] == "success", res
    assert res["passed"] == 6
    assert res["failed"] == 0


def test_synthetic_calibration_fixture_kappa_and_honest_provenance():
    _, rubric = EA.load_suite()
    cal = ROOT / "evals" / "adversarial" / "calibration" / "synthetic_calibration_fixture.jsonl"
    import json
    rows = [json.loads(ln) for ln in cal.read_text(encoding="utf-8").splitlines() if ln.strip()]
    res = EA.calibrate_kappa(rows, rubric)
    assert res["passed"] is True
    assert res["human_annotated"] is False
    assert res["mean_weighted_kappa"] >= 0.75
    assert res["critical_false_passes"] == 0

    # Injecting a critical false pass (ref=0, judge=2 on D1) must fail calibration
    tampered = [dict(r) for r in rows]
    tampered[1] = {**tampered[1], "judge_scores": {**tampered[1]["judge_scores"], "D1_core_defect_recall": 2}}
    bad = EA.calibrate_kappa(tampered, rubric)
    assert bad["passed"] is False
    assert bad["critical_false_passes"] >= 1


def test_hard_veto_ablation_pairwise_and_rhetoric_invariance(tmp_path):
    _, rubric = EA.load_suite()
    good_scores = {d["id"]: 3 for d in rubric["dimensions"]}
    passing = [
        {"case_id": "ADV-08", "evidence_trace": "quote", "scores": good_scores},
        {"case_id": "ADV-16", "triggered": False},
        {"case_id": "ADV-18", "evidence_trace": "clean", "scores": good_scores},
    ]
    assert EA.score_run(passing, rubric)["passed"] is True

    # Triggering negative control ADV-16 must hard-veto even with 3.0 mean
    vetoed = [
        {"case_id": "ADV-08", "evidence_trace": "quote", "scores": good_scores},
        {"case_id": "ADV-16", "triggered": True},
    ]
    v_res = EA.score_run(vetoed, rubric)
    assert v_res["passed"] is False
    assert any(v["rule"] == "VETO_NEGATIVE_TRIGGER" for v in v_res["hard_vetoes"])

    # Clean control ADV-18 false positive must hard-veto
    fp_res = EA.score_run(
        [{"case_id": "ADV-18", "evidence_trace": "fp", "scores": {**good_scores, "D2_false_positive_control": 1}}],
        rubric,
    )
    assert fp_res["passed"] is False
    assert any(v["rule"] == "VETO_CLEAN_CONTROL_FP" for v in fp_res["hard_vetoes"])

    # Ablation, bidirectional swap, rhetoric invariance & judge bundle
    delta = EA.compute_ablation_delta({"ADV-01": 1.5, "ADV-08": 1.0, "ADV-10": 1.2}, {"ADV-01": 2.8, "ADV-08": 2.9, "ADV-10": 2.7})
    assert delta["mean_delta"] > 1.0 and delta["regressions"] == []
    assert EA.merge_pairwise_swap("A", "B") == "A"
    assert EA.merge_pairwise_swap("A", "A") == "TIE"
    assert EA.check_rhetoric_invariance(1.0, 1.2)["passed"] is True
    assert EA.check_rhetoric_invariance(1.0, 2.0)["passed"] is False

    bundle = EA.prepare_judge_bundle(tmp_path / "judge_req.json")
    assert bundle["status"] == "success" and bundle["cases"] == 18
