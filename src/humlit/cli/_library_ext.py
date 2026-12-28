"""Extended Record System v2 sub-modes for the `library` CLI command (zero new top-level commands)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from humlit.cli._common import _output, _session_file, _session_project
from humlit.core.ledger import (
    add_deprecated_term,
    canonical_paper_id,
    infer_evidence_level,
    load_ssot,
    load_stale,
    read_session_envelope,
    record_action,
    resolve_stale_mark,
    set_ssot_parameter,
    utc_now_iso,
    write_session_envelope,
)
from humlit.core.ledger_views import build_lod0_head, inspect_pdf_text_quality


def _parse_targets(raw: str, papers: List[Dict[str, Any]]) -> List[str]:
    pids: List[str] = []
    for tok in str(raw or "").split(","):
        tok = tok.strip()
        if not tok:
            continue
        if "-" in tok and all(part.strip().isdigit() for part in tok.split("-", 1)):
            lo_s, hi_s = tok.split("-", 1)
            for idx in range(int(lo_s) - 1, min(int(hi_s), len(papers))):
                if 0 <= idx < len(papers):
                    pids.append(canonical_paper_id(papers[idx]))
        elif tok.isdigit():
            idx = int(tok) - 1
            if 0 <= idx < len(papers):
                pids.append(canonical_paper_id(papers[idx]))
        else:
            pids.append(tok)
    return list(dict.fromkeys(pids))


def handle_library_extended(args) -> bool:
    """Handle Record System v2 flags on `library`. Returns True if handled."""
    project = _session_project(args)

    if getattr(args, "head", False):
        _output(build_lod0_head(project))
        return True

    if getattr(args, "set_intent", None) is not None:
        sf = _session_file(project)
        env = read_session_envelope(sf, project)
        env["intent"] = {
            "last_goal": str(args.set_intent).strip()[:120],
            "next_focus": str(getattr(args, "next_focus", "") or "").strip()[:120],
            "updated_at": utc_now_iso(),
        }
        record_action(env, "library --set-intent", env["intent"]["last_goal"][:80])
        write_session_envelope(sf, env)
        _output({"status": "success", "project": project or "default", "intent": env["intent"]})
        return True

    if getattr(args, "screen", None):
        target_status = getattr(args, "status", None) or "included"
        if target_status not in ("inbox", "included", "excluded"):
            _output({"status": "error", "code": "INVALID_STATUS", "message": f"非法状态: {target_status}"})
            return True
        sf = _session_file(project)
        env = read_session_envelope(sf, project)
        pids = _parse_targets(args.screen, env["papers"])
        if not pids:
            _output({"status": "error", "code": "INVALID_INDICES", "message": "未匹配到可筛选文献"})
            return True
        paper_meta = dict(env.get("paper_meta") or {})
        reason = str(getattr(args, "reason", "") or "").strip()[:200]
        for pid in pids:
            pm = dict(paper_meta.get(pid) or {})
            pm["screen_status"] = target_status
            if reason:
                pm["screen_reason"] = reason
            pm["screened_at"] = utc_now_iso()
            paper_meta[pid] = pm
        env["paper_meta"] = paper_meta
        record_action(env, "library --screen", f"{len(pids)} 篇标记为 {target_status}")
        write_session_envelope(sf, env)
        _output({"status": "success", "project": project or "default", "screened": len(pids), "screen_status": target_status, "paper_ids": pids})
        return True

    if getattr(args, "add_root", None):
        root_path = Path(args.add_root).expanduser()
        if not root_path.is_dir():
            _output({"status": "error", "code": "DIR_NOT_FOUND", "message": f"目录不存在: {args.add_root}"})
            return True
        sf = _session_file(project)
        env = read_session_envelope(sf, project)
        roots = [r for r in (env.get("local_roots") or []) if isinstance(r, dict)]
        label = str(getattr(args, "label", "") or root_path.name)[:64]
        root_id = "".join(c.lower() if c.isalnum() else "_" for c in label).strip("_")[:24] or f"root_{len(roots)+1}"
        entry = {
            "root_id": root_id,
            "label": label,
            "path": str(root_path.resolve()),
            "glob": "**/*.pdf",
            "enabled": True,
            "last_indexed_at": None,
            "stats": {"pdf_files": 0, "linked_papers": 0, "unlinked_files": 0, "ocr_needed_files": 0},
        }
        roots = [r for r in roots if r.get("path") != entry["path"]]
        roots.append(entry)
        env["local_roots"] = roots
        record_action(env, "library --add-root", f"登记本地 PDF 目录 {root_id}")
        write_session_envelope(sf, env)
        _output({"status": "success", "project": project or "default", "root_id": root_id, "roots_count": len(roots)})
        return True

    if getattr(args, "scan_local", False):
        sf = _session_file(project)
        env = read_session_envelope(sf, project)
        roots = [r for r in (env.get("local_roots") or []) if isinstance(r, dict) and r.get("enabled", True)]
        if not roots:
            _output({"status": "warning", "code": "NO_LOCAL_ROOTS", "message": "尚未登记本地 PDF 目录，请先执行 library --add-root <path>"})
            return True
        paper_meta = dict(env.get("paper_meta") or {})
        by_pdf = {str(Path(p["local_pdf"]).resolve()): canonical_paper_id(p) for p in env["papers"] if p.get("local_pdf")}
        totals = {"pdf_files": 0, "linked_papers": 0, "unlinked_files": 0, "ocr_needed_files": 0}
        for r in roots:
            rpath = Path(r["path"])
            pdfs = sorted(rpath.glob(r.get("glob") or "**/*.pdf")) if rpath.is_dir() else []
            linked = unlinked = ocr_cnt = 0
            for pdf in pdfs:
                resolved = str(pdf.resolve())
                q = inspect_pdf_text_quality(pdf, max_pages=5)
                if q["ocr_needed"]:
                    ocr_cnt += 1
                pid = by_pdf.get(resolved)
                if pid:
                    linked += 1
                    pm = dict(paper_meta.get(pid) or {})
                    pm["evidence_level"] = "fulltext"
                    pm["ocr_needed"] = q["ocr_needed"]
                    pm["extractability_tier"] = q["extractability_tier"]
                    paper_meta[pid] = pm
                else:
                    unlinked += 1
            r["last_indexed_at"] = utc_now_iso()
            r["stats"] = {"pdf_files": len(pdfs), "linked_papers": linked, "unlinked_files": unlinked, "ocr_needed_files": ocr_cnt}
            totals["pdf_files"] += len(pdfs)
            totals["linked_papers"] += linked
            totals["unlinked_files"] += unlinked
            totals["ocr_needed_files"] += ocr_cnt
        env["paper_meta"] = paper_meta
        record_action(env, "library --scan-local", f"扫描 {len(roots)} 目录 {totals['pdf_files']} PDF")
        write_session_envelope(sf, env)
        _output({"status": "success", "project": project or "default", "roots": len(roots), **totals})
        return True

    if getattr(args, "ssot_set", None):
        raw = str(args.ssot_set)
        if "=" not in raw:
            _output({"status": "error", "code": "INVALID_SSOT_FORMAT", "message": "请使用 KEY=VALUE 格式"})
            return True
        k, v = raw.split("=", 1)
        res = set_ssot_parameter(project, k.strip(), v.strip())
        _output({"status": "success", "project": project or "default", "key": k.strip(), "value": v.strip(), "stale_mark_created": res["stale_mark_created"]})
        return True

    if getattr(args, "deprecate", None):
        ssot = add_deprecated_term(project, str(args.deprecate).strip(), str(getattr(args, "replace_with", "") or "").strip())
        _output({"status": "success", "project": project or "default", "deprecated_terms": ssot["deprecated_terms"]})
        return True

    if getattr(args, "ssot_show", False):
        _output({"status": "success", "project": project or "default", **load_ssot(project)})
        return True

    if getattr(args, "stale", False):
        stale = load_stale(project)
        open_marks = [m for m in stale["marks"] if m.get("status") == "open"]
        _output({"status": "success", "project": project or "default", "open_count": len(open_marks), "marks": stale["marks"]})
        return True

    if getattr(args, "resolve_stale", None):
        mark = resolve_stale_mark(project, str(args.resolve_stale).strip(), str(getattr(args, "note", "") or "").strip())
        if mark is None:
            _output({"status": "error", "code": "STALE_MARK_NOT_FOUND", "message": f"未找到标记: {args.resolve_stale}"})
            return True
        _output({"status": "success", "project": project or "default", "resolved": mark})
        return True

    if getattr(args, "conflicts", False):
        env = read_session_envelope(_session_file(project), project)
        pm_map = env.get("paper_meta") or {}
        hits = []
        for p in env["papers"]:
            pid = canonical_paper_id(p)
            c = (pm_map.get(pid) or {}).get("metadata_conflicts") or []
            if c:
                hits.append({"paper_id": pid, "title": p.get("title", ""), "conflicts": c})
        _output({"status": "success", "project": project or "default", "count": len(hits), "conflicts": hits})
        return True

    return False
