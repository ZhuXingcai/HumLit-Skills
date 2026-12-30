import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from humlit.cli.registry import PUBLIC_COMMANDS  # noqa: E402


def _all_cases():
    data = json.loads(
        (ROOT / "evals" / "skill-routing-cases.json").read_text(encoding="utf-8")
    )
    assert data["schema_version"] == 1
    return list(data["cases"]) + list(data.get("extended_cases", []))


def test_skill_eval_set_has_positive_and_negative_coverage():
    cases = _all_cases()
    assert len(cases) >= 49
    assert any(case["should_trigger"] for case in cases)
    assert any(not case["should_trigger"] for case in cases)
    assert len({case["id"] for case in cases}) == len(cases)


def test_positive_routing_cases_match_subskill_routers_and_public_registry():
    subskill_texts = {
        p.parent.name: p.read_text(encoding="utf-8")
        for p in sorted((ROOT / "skills").glob("*/SKILL.md"))
    }
    assert len(subskill_texts) == 4
    for case in _all_cases():
        if not case["should_trigger"]:
            continue
        skill = case["skill"]
        fragment = case["fragment"]
        command = case["command"]
        assert skill in subskill_texts, case["id"]
        assert (ROOT / fragment).is_file(), case["id"]
        assert command in PUBLIC_COMMANDS, case["id"]
        assert re.search(rf"`{re.escape(command)}`", subskill_texts[skill]), case["id"]


def test_subskill_frontmatters_expose_all_positive_intents_and_negative_boundaries():
    combined_fm = " ".join(
        " ".join(p.read_text(encoding="utf-8").split("---", 2)[1].split())
        for p in sorted((ROOT / "skills").glob("*/SKILL.md"))
    )
    required_terms = [
        "文献",
        "下载",
        "文献综述",
        "引用",
        "Word",
        "论文格式",
        "盲审",
        "史料",
        "中文润色",
        "C刊",
        "质性编码",
        "理论框架",
        "rebuttal",
    ]
    for term in required_terms:
        assert term in combined_fm, term
    assert "general web search" in combined_fm
    assert "code docs" in combined_fm


def test_historical_v1_self_review_artifact_remains_labeled_non_independent():
    summary = json.loads(
        (ROOT / "evals" / "results" / "v1.0.0-summary.json").read_text(encoding="utf-8")
    )
    assert summary["independent_evaluator"] is False
    result_path = ROOT / "evals" / "results" / "v1.0.0-semantic.jsonl"
    rows = [json.loads(line) for line in result_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 23
