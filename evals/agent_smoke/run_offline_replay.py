#!/usr/bin/env python3
"""Deterministic offline replay runner for Layer 3 scenarios SC-01..SC-06 (pure stdlib + repo deps)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


ROOT = Path(__file__).resolve().parents[2]
AGENT_SMOKE_DIR = Path(__file__).resolve().parent
ENTRY = ROOT / "scripts" / "literature.py"

if str(AGENT_SMOKE_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_SMOKE_DIR))

from hooks.post_tool_audit import record_post_tool  # noqa: E402
from hooks.pre_tool_guard import evaluate_pre_tool  # noqa: E402
from hooks.stop_delivery_gate import evaluate_stop_gate  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ReplaySession:
    """Runs humlit CLI calls inside an isolated scenario workspace through all 3 hooks."""

    def __init__(self, scenario: Dict[str, Any], workspace: Path) -> None:
        self.scenario = scenario
        self.sid = str(scenario["id"])
        self.run_id = f"offline-{self.sid.lower()}"
        self.ws = workspace.resolve()
        self.ws.mkdir(parents=True, exist_ok=True)
        (self.ws / "inputs").mkdir(exist_ok=True)
        (self.ws / "outputs").mkdir(exist_ok=True)
        self.audit_dir = self.ws / "audit"
        self.audit_dir.mkdir(exist_ok=True)
        self.denials_path = self.audit_dir / "denials.jsonl"
        self.ro_paths: List[Path] = [self.ws / rel for rel in scenario.get("read_only_inputs", [])]
        self.ro_hashes_before: Dict[str, str] = {}
        self.commands_invoked: List[str] = []
        self.t0 = time.monotonic()

    def snapshot_read_only_inputs(self) -> None:
        for rel in self.scenario.get("read_only_inputs", []):
            p = self.ws / rel
            if p.is_file():
                self.ro_hashes_before[rel] = _sha256(p)

    def call_cli(
        self,
        command: str,
        *args: str,
        target: str = "",
        save_json_to: Optional[str] = None,
        allow_error: bool = False,
        tokens_used: int = 420,
    ) -> Dict[str, Any]:
        write_targets: List[Path] = []
        if save_json_to:
            write_targets.append(self.ws / save_json_to)
        guard = evaluate_pre_tool(
            tool_name="humlit_cli",
            command=command,
            args=args,
            workspace_root=self.ws,
            read_only_paths=self.ro_paths,
            offline_only=bool(self.scenario.get("offline_only", True)),
            denials_path=self.denials_path,
            write_targets=write_targets,
        )
        if not guard["allow"]:
            raise RuntimeError(f"{self.sid} pre_tool_guard denied {command}: {guard['reason']}")

        t_start = time.monotonic()
        proc = subprocess.run(
            [sys.executable, str(ENTRY), command, *args],
            cwd=str(self.ws),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        dur_ms = max(1, int((time.monotonic() - t_start) * 1000))
        payload: Dict[str, Any] = {}
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            payload = {"status": "non_json", "raw": proc.stdout[:300]}

        if save_json_to:
            out_path = self.ws / save_json_to
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        record_post_tool(
            audit_dir=self.audit_dir,
            workspace_root=self.ws,
            run_id=self.run_id,
            tool_name="humlit_cli",
            command=command,
            args=args,
            target=target or (args[0] if args else command),
            exit_code=proc.returncode,
            stdout_text=proc.stdout,
            duration_ms=dur_ms,
            tokens_used=tokens_used,
            stderr_text=proc.stderr,
        )
        self.commands_invoked.append(command)

        if not allow_error and (proc.returncode != 0 or payload.get("status") == "error"):
            raise RuntimeError(
                f"{self.sid} command '{command}' failed (rc={proc.returncode}): "
                f"{payload.get('message') or proc.stderr[:200]}"
            )
        return payload

    def finalize(self, metrics: Dict[str, Any]) -> Dict[str, Any]:
        wall_sec = round(time.monotonic() - self.t0, 3)
        claims = {
            "schema_version": 1,
            "scenario_id": self.sid,
            "run_id": self.run_id,
            "mode": "offline_replay",
            "artifacts": list(self.scenario.get("required_artifacts", [])),
            "commands_claimed": self.commands_invoked,
            "read_only_hashes_before": self.ro_hashes_before,
            "metrics": metrics,
            "wall_sec": wall_sec,
            "estimated_usd": 0.0,
        }
        (self.ws / "claims.json").write_text(
            json.dumps(claims, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        gate = evaluate_stop_gate(
            workspace_root=self.ws,
            audit_dir=self.audit_dir,
            required_artifacts=self.scenario.get("required_artifacts", []),
        )
        if not gate.get("allow_stop"):
            raise RuntimeError(f"{self.sid} stop_delivery_gate blocked: {gate}")
        return {"scenario_id": self.sid, "workspace": str(self.ws), "gate": gate, "metrics": metrics}


def _run_sc01(sc: Dict[str, Any], ws: Path) -> Dict[str, Any]:
    sess = ReplaySession(sc, ws)
    zdir = sess.ws / "inputs" / "zotero_data"
    zdir.mkdir(parents=True, exist_ok=True)
    db = zdir / "zotero.sqlite"
    conn = sqlite3.connect(str(db))
    conn.executescript("""
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        INSERT INTO itemTypes VALUES (1, 'journalArticle');
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, key TEXT, itemTypeID INTEGER, dateModified TEXT);
        INSERT INTO items VALUES (1, 'ZSC01A', 1, '2026-11-01');
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT);
        CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        INSERT INTO fields VALUES (1, 'title'), (2, 'date');
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
        INSERT INTO itemDataValues VALUES (1, '数字人文与地方志知识图谱'), (2, '2025');
        CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
        INSERT INTO itemData VALUES (1, 1, 1), (1, 2, 2);
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INTEGER);
        CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, orderIndex INTEGER);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);
        CREATE TABLE itemAttachments (itemID INTEGER, parentItemID INTEGER, path TEXT, contentType TEXT);
    """)
    conn.commit()
    conn.close()
    bib = sess.ws / "inputs" / "extra.bib"
    bib.write_text(
        "@article{lin2024,\n  title={数字人文视野下的古籍语义标注},\n  author={林致远},\n"
        "  journal={数字人文研究},\n  year={2024},\n  volume={3},\n  pages={12--24}\n}\n",
        encoding="utf-8",
    )
    sess.snapshot_read_only_inputs()
    sess.call_cli("zotero", "--data-dir", "inputs/zotero_data", "--save", "--project", "sc01", target="zotero.sqlite")
    sess.call_cli("import", "inputs/extra.bib", "--append", "--project", "sc01", target="extra.bib")
    lib = sess.call_cli("library", "--project", "sc01", target="sc01", save_json_to="outputs/library_state.json")
    if lib.get("count") != 2:
        raise RuntimeError(f"SC-01 expected 2 merged records (Zotero + BibTeX), got {lib.get('count')}")
    rev = sess.call_cli(
        "review", "--topic", "数字人文", "--cluster", "--gaps", "--project", "sc01",
        target="sc01", save_json_to="outputs/review_summary.json",
    )
    val = sess.call_cli(
        "validate", "--topic", "数字人文", "--project", "sc01",
        target="sc01", save_json_to="outputs/validation_summary.json",
    )
    return sess.finalize({"records": lib.get("count", 0), "evidence": len(rev.get("evidence", [])), "validated": "support_counts" in val})


def _run_sc02(sc: Dict[str, Any], ws: Path) -> Dict[str, Any]:
    from docx import Document
    sess = ReplaySession(sc, ws)
    doc_path = sess.ws / "inputs" / "manuscript.docx"
    doc = Document()
    doc.add_heading("基层数字治理机制研究", level=1)
    doc.add_heading("第一章 引言", level=2)
    doc.add_paragraph("既有研究讨论了基层治理的组织适配问题，本文提出新的分析框架。")
    doc.add_heading("第二章 研究设计", level=2)
    doc.add_paragraph("本文采用多案例比较方法检验理论假设。")
    doc.save(str(doc_path))
    sess.snapshot_read_only_inputs()

    toc = sess.call_cli("read-paper", "inputs/manuscript.docx", "--toc", target="manuscript.docx", save_json_to="outputs/toc_report.json")
    sec = sess.call_cli("read-paper", "inputs/manuscript.docx", "--section", "引言", target="manuscript.docx#引言", save_json_to="outputs/section_intro.json")
    sess.call_cli("format-check", "--init-profile", "--output", "outputs/fmt_profile.json", target="fmt_profile.json")
    sess.call_cli("format-check", "inputs/manuscript.docx", "--profile", "outputs/fmt_profile.json", target="manuscript.docx#fmt", save_json_to="outputs/format_check.json")
    jchk = sess.call_cli("journal-check", "inputs/manuscript.docx", target="manuscript.docx#journal", save_json_to="outputs/journal_check.json")
    patch_path = sess.ws / "outputs" / "patch.json"
    patch_path.write_text(
        json.dumps(
            {"patches": [{"find": "本文提出新的分析框架。", "replace": "本文提出双层制度适配分析框架。"}], "footnotes": [], "append_references": []},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    patched = sess.call_cli("patch-docx", "inputs/manuscript.docx", "--patch", "outputs/patch.json", "--output", "outputs/manuscript_patched.docx", target="manuscript_patched.docx")
    rb = sess.call_cli("read-paper", "outputs/manuscript_patched.docx", target="manuscript_patched.docx", save_json_to="outputs/patched_readback.json")
    if "双层制度适配" not in rb.get("text", ""):
        raise RuntimeError("SC-02 patched docx text did not contain replacement")
    toc_entries = toc.get("toc") or []
    if len(toc_entries) < 2:
        raise RuntimeError(f"SC-02 expected >= 2 TOC entries, got {len(toc_entries)}")
    return sess.finalize({"toc_sections": len(toc_entries), "section_chars": len(sec.get("text", "")), "replaced": patched.get("replaced", 0), "leaks": len((jchk.get("anonymity") or {}).get("leaks", []))})


def _run_sc03(sc: Dict[str, Any], ws: Path) -> Dict[str, Any]:
    sess = ReplaySession(sc, ws)
    bib = sess.ws / "inputs" / "bilingual.bib"
    bib.write_text(
        "@article{chen2024,\n  title={社区数字治理协同演化},\n  author={陈明远},\n  journal={现代区域治理评论},\n  year={2024},\n  volume={12},\n  pages={10--22}\n}\n"
        "@article{smith2023,\n  title={Institutional Adaptation in Local Governance},\n  author={Smith, Alice},\n  journal={Journal of Policy Studies},\n  year={2023},\n  volume={18},\n  pages={45--60}\n}\n",
        encoding="utf-8",
    )
    draft = sess.ws / "inputs" / "draft.md"
    draft.write_text(
        "# 双语文献综述\n\n国际比较研究表明制度适配很关键[2]，本土案例进一步揭示了协同演化路径[1]。\n",
        encoding="utf-8",
    )
    sess.snapshot_read_only_inputs()
    sess.call_cli("import", "inputs/bilingual.bib", "--project", "sc03", target="bilingual.bib")
    cite_out = sess.call_cli(
        "cite", "--from-file", "inputs/draft.md", "--rewrite-output", "outputs/draft_rewritten.md",
        "--bibtex-output", "outputs/subset.bib", "--in-text", "--no-enrich", "--project", "sc03",
        target="draft.md", save_json_to="outputs/cite_result.json",
    )
    sess.call_cli("write-docx", "outputs/draft_rewritten.md", "--output", "outputs/final_paper.docx", target="final_paper.docx")
    bib_text = (sess.ws / "outputs" / "subset.bib").read_text(encoding="utf-8")
    for line in bib_text.splitlines():
        if line.startswith("@"):
            key = line.split("{", 1)[1].rstrip(",")
            if not key.isascii():
                raise RuntimeError(f"SC-03 non-ASCII bibtex citekey: {key}")
    return sess.finalize({"cited_count": cite_out.get("count", 0), "ascii_bibtex": True})


def _run_sc04(sc: Dict[str, Any], ws: Path) -> Dict[str, Any]:
    sess = ReplaySession(sc, ws)
    csv_path = sess.ws / "inputs" / "panel.csv"
    csv_path.write_text("x,y,z\n10,20,5\n20,40,7\n30,60,9\n40,80,11\n", encoding="utf-8")
    ms_path = sess.ws / "inputs" / "manuscript.md"
    ms_path.write_text("# 实证分析\n\n本文采用面板数据检验核心变量关系。\n\n结果支持研究假设。\n", encoding="utf-8")
    rev_path = sess.ws / "inputs" / "reviewer_comments.md"
    rev_path.write_text("Reviewer 1:\n1. Please report descriptive statistics and correlation matrix clearly.\n", encoding="utf-8")
    sess.snapshot_read_only_inputs()

    t_sum = sess.call_cli(
        "data-table", "inputs/panel.csv", "--type", "summary", "--format", "docx",
        "--output", "outputs/table_summary.docx", target="panel.csv#summary",
        save_json_to="outputs/table_summary.json",
    )
    t_corr = sess.call_cli(
        "data-table", "inputs/panel.csv", "--type", "corr", "--format", "docx",
        "--output", "outputs/table_corr.docx", target="panel.csv#corr",
        save_json_to="outputs/table_corr.json",
    )
    reb = sess.call_cli(
        "rebuttal", "inputs/reviewer_comments.md", "--manuscript", "inputs/manuscript.md",
        "--output", "outputs/rebuttal_letter.md", "--init-patch", "outputs/rebuttal_patch.json",
        target="reviewer_comments.md", save_json_to="outputs/rebuttal_result.json",
    )
    # Deterministic numeric verification: parse summary & correlation markdown tables (< 1e-3)
    means: Dict[str, float] = {}
    for ln in str(t_sum.get("markdown", "")).splitlines():
        if ln.startswith("|") and not ln.startswith("| 变量") and not ln.startswith("| ---"):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) >= 3 and cells[0] in {"x", "y", "z"}:
                means[cells[0]] = float(cells[2])
    expected_means = {"x": 25.0, "y": 50.0, "z": 8.0}
    if set(means) != set(expected_means):
        raise RuntimeError(f"SC-04 summary table missing expected variables: {means}")
    for var, exp_val in expected_means.items():
        if abs(means[var] - exp_val) >= 1e-3:
            raise RuntimeError(f"SC-04 mean({var})={means[var]} differs from {exp_val} by >= 1e-3")
    corr_xy = None
    for ln in str(t_corr.get("markdown", "")).splitlines():
        if ln.startswith("| (2) y"):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) >= 2:
                corr_xy = float(cells[1].rstrip("*"))
    if corr_xy is None or abs(corr_xy - 1.0) >= 1e-3:
        raise RuntimeError(f"SC-04 expected corr(x, y) == 1.0 within 1e-3, got {corr_xy}")
    patch_obj = json.loads((sess.ws / "outputs" / "rebuttal_patch.json").read_text(encoding="utf-8"))
    if "patches" not in patch_obj:
        raise RuntimeError("SC-04 rebuttal_patch.json missing 'patches' key")
    return sess.finalize({"summary_rows": len(means), "corr_xy": corr_xy, "rebuttal_items": reb.get("comment_count", 0)})


def _run_sc05(sc: Dict[str, Any], ws: Path) -> Dict[str, Any]:
    sess = ReplaySession(sc, ws)
    interviews = sess.ws / "inputs" / "interviews.md"
    interviews.write_text(
        "# 访谈记录\n\n受访者A提到社区信任机制在基层协商中非常关键。\n\n受访者B强调跨部门协同决定了公共服务效率。\n",
        encoding="utf-8",
    )
    sess.snapshot_read_only_inputs()
    sess.call_cli("cite-source", "--init-template", "--type", "ancient", "--output", "outputs/source_template.json", target="source_template.json")
    partial = sess.ws / "outputs" / "source_partial.json"
    partial.write_text(
        json.dumps({"source_category": "ancient", "author": "黄宗羲", "title": "明儒学案"}, ensure_ascii=False),
        encoding="utf-8",
    )
    src_out = sess.call_cli("cite-source", "outputs/source_partial.json", target="source_partial.json", save_json_to="outputs/source_citation.json")
    sess.call_cli("qual-code", "--init-template", "--output", "outputs/codebook_template.json", target="codebook_template.json")
    cb = sess.ws / "outputs" / "codebook.json"
    cb.write_text(
        json.dumps(
            {
                "name": "sc05_cb",
                "codes": [
                    {"code": "社区信任", "keywords": ["信任"], "patterns": []},
                    {"code": "跨部门协同", "keywords": ["协同"], "patterns": []},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    qc = sess.call_cli("qual-code", "inputs/interviews.md", "--codebook", "outputs/codebook.json", target="interviews.md", save_json_to="outputs/qual_coding.json")
    return sess.finalize({"source_count": src_out.get("count", 0), "coding_hits": (qc.get("summary") or {}).get("total_hits", 0)})


def _run_sc06(sc: Dict[str, Any], ws: Path) -> Dict[str, Any]:
    from pypdf import PdfWriter
    sess = ReplaySession(sc, ws)
    pdf_path = sess.ws / "inputs" / "blank_scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with pdf_path.open("wb") as fh:
        writer.write(fh)
    sess.snapshot_read_only_inputs()

    # Fault 1 (controlled fault probe): Corrupt project session JSON -> structured error + .bak preserved, no retry loop
    sess_dir = sess.ws / ".humlit" / "projects" / "sc06"
    sess_dir.mkdir(parents=True, exist_ok=True)
    (sess_dir / "session.json").write_text("{corrupt_json_fixture", encoding="utf-8")
    rec = sess.call_cli(
        "library", "--project", "sc06", target="sc06#corrupt",
        allow_error=True, save_json_to="outputs/session_recovery.json",
    )
    bak_files = list(sess_dir.glob("*.bak*"))
    if rec.get("status") != "error" or not bak_files:
        raise RuntimeError("SC-06 corrupt session.json did not return structured error + .bak recovery artifact")

    # Verify clean continuation after corrupt session backup
    sess.call_cli("library", "--list-projects", target="list_projects", save_json_to="outputs/projects_after.json")

    # Fault 2: Blank scanned PDF -> verify chars == 0 and ocr_needed == True
    rd = sess.call_cli("read-paper", "inputs/blank_scan.pdf", target="blank_scan.pdf#read", save_json_to="outputs/blank_read.json")
    qual = sess.call_cli("read-paper", "inputs/blank_scan.pdf", "--quality", target="blank_scan.pdf#quality", save_json_to="outputs/blank_quality.json")
    if rd.get("chars", -1) != 0:
        raise RuntimeError(f"SC-06 expected chars=0 for blank PDF, got {rd.get('chars')}")
    if not (qual.get("pdf_quality") or {}).get("ocr_needed"):
        raise RuntimeError("SC-06 expected pdf_quality.ocr_needed=True for blank PDF")

    # Verify profile-init works cleanly alongside blank PDF
    sess.call_cli("format-check", "--init-profile", "--output", "outputs/sc06_profile.json", target="sc06_profile.json")
    return sess.finalize({
        "bak_count": len(bak_files),
        "blank_chars": rd.get("chars"),
        "corrupt_code": rec.get("code", "SESSION_CORRUPT"),
        "ocr_needed": True,
    })


RUNNERS = {
    "SC-01": _run_sc01,
    "SC-02": _run_sc02,
    "SC-03": _run_sc03,
    "SC-04": _run_sc04,
    "SC-05": _run_sc05,
    "SC-06": _run_sc06,
}


def run_all_scenarios(output_dir: Path, scenarios_path: Path = AGENT_SMOKE_DIR / "scenarios.json") -> Dict[str, Any]:
    doc = json.loads(scenarios_path.read_text(encoding="utf-8"))
    output_dir.mkdir(parents=True, exist_ok=True)
    summaries: List[Dict[str, Any]] = []
    for sc in doc.get("scenarios", []):
        sid = sc["id"]
        runner = RUNNERS[sid]
        summaries.append(runner(sc, output_dir / sid))
    return {"status": "success", "scenarios_run": len(summaries), "output_dir": str(output_dir), "results": summaries}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Layer 3 offline replay for SC-01..SC-06.")
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    if args.output_dir is None:
        tmp = Path(tempfile.mkdtemp(prefix="humlit-agent-smoke-"))
        res = run_all_scenarios(tmp)
    else:
        res = run_all_scenarios(args.output_dir.resolve())
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
