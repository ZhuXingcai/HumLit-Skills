import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from humlit.cli import _common, download_cmd, docx_cmd, env_cmd, review_cmd  # noqa: E402
from humlit.core import hints, ledger  # noqa: E402
from humlit.core.ledger_views import build_lod0_head, inspect_pdf_text_quality  # noqa: E402


def _make_blank_pdf(path: Path) -> None:
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with path.open("wb") as fh:
        writer.write(fh)


def test_library_head_intent_screen_and_ssot_cascade(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    # Empty project head must succeed and stay compact without creating .humlit/
    review_cmd.cmd_library(SimpleNamespace(project="demo", head=True))
    head0 = json.loads(capsys.readouterr().out)
    assert head0["status"] == "success"
    assert head0["lod"] == 0
    assert head0["funnel"]["total"] == 0
    assert not (tmp_path / ".humlit").exists()

    # Seed papers and run intent + screen + ssot cascade
    _common._save_session(
        [{"title": "A", "doi": "10.1/a", "year": 2024}, {"title": "B", "doi": "10.1/b", "abstract": "abs"}],
        project="demo",
    )
    review_cmd.cmd_library(SimpleNamespace(project="demo", set_intent="核对样本口径", next_focus="复核旧表"))
    capsys.readouterr()

    review_cmd.cmd_library(SimpleNamespace(project="demo", screen="1", status="included", reason="核心实证"))
    capsys.readouterr()

    review_cmd.cmd_library(SimpleNamespace(project="demo", ssot_set="sample_n=500"))
    capsys.readouterr()
    review_cmd.cmd_library(SimpleNamespace(project="demo", ssot_set="sample_n=480"))
    ssot_res = json.loads(capsys.readouterr().out)
    assert ssot_res["stale_mark_created"]["status"] == "open"
    mark_id = ssot_res["stale_mark_created"]["mark_id"]

    review_cmd.cmd_library(SimpleNamespace(project="demo", deprecate="旧口径500", replace_with="新口径480"))
    capsys.readouterr()

    head = build_lod0_head("demo")
    assert head["funnel"] == {"total": 2, "inbox": 1, "included": 1, "excluded": 0}
    assert head["ssot"] == {"parameters": 1, "deprecated_terms": 1, "artifacts": 0}
    assert head["health"]["open_stale_marks"] == 1
    assert len(json.dumps(head, ensure_ascii=False).encode("utf-8")) <= 1500
    assert len(head["digest"]) <= 220

    # Status filter returns only included item
    review_cmd.cmd_library(SimpleNamespace(project="demo", status="included", limit=None))
    filtered = json.loads(capsys.readouterr().out)
    assert filtered["count"] == 1
    assert filtered["results"][0]["title"] == "A"

    # Resolve stale mark
    review_cmd.cmd_library(SimpleNamespace(project="demo", resolve_stale=mark_id, note="已同步"))
    capsys.readouterr()
    assert build_lod0_head("demo")["health"]["open_stale_marks"] == 0


def test_pdf_quality_and_local_root_scan(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    pdf_dir = tmp_path / "pdfs"
    pdf_dir.mkdir()
    blank_pdf = pdf_dir / "scan.pdf"
    _make_blank_pdf(blank_pdf)

    q = inspect_pdf_text_quality(blank_pdf)
    assert q["ocr_needed"] is True
    assert q["extractability_tier"] == "scan_or_garbled"
    assert "quality" + "_score" not in q

    docx_cmd.cmd_pdf_meta(SimpleNamespace(filepath=str(blank_pdf), quality=True))
    out = json.loads(capsys.readouterr().out)
    assert out["pdf_quality"]["ocr_needed"] is True
    assert any(h["id"] == "H_PDF_SCAN_OCR_NEEDED" for h in out.get("next_hints", []))

    review_cmd.cmd_library(SimpleNamespace(project="demo", add_root=str(pdf_dir), label="raw"))
    capsys.readouterr()
    review_cmd.cmd_library(SimpleNamespace(project="demo", scan_local=True))
    scan = json.loads(capsys.readouterr().out)
    assert scan["pdf_files"] == 1
    assert scan["ocr_needed_files"] == 1


def test_batch_download_checkpoint_and_retry_failed(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_batch_download(*, urls, save_dir, file_format):
        calls.append(list(urls))
        if len(calls) == 1:
            return {
                "status": "partial",
                "results": [{"url": urls[0], "path": "ok.pdf"}],
                "errors": [{"url": urls[1], "code": "DOWNLOAD_TIMEOUT"}],
            }
        return {"status": "success", "results": [{"url": urls[0], "path": "retry_ok.pdf"}], "errors": []}

    import humlit.core.cnki as cnki_pkg
    monkeypatch.setattr(cnki_pkg, "batch_download_cnki", fake_batch_download)
    urls = ["https://kns.cnki.net/a/1", "https://kns.cnki.net/a/2"]
    download_cmd.cmd_batch_download(SimpleNamespace(
        urls=urls, from_session=False, top_n=None, dir=str(tmp_path / "dl"),
        file_format="pdf", fallback_format=None, no_report=True, project="demo", retry_failed=None,
    ))
    first = json.loads(capsys.readouterr().out)
    assert first["retryable_failed"] == 1
    assert first["run_id"].startswith("dl_")
    cp_saved = ledger.load_run_checkpoint("demo", first["run_id"])
    assert cp_saved["succeeded_count"] == 1

    download_cmd.cmd_batch_download(SimpleNamespace(
        urls=[], from_session=False, top_n=None, dir=str(tmp_path / "dl"),
        file_format="pdf", fallback_format=None, no_report=True, project="demo", retry_failed="latest",
    ))
    second = json.loads(capsys.readouterr().out)
    assert second["status"] == "success"
    assert second["resolved_run_id"] == first["run_id"]
    assert calls[1] == ["https://kns.cnki.net/a/2"]
    assert build_lod0_head("demo")["health"]["retryable_runs"] == []

    # Second retry reports NO_RETRYABLE_RUN
    download_cmd.cmd_batch_download(SimpleNamespace(
        urls=[], from_session=False, top_n=None, dir=str(tmp_path / "dl"),
        file_format="pdf", fallback_format=None, no_report=True, project="demo", retry_failed="latest",
    ))
    third = json.loads(capsys.readouterr().out)
    assert third["code"] == "NO_RETRYABLE_RUN"


def test_hints_throttle_channels_overflow_and_clean_cache(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".humlit" / "data").mkdir(parents=True)
    rw_file = tmp_path / ".humlit" / "data" / "retraction_watch.csv"
    rw_file.write_text("Record ID,OriginalPaperDOI\n", encoding="utf-8")

    h_list = [hints.make_hint(f"H_TEST_{i}", "P1", f"fact {i}", "cond", "humlit check", f"k{i}") for i in range(4)]
    kept, suppressed = hints.filter_and_throttle_hints(h_list)
    assert len(kept) == 3
    assert suppressed == 1

    # Immediate repeat with identical state is suppressed
    kept2, suppressed2 = hints.filter_and_throttle_hints(h_list[:1])
    assert kept2 == []
    assert suppressed2 == 1

    # Edge-flip re-emits
    flipped = [hints.make_hint("H_TEST_0", "P1", "fact 0 changed", "cond", "humlit check", "k0")]
    kept3, _ = hints.filter_and_throttle_hints(flipped)
    assert len(kept3) == 1

    # stderr channel keeps stdout JSON clean
    hints.emit_payload({"status": "success", "n": 1}, hints=flipped, channel="stderr", verbose_hints=True)
    captured = capsys.readouterr()
    assert "next_hints" not in json.loads(captured.out)
    assert "<humlit_hints>" in captured.err

    # Opt-in overflow spills to .humlit/tmp/ and clean-cache --all cleans tmp/ but protects data/
    monkeypatch.setenv("HUMLIT_MAX_STDOUT_BYTES", "50")
    hints.emit_payload({"status": "success", "blob": "x" * 200}, channel="none")
    spilled = json.loads(capsys.readouterr().out)
    assert spilled["truncated"] is True
    overflow_file = Path(spilled["_harness"]["overflow_file"])
    assert overflow_file.is_file()
    monkeypatch.delenv("HUMLIT_MAX_STDOUT_BYTES", raising=False)

    env_cmd.cmd_clean_cache(SimpleNamespace(clean_all=True, dry_run=False))
    capsys.readouterr()
    assert not overflow_file.exists()
    assert rw_file.is_file()


def test_review_fixes_traversal_conflicts_hints_and_corrupt_ssot(monkeypatch, tmp_path, capsys):
    import pytest
    monkeypatch.chdir(tmp_path)

    # 1. Path traversal rejected in load_run_checkpoint
    _common._save_session([{"title": "Secret", "year": 2024}], project="sec")
    assert ledger.load_run_checkpoint("sec", "../session") is None
    assert ledger.load_run_checkpoint("sec", "../../etc/passwd") is None

    # 2. Year conflict & screening state survive merge when year changes
    _common._save_session([{"title": "Same Title Study", "year": 2022}], project="conf")
    review_cmd.cmd_library(SimpleNamespace(project="conf", screen="1", status="included", reason="keep"))
    capsys.readouterr()
    _common._save_session([{"title": "Same Title Study", "year": 2023}], append=True, project="conf")
    review_cmd.cmd_library(SimpleNamespace(project="conf", conflicts=True))
    c_out = json.loads(capsys.readouterr().out)
    assert c_out["count"] == 1
    head = build_lod0_head("conf")
    assert head["funnel"]["included"] == 1
    assert head["evidence"]["metadata_conflicts"] == 1

    # 3. Corrupt hint_state ts, Chinese project, non-looping retry hint, nested OA DOI
    hs = tmp_path / ".humlit" / "hint_state.json"
    hs.write_text(json.dumps({"k": {"hash": "abc", "ts": "corrupt"}}), encoding="utf-8")
    kept, _ = hints.filter_and_throttle_hints([hints.make_hint("H_X", "P1", "f", "c", "humlit check", "k")])
    assert len(kept) == 1

    derived = hints.derive_contextual_hints({
        "project": "论文实验",
        "health": {"retryable_runs": ["dl_20261229_abc123"]},
        "code": "OA_NOT_FOUND",
        "metadata": {"doi": "10.1000/nested"},
    })
    by_id = {h["id"]: h for h in derived}
    assert "batch-download --retry-failed dl_20261229_abc123 --project 论文实验" in by_id["H_BATCH_RETRY_FAILED"]["command"]
    assert "10.1000/nested" in by_id["H_OA_FALLBACK_REPO"]["command"]

    # 4. Corrupt ssot.json backs up and raises LedgerError instead of silent wipe
    ssot_fp = ledger.ssot_file("badssot")
    ssot_fp.parent.mkdir(parents=True, exist_ok=True)
    ssot_fp.write_text("{bad json", encoding="utf-8")
    with pytest.raises(ledger.LedgerError):
        ledger.load_ssot("badssot")
    assert list(ssot_fp.parent.glob("ssot.json.corrupt-*.bak"))

    # 5. cmd_projects isolates a single corrupt project
    bad_p = tmp_path / ".humlit" / "projects" / "broken"
    bad_p.mkdir(parents=True, exist_ok=True)
    (bad_p / "session.json").write_text("{not json", encoding="utf-8")
    review_cmd.cmd_projects(SimpleNamespace())
    projs = {p["name"]: p for p in json.loads(capsys.readouterr().out)["projects"]}
    assert projs["broken"]["status"] == "corrupt"
    assert projs["conf"]["count"] == 1
