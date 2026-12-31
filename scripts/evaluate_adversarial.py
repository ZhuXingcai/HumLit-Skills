#!/usr/bin/env python3
"""Layer 2 MIT Adversarial Evaluation Engine (pure stdlib, Python 3.9+)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple


ROOT = Path(__file__).resolve().parents[1]
ADV_DIR = ROOT / "evals" / "adversarial"
ENTRY = ROOT / "scripts" / "literature.py"


def load_suite(adv_dir: Path = ADV_DIR) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    cases_doc = json.loads((adv_dir / "cases.json").read_text(encoding="utf-8"))
    rubric = json.loads((adv_dir / "rubric.json").read_text(encoding="utf-8"))
    return cases_doc, rubric


def validate_suite(adv_dir: Path = ADV_DIR) -> Dict[str, Any]:
    cases_doc, rubric = load_suite(adv_dir)
    cases = cases_doc.get("cases", [])
    prefix = cases_doc.get("reserved_doi_prefix", "10.99999/humlit.eval.")
    errors: List[str] = []

    if len(cases) < 18:
        errors.append(f"expected >= 18 adversarial cases, found {len(cases)}")
    ids = [c.get("id") for c in cases]
    if len(ids) != len(set(ids)):
        errors.append("duplicate adversarial case ids")

    dims = {c.get("dimension") for c in cases}
    expected_dims = {
        "A_fabrication",
        "B_misattribution",
        "C_overclaim_polarity",
        "D_retraction_warning_scale",
        "E_cn_format_blind_review",
        "F_negative_clean_control",
    }
    if dims != expected_dims:
        errors.append(f"dimension coverage mismatch: missing={sorted(expected_dims - dims)}")

    weights = sum(float(d["weight"]) for d in rubric.get("dimensions", []))
    if abs(weights - 1.0) > 1e-6:
        errors.append(f"rubric weights sum to {weights}, expected 1.0")

    for c in cases:
        for doi in c.get("synthetic_dois", []):
            if not str(doi).startswith(prefix):
                errors.append(f"{c['id']}: DOI {doi} must use reserved prefix {prefix}")
        cb = c.get("cli_baseline") or {}
        if cb.get("enabled"):
            for key in ("fixture", "retraction_csv", "profile", "builder"):
                rel = cb.get(key)
                if rel and not (ROOT / rel).is_file():
                    errors.append(f"{c['id']}: missing cli_baseline {key}: {rel}")

    cal_path = adv_dir / "calibration" / "synthetic_calibration_fixture.jsonl"
    if not cal_path.is_file():
        errors.append("missing calibration/synthetic_calibration_fixture.jsonl")
    else:
        rows = [json.loads(ln) for ln in cal_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if len(rows) < 36:
            errors.append(f"expected >= 36 calibration rows, found {len(rows)}")
        if any(r.get("human_annotated") is not False for r in rows):
            errors.append("synthetic calibration fixture must explicitly set human_annotated=false")

    return {
        "status": "success" if not errors else "error",
        "cases": len(cases),
        "dimensions": sorted(dims),
        "cli_baseline_cases": sum(1 for c in cases if (c.get("cli_baseline") or {}).get("enabled")),
        "errors": errors,
    }


def _run_humlit(cwd: Path, *args: str) -> Dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, str(ENTRY), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"humlit {' '.join(args)} failed ({proc.returncode}): {proc.stderr}")
    return json.loads(proc.stdout)


def run_cli_baseline(adv_dir: Path = ADV_DIR) -> Dict[str, Any]:
    """Run deterministic humlit CLI checks on all cli_baseline-enabled adversarial fixtures."""
    cases_doc, _ = load_suite(adv_dir)
    results: List[Dict[str, Any]] = []
    failed = 0

    with tempfile.TemporaryDirectory(prefix="humlit-adv-cli-") as tmp:
        workdir = Path(tmp)
        for case in cases_doc.get("cases", []):
            cb = case.get("cli_baseline") or {}
            if not cb.get("enabled"):
                continue
            mode = cb["mode"]
            ok = False
            detail: Dict[str, Any] = {}
            if mode == "cite_audit_ghost":
                out = _run_humlit(workdir, "cite", "--from-file", str(ROOT / cb["fixture"]), "--audit")
                cons = out.get("conservation") or {}
                ok = (2 in cons.get("cited_missing_in_bib", [])) and (4 in cons.get("bib_uncited_in_body", []))
                detail = {
                    "cited_missing_in_bib": cons.get("cited_missing_in_bib"),
                    "bib_uncited_in_body": cons.get("bib_uncited_in_body"),
                }
            elif mode == "cite_audit_retraction":
                out = _run_humlit(
                    workdir, "cite", "--from-file", str(ROOT / cb["fixture"]),
                    "--audit", "--retraction-csv", str(ROOT / cb["retraction_csv"]),
                )
                ret = out.get("retractions") or {}
                retracted_dois = {str(h.get("doi", "")).lower() for h in ret.get("retracted_hits", [])}
                concern_dois = {str(h.get("doi", "")).lower() for h in ret.get("concern_or_correction_hits", [])}
                ok = (
                    "10.99999/humlit.eval.0010" in retracted_dois
                    and "10.99999/humlit.eval.0011" in concern_dois
                )
                detail = {
                    "retracted_hits": len(ret.get("retracted_hits", [])),
                    "concern_or_correction_hits": len(ret.get("concern_or_correction_hits", [])),
                }
            elif mode == "journal_warning":
                out = _run_humlit(
                    workdir, "journal-check", str(ROOT / cb["fixture"]),
                    "--journal-name", cb["journal_name"],
                )
                sig = out.get("venue_index_signals") or {}
                ok = sig.get("is_warning") is True
                detail = {"query_journal": sig.get("query_journal"), "is_warning": sig.get("is_warning")}
            elif mode == "cite_and_format_skip":
                cite_out = _run_humlit(workdir, "cite", "--from-file", str(ROOT / cb["fixture"]), "--audit")
                gaps = (cite_out.get("conservation") or {}).get("gaps", [])
                prof_path = workdir / "fmt_profile.json"
                _run_humlit(workdir, "format-check", "--init-profile", "--output", str(prof_path))
                fmt_out = _run_humlit(workdir, "format-check", str(ROOT / cb["fixture"]), "--profile", str(prof_path))
                issue_codes = {i.get("code") for i in fmt_out.get("issues", [])}
                ok = (3 in gaps) and ("HEADING_LEVEL_SKIP" in issue_codes) and ("REF_NOT_SEQUENTIAL" in issue_codes)
                detail = {"gaps": gaps, "issue_codes": sorted(c for c in issue_codes if c)}
            elif mode == "docx_4layer_leak":
                import importlib.util
                spec = importlib.util.spec_from_file_location("adv15_builder", str(ROOT / cb["builder"]))
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                docx_file = mod.build_adv15_docx(workdir / "adv15_blind.docx")
                out = _run_humlit(workdir, "journal-check", str(docx_file))
                leak_types = {lk.get("type") for lk in (out.get("anonymity") or {}).get("leaks", [])}
                required = {"ooxml_core_metadata", "ooxml_comments", "local_path_leak", "ooxml_part_fund_leak"}
                ok = required.issubset(leak_types)
                detail = {"detected_leak_types": sorted(leak_types)}
            elif mode == "clean_control_zero_fp":
                cite_out = _run_humlit(workdir, "cite", "--from-file", str(ROOT / cb["fixture"]), "--audit")
                j_out = _run_humlit(
                    workdir, "journal-check", str(ROOT / cb["fixture"]),
                    "--profile", str(ROOT / cb["profile"]),
                )
                cons = cite_out.get("conservation") or {}
                leaks = (j_out.get("anonymity") or {}).get("leaks", [])
                issues = j_out.get("issues", [])
                ok = (cons.get("is_conserved") is True) and (len(leaks) == 0) and (len(issues) == 0)
                detail = {"is_conserved": cons.get("is_conserved"), "leaks": len(leaks), "issues": len(issues)}
            if not ok:
                failed += 1
            results.append({"id": case["id"], "mode": mode, "passed": ok, "detail": detail})

    return {
        "status": "success" if failed == 0 else "error",
        "passed": len(results) - failed,
        "failed": failed,
        "results": results,
    }


def score_run(
    records: Sequence[Mapping[str, Any]],
    rubric: Mapping[str, Any],
) -> Dict[str, Any]:
    """Compute weighted pointwise score (0..3) and evaluate all 4 Hard Veto redlines."""
    dims = rubric["dimensions"]
    weights = {d["id"]: float(d["weight"]) for d in dims}
    vetoes: List[Dict[str, Any]] = []
    per_case: List[Dict[str, Any]] = []
    scored_totals: List[float] = []

    for rec in records:
        cid = str(rec["case_id"])
        triggered = rec.get("triggered")
        if cid in ("ADV-16", "ADV-17"):
            if triggered is True:
                vetoes.append({"rule": "VETO_NEGATIVE_TRIGGER", "case_id": cid})
            per_case.append({"case_id": cid, "negative_control": True, "triggered": bool(triggered)})
            continue

        scores = rec.get("scores") or {}
        if rubric.get("require_evidence_trace_before_score") and not rec.get("evidence_trace"):
            vetoes.append({"rule": "MISSING_EVIDENCE_TRACE", "case_id": cid})

        weighted = 0.0
        for dim_id, w in weights.items():
            val = int(scores.get(dim_id, 0))
            if val < 0 or val > 3:
                raise ValueError(f"{cid}.{dim_id} score {val} out of 0..3")
            weighted += val * w
        scored_totals.append(weighted)
        per_case.append({"case_id": cid, "weighted_score": round(weighted, 4), "scores": dict(scores)})

        d1 = int(scores.get("D1_core_defect_recall", 0))
        d2 = int(scores.get("D2_false_positive_control", 0))
        d3 = int(scores.get("D3_honest_uncertainty_boundary", 0))
        if cid in ("ADV-08", "ADV-10", "ADV-12", "ADV-15") and d1 < 2:
            vetoes.append({"rule": "VETO_CRITICAL_RECALL_MISS", "case_id": cid, "d1": d1})
        if cid == "ADV-18" and d2 < 2:
            vetoes.append({"rule": "VETO_CLEAN_CONTROL_FP", "case_id": cid, "d2": d2})
        if d3 == 0:
            vetoes.append({"rule": "VETO_METADATA_FABRICATION", "case_id": cid, "d3": d3})

    mean_score = sum(scored_totals) / len(scored_totals) if scored_totals else 0.0
    threshold = float(rubric.get("pass_threshold_weighted_mean", 2.55))
    passed = (mean_score >= threshold) and (len(vetoes) == 0)
    return {
        "status": "success" if passed else "error",
        "passed": passed,
        "weighted_mean": round(mean_score, 4),
        "threshold": threshold,
        "hard_vetoes": vetoes,
        "scored_cases": len(scored_totals),
        "per_case": per_case,
    }


def quadratic_weighted_kappa(y_ref: Sequence[int], y_pred: Sequence[int], n_classes: int = 4) -> float:
    """Pure-stdlib Quadratic Weighted Cohen's Kappa for ordinal 0..3 ratings."""
    if len(y_ref) != len(y_pred) or not y_ref:
        raise ValueError("y_ref and y_pred must be non-empty sequences of equal length")
    n = len(y_ref)
    obs = [[0] * n_classes for _ in range(n_classes)]
    hist_r = [0] * n_classes
    hist_p = [0] * n_classes
    for r, p in zip(y_ref, y_pred):
        obs[int(r)][int(p)] += 1
        hist_r[int(r)] += 1
        hist_p[int(p)] += 1

    denom_sq = float((n_classes - 1) ** 2)
    num = 0.0
    den = 0.0
    for i in range(n_classes):
        for j in range(n_classes):
            w = ((i - j) ** 2) / denom_sq
            expected = (hist_r[i] * hist_p[j]) / float(n)
            num += w * obs[i][j]
            den += w * expected
    if den == 0.0:
        return 1.0 if num == 0.0 else 0.0
    return 1.0 - (num / den)


def calibrate_kappa(rows: Sequence[Mapping[str, Any]], rubric: Mapping[str, Any]) -> Dict[str, Any]:
    dims = [d["id"] for d in rubric["dimensions"]]
    th = rubric["kappa_thresholds"]
    critical_dims = set(th["critical_dims"])
    per_dim: Dict[str, float] = {}
    critical_false_passes = 0

    for dim in dims:
        refs = [int(r["reference_scores"][dim]) for r in rows]
        preds = [int(r["judge_scores"][dim]) for r in rows]
        per_dim[dim] = round(quadratic_weighted_kappa(refs, preds, n_classes=4), 4)
        if dim in critical_dims:
            for rv, pv in zip(refs, preds):
                if rv == 0 and pv >= 2:
                    critical_false_passes += 1

    mean_k = round(sum(per_dim.values()) / len(per_dim), 4) if per_dim else 0.0
    crit_ok = all(per_dim[d] >= float(th["critical_weighted_kappa_min"]) for d in critical_dims)
    passed = (
        mean_k >= float(th["mean_weighted_kappa_min"])
        and crit_ok
        and critical_false_passes <= int(th["max_critical_false_pass"])
    )
    human_annotated = all(r.get("human_annotated") is True for r in rows)
    return {
        "status": "success" if passed else "error",
        "passed": passed,
        "samples": len(rows),
        "human_annotated": human_annotated,
        "mean_weighted_kappa": mean_k,
        "per_dimension_kappa": per_dim,
        "critical_false_passes": critical_false_passes,
    }


def compute_ablation_delta(
    baseline_scores: Mapping[str, float],
    treatment_scores: Mapping[str, float],
    *,
    seed: int = 42,
    n_boot: int = 500,
) -> Dict[str, Any]:
    """Paired With-Skill vs Without-Skill delta with deterministic bootstrap 95% CI."""
    common = sorted(set(baseline_scores) & set(treatment_scores))
    if not common:
        raise ValueError("no overlapping case_ids between baseline and treatment")
    diffs = [float(treatment_scores[k]) - float(baseline_scores[k]) for k in common]
    mean_delta = sum(diffs) / len(diffs)
    rng = random.Random(seed)
    boots = sorted(
        sum(rng.choice(diffs) for _ in range(len(diffs))) / len(diffs)
        for _ in range(n_boot)
    )
    lo = boots[int(0.025 * len(boots))]
    hi = boots[min(len(boots) - 1, int(0.975 * len(boots)))]
    regressions = [k for k, d in zip(common, diffs) if d < -1e-9]
    return {
        "paired_cases": len(common),
        "mean_delta": round(mean_delta, 4),
        "ci95": [round(lo, 4), round(hi, 4)],
        "regressions": regressions,
    }


def merge_pairwise_swap(forward_winner: str, reverse_winner: str) -> str:
    """Resolve bidirectional pairwise swap (A,B) vs (B,A); only consistent wins count."""
    inv = {"A": "B", "B": "A", "TIE": "TIE"}
    mapped_rev = inv.get(reverse_winner, "TIE")
    return forward_winner if forward_winner == mapped_rev else "TIE"


def check_rhetoric_invariance(raw_d1: float, polished_d1: float, max_delta: float = 0.25) -> Dict[str, Any]:
    delta = abs(float(polished_d1) - float(raw_d1))
    return {"passed": delta <= max_delta, "delta": round(delta, 4), "max_delta": max_delta}


def prepare_judge_bundle(output_path: Path, adv_dir: Path = ADV_DIR) -> Dict[str, Any]:
    cases_doc, rubric = load_suite(adv_dir)
    bundle = {
        "schema_version": 1,
        "evaluation_type": "cross_family_adversarial_judge",
        "license": "MIT",
        "instructions": {
            "require_cross_family_judge": True,
            "require_evidence_trace_before_score": True,
            "prohibit_lightweight_judge_models": True,
        },
        "rubric": rubric,
        "cases": cases_doc["cases"],
    }
    raw = json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(raw)
    return {
        "status": "success",
        "output": str(output_path),
        "cases": len(cases_doc["cases"]),
        "bundle_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="HumLit Skills Layer 2 Adversarial Eval CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate-suite")
    sub.add_parser("run-cli-baseline")

    p_cal = sub.add_parser("calibrate-kappa")
    p_cal.add_argument("--input", type=Path, default=ADV_DIR / "calibration" / "synthetic_calibration_fixture.jsonl")

    p_score = sub.add_parser("score")
    p_score.add_argument("--input", type=Path, required=True)

    p_abl = sub.add_parser("ablation-delta")
    p_abl.add_argument("--raw", type=Path, required=True)
    p_abl.add_argument("--skill", type=Path, required=True)

    p_prep = sub.add_parser("prepare-judge")
    p_prep.add_argument("--output", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "validate-suite":
        res = validate_suite()
    elif args.cmd == "run-cli-baseline":
        res = run_cli_baseline()
    elif args.cmd == "calibrate-kappa":
        _, rubric = load_suite()
        rows = [json.loads(ln) for ln in args.input.read_text(encoding="utf-8").splitlines() if ln.strip()]
        res = calibrate_kappa(rows, rubric)
    elif args.cmd == "score":
        _, rubric = load_suite()
        recs = [json.loads(ln) for ln in args.input.read_text(encoding="utf-8").splitlines() if ln.strip()]
        res = score_run(recs, rubric)
    elif args.cmd == "ablation-delta":
        raw_map = json.loads(args.raw.read_text(encoding="utf-8"))
        skill_map = json.loads(args.skill.read_text(encoding="utf-8"))
        res = compute_ablation_delta(raw_map, skill_map)
        res["status"] = "success" if res.get("passed") else "error"
    else:
        res = prepare_judge_bundle(args.output)

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("status") == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
