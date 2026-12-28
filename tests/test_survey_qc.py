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


def test_survey_qc_edge_cases_and_docx_output(tmp_path, capsys):
    # Missing column rejected
    err = run_survey_qc([{"q1": "3"}], scale_cols=["missing_col"])
    assert err["status"] == "error"
    assert err["code"] == "COLUMN_NOT_FOUND"

    # Missing value breaks straightline run; float attention "3.0" matches "3"; zero-variance alpha is None
    rows = [
        {"att": "3.0", "q1": "5", "q2": "", "q3": "5", "q4": "", "q5": "5"},
        {"att": "3", "q1": "2", "q2": "2", "q3": "2", "q4": "2", "q5": "2"},
        {"att": "3.0", "q1": "2", "q2": "2", "q3": "2", "q4": "2", "q5": "2"},
        {"att": "3.0", "q1": "2", "q2": "2", "q3": "2", "q4": "2", "q5": "2"},
    ]
    qc = run_survey_qc(rows, scale_cols=["q1", "q2", "q3", "q4", "q5"], attention_col="att", attention_val="3", max_run_threshold=3)
    assert qc["attention_fail_count"] == 0
    assert qc["straightline_rows"] == [2, 3, 4]  # row 1 NOT flagged because "" broke the run

    const_rows = [{"q1": "3", "q2": "3"} for _ in range(4)]
    const_qc = run_survey_qc(const_rows, scale_cols=["q1", "q2"], max_run_threshold=8)
    assert const_qc["reliability"]["cronbach_alpha"] is None
    assert const_qc["reliability"]["scale_cols"] == ["q1", "q2"]

    # Corrupt file returns DATA_LOAD_ERROR JSON
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{broken", encoding="utf-8")
    research_cmd.cmd_data_table(SimpleNamespace(
        filepath=str(bad_json), type="survey-qc", columns=None,
        attention_col=None, attention_val=None, group_col=None,
        max_run_threshold=8, format="markdown", output=None, raw=False,
    ))
    bad_out = json.loads(capsys.readouterr().out)
    assert bad_out["status"] == "error"
    assert bad_out["code"] == "DATA_LOAD_ERROR"

    # --format docx emits valid readable .docx
    from docx import Document
    csv_fp = tmp_path / "s.csv"
    csv_fp.write_text("q1,q2\n5,4\n1,2\n4,5\n2,1\n", encoding="utf-8")
    docx_out = tmp_path / "qc.docx"
    research_cmd.cmd_data_table(SimpleNamespace(
        filepath=str(csv_fp), type="survey-qc", columns="q1,q2",
        attention_col=None, attention_val=None, group_col=None,
        max_run_threshold=4, format="docx", output=str(docx_out), raw=False,
    ))
    d_out = json.loads(capsys.readouterr().out)
    assert d_out["status"] == "success"
    reopened = Document(str(docx_out))
    assert any("Survey QC" in p.text or "问卷质量控制" in p.text for p in reopened.paragraphs)
