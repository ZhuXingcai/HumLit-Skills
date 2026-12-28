import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from humlit.cli import _common, citation_cmd  # noqa: E402
from humlit.core import retractions  # noqa: E402


def _write_retraction_csv(path: Path) -> None:
    path.write_text(
        "Record ID,OriginalPaperDOI,RetractionNature,RetractionDate,Reason,RetractionDOI,Title,Journal\n"
        "1,https://doi.org/10.1000/retracted1,Retraction,2025-05-01,+Fabrication,10.1000/r1,Bad Paper,J1\n"
        "2,10.1000/reinstated1,Retraction,2024-01-01,+Error,10.1000/r2,Fixed Paper,J2\n"
        "3,10.1000/reinstated1,Reinstatement,2025-06-01,+Cleared,10.1000/r3,Fixed Paper,J2\n"
        "4,10.1000/concern1,Expression of concern,2025-02-01,+Query,,Concern Paper,J3\n",
        encoding="utf-8",
    )


def _write_text_pdf(path: Path, text: str) -> None:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for i, b in enumerate(objs, 1):
        offs.append(len(out))
        out.extend(f"{i} 0 obj\n".encode("latin-1") + b + b"\nendobj\n")
    xp = len(out)
    out.extend(f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode("latin-1"))
    for o in offs[1:]:
        out.extend(f"{o:010d} 00000 n \n".encode("latin-1"))
    out.extend(f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xp}\n%%EOF\n".encode("latin-1"))
    path.write_bytes(bytes(out))


def test_retraction_watch_csv_and_reinstatement_override(tmp_path):
    csv_fp = tmp_path / "rw.csv"
    _write_retraction_csv(csv_fp)
    res = retractions.check_papers_retractions(
        [
            {"doi": "10.1000/RETRACTED1", "title": "Bad"},
            {"doi": "doi:10.1000/reinstated1", "title": "Fixed"},
            {"doi": "10.1000/concern1", "title": "Concern"},
            {"doi": "10.1000/upstream", "title": "OA Flagged", "is_retracted": True},
        ],
        csv_path=csv_fp,
    )
    assert res["csv_loaded"] is True
    retracted_dois = {h["doi"] for h in res["retracted_hits"]}
    assert retracted_dois == {"10.1000/retracted1", "10.1000/upstream"}
    assert len(res["reinstated_notes"]) == 1
    assert res["reinstated_notes"][0]["is_retracted"] is False
    assert len(res["concern_or_correction_hits"]) == 1


def test_cite_audit_offline_without_session(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    csv_fp = tmp_path / "rw.csv"
    _write_retraction_csv(csv_fp)
    draft = tmp_path / "draft.md"
    draft.write_text(
        "Empirical studies show strong effects [1] and (Smith, 2020). Later evidence conflicts [3].\n\n"
        "## 参考文献\n\n"
        "[1] Author A. Title. 2024. https://doi.org/10.1000/retracted1\n"
        "[2] Author B. Uncited. 2023.\n",
        encoding="utf-8",
    )

    citation_cmd.cmd_cite(SimpleNamespace(
        audit=True, from_file=str(draft), project=None,
        check_fidelity=False, retraction_csv=str(csv_fp),
    ))
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "success"
    assert out["conservation"]["is_conserved"] is False
    assert out["conservation"]["gaps"] == [2]
    assert out["conservation"]["cited_missing_in_bib"] == [3]
    assert out["conservation"]["bib_uncited_in_body"] == [2]
    assert "Smith, 2020" in out["author_year_citations"]
    assert len(out["retractions"]["retracted_hits"]) == 1


def test_cite_audit_with_fidelity_local_pdf(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    pdf_fp = tmp_path / "paper1.pdf"
    _write_text_pdf(pdf_fp, "Digital governance significantly improves trust in 2024 surveys.")
    _common._save_session(
        [{"title": "Governance Study", "doi": "10.1000/clean1", "local_pdf": str(pdf_fp)}],
        project="fid",
    )
    draft = tmp_path / "draft.md"
    draft.write_text(
        "Prior governance surveys show trust gains [1].\n\n## References\n\n[1] Governance Study. 2024.\n",
        encoding="utf-8",
    )

    citation_cmd.cmd_cite(SimpleNamespace(
        audit=True, from_file=str(draft), project="fid",
        check_fidelity=True, retraction_csv=None,
    ))
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "success"
    assert len(out["fidelity_draft"]) == 1
    item = out["fidelity_draft"][0]
    assert item["matched_page"] == 1
    assert "governance" in item["pdf_snippet"].lower()
    assert item["verification_status"] == "needs_human_or_agent_review"


def test_retraction_us_dates_and_bracket_bounds_and_toc(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    csv_fp = tmp_path / "rw_us.csv"
    csv_fp.write_text(
        "Record ID,OriginalPaperDOI,RetractionNature,RetractionDate,Reason,RetractionDOI,Title,Journal\n"
        "10,10.1000/us_reinstated,Retraction,6/1/2024 0:00,+Error,,US Fixed,J1\n"
        "11,10.1000/us_reinstated,Reinstatement,1/15/2025 0:00,+Cleared,,US Fixed,J1\n"
        "12,10.1000/us_reretracted,Reinstatement,9/1/2023 0:00,+Cleared,,US Bad,J2\n"
        "13,10.1000/us_reretracted,Retraction,2/1/2024 0:00,+Fabrication,,US Bad,J2\n",
        encoding="utf-8",
    )
    res = retractions.check_papers_retractions(
        [
            {"doi": "https://dx.doi.org/10.1000/us_reinstated"},
            {"doi": "doi:https://doi.org/10.1000/us_reretracted"},
        ],
        csv_path=csv_fp,
    )
    assert {h["doi"] for h in res["retracted_hits"]} == {"10.1000/us_reretracted"}
    assert {h["doi"] for h in res["reinstated_notes"]} == {"10.1000/us_reinstated"}

    # TOC "参考文献" + doc number [2024] + huge bracket [9999999] + author-year DOI retraction
    draft = tmp_path / "complex.md"
    draft.write_text(
        "# 目录\n\n参考文献\n\n# 正文\n\n依据国办发[2024]12号文件与编号[9999999]，参考 (Smith, 2020)。\n\n"
        "## 参考文献\n\nSmith J. Study. 2020. https://doi.org/10.1000/us_reretracted\n\n## 致谢\n\n感谢支持[1]。\n",
        encoding="utf-8",
    )
    citation_cmd.cmd_cite(SimpleNamespace(
        audit=True, from_file=str(draft), project=None,
        check_fidelity=False, retraction_csv=str(csv_fp),
    ))
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "success"
    assert out["conservation"]["gaps"] == []
    assert "[2024]" in out["numeric_citations"]["ignored_large_brackets"]
    assert "[9999999]" in out["numeric_citations"]["ignored_large_brackets"]
    assert len(out["retractions"]["retracted_hits"]) == 1
