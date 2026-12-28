import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from humlit.cli import research_cmd  # noqa: E402
from humlit.core.survey_qc import run_survey_qc  # noqa: E402


def test_survey_qc_flags_straightlining_attention_and_computes_alpha():
    rows = [
        {"group": "A", "att": "3", "q1": "4", "q2": "5", "q3": "4", "q4": "5"},
        {"group": "A", "att": "3", "q1": "2", "q2": "1", "q3": "2", "q4": "1"},
        {"group": "B", "att": "3", "q1": "5", "q2": "4", "q3": "5", "q4": "4"},
        {"group": "B", "att": "3", "q1": "1", "q2": "2", "q3": "1", "q4": "2"},
        {"group": "B", "att": "3", "q1": "3", "q2": "3", "q3": "4", "q4": "4"},
        # Straightliner (max_run = 4)
        {"group": "A", "att": "3", "q1": "5", "q2": "5", "q3": "5", "q4": "5"},
        # Failed attention check
        {"group": "B", "att": "1", "q1": "4", "q2": "3", "q3": "4", "q4": "3"},
    ]
    res = run_survey_qc(
        rows,
        scale_cols=["q1", "q2", "q3", "q4"],
        attention_col="att",
        attention_val="3",
        group_col="group",
        max_run_threshold=4,
    )
    assert res["status"] == "success"
    assert res["total_n"] == 7
    assert res["valid_n"] == 5
    assert res["straightline_count"] == 1
    assert res["attention_fail_count"] == 1
    assert res["group_balance"]["counts"] == {"A": 2, "B": 3}
    assert res["reliability"]["cronbach_alpha"] is not None
    assert res["reliability"]["cronbach_alpha"] > 0.9
    assert "lavaan" in res["boundary_note"]


def test_data_table_cli_survey_qc_mode(tmp_path, capsys):
    csv_fp = tmp_path / "survey.csv"
    csv_fp.write_text(
        "group,att,q1,q2,q3,q4\n"
        "A,3,5,4,5,4\n"
        "A,3,1,2,1,2\n"
        "B,3,4,5,4,5\n"
        "B,3,2,1,2,1\n",
        encoding="utf-8",
    )
    research_cmd.cmd_data_table(SimpleNamespace(
        filepath=str(csv_fp),
        type="survey-qc",
        columns="q1,q2,q3,q4",
        attention_col="att",
        attention_val="3",
        group_col="group",
        max_run_threshold=4,
        output=None,
        raw=False,
    ))
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "success"
    assert out["valid_n"] == 4
    assert out["reliability"]["cronbach_alpha"] is not None
