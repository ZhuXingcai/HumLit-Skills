"""LOD 0 HEAD snapshot builder and PDF text-layer diagnostics."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from humlit.core.ledger import (
    LEDGER_SCHEMA_VERSION,
    canonical_paper_id,
    infer_evidence_level,
    load_ssot,
    load_stale,
    project_ledger_dir,
    read_session_envelope,
    runs_dir,
)
from humlit.core.paths import state_dir


def _is_garbled_char(ch: str) -> bool:
    code = ord(ch)
    if ch == "\ufffd":
        return True
    if 0xE000 <= code <= 0xF8FF:  # Private Use Area
        return True
    if code < 32 and ch not in ("\n", "\r", "\t"):
        return True
    return False


def inspect_pdf_text_quality(filepath: Path, *, max_pages: int = 20) -> Dict[str, Any]:
    """Inspect PDF extractability without relying on external OCR binaries."""
    if not filepath.is_file():
        return {
            "text_layer_ratio": 0.0,
            "garbled_ratio": 0.0,
            "sampled_pages": 0,
            "total_pages": 0,
            "total_chars": 0,
            "extractability_tier": "scan_or_garbled",
            "ocr_needed": True,
        }
    from pypdf import PdfReader

    reader = PdfReader(str(filepath))
    total_pages = len(reader.pages)
    if total_pages == 0:
        return {
            "text_layer_ratio": 0.0,
            "garbled_ratio": 0.0,
            "sampled_pages": 0,
            "total_pages": 0,
            "total_chars": 0,
            "extractability_tier": "scan_or_garbled",
            "ocr_needed": True,
        }
    sampled = min(total_pages, max(1, max_pages))
    pages_with_text = 0
    total_chars = 0
    garbled_chars = 0
    for idx in range(sampled):
        try:
            text = reader.pages[idx].extract_text() or ""
        except Exception:
            text = ""
        stripped = text.strip()
        if len(stripped) >= 20:
            pages_with_text += 1
        total_chars += len(stripped)
        garbled_chars += sum(1 for ch in stripped if _is_garbled_char(ch))

    text_layer_ratio = round(pages_with_text / sampled, 4)
    garbled_ratio = round(garbled_chars / total_chars, 4) if total_chars > 0 else 0.0
    ocr_needed = text_layer_ratio < 0.15 or garbled_ratio > 0.20
    if ocr_needed:
        tier = "scan_or_garbled"
    elif text_layer_ratio >= 0.70 and garbled_ratio <= 0.05:
        tier = "high"
    else:
        tier = "partial"
    return {
        "text_layer_ratio": text_layer_ratio,
        "garbled_ratio": garbled_ratio,
        "sampled_pages": sampled,
        "total_pages": total_pages,
        "total_chars": total_chars,
        "extractability_tier": tier,
        "ocr_needed": ocr_needed,
    }


def _retryable_run_ids(project: Optional[str]) -> List[str]:
    rdir = runs_dir(project)
    if not rdir.is_dir():
        return []
    import json
    ids: List[str] = []
    for fp in sorted(rdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if data.get("status") == "resolved":
            continue
        if int(data.get("retryable_failed", 0) or 0) > 0:
            ids.append(str(data.get("run_id") or fp.stem))
            if len(ids) >= 3:
                break
    return ids


def _cnki_session_health() -> tuple[bool, Optional[float]]:
    cookies = state_dir() / "cookies.json"
    if not cookies.is_file():
        return False, None
    try:
        age_hours = max(0.0, (time.time() - cookies.stat().st_mtime) / 3600.0)
        return age_hours < 24.0, round(age_hours, 1)
    except OSError:
        return False, None


def build_lod0_head(project: Optional[str] = None) -> Dict[str, Any]:
    """Build compact LOD 0 HEAD snapshot (<=1500 bytes JSON, <=220 char digest)."""
    sf = project_ledger_dir(project) / "session.json"
    env = read_session_envelope(sf, project)
    papers = env["papers"]
    paper_meta = env.get("paper_meta") or {}

    funnel = {"total": len(papers), "inbox": 0, "included": 0, "excluded": 0}
    evidence = {"fulltext": 0, "abstract": 0, "metadata_only": 0, "ocr_needed": 0, "metadata_conflicts": 0}
    for p in papers:
        pid = canonical_paper_id(p)
        pm = paper_meta.get(pid) or {}
        st = pm.get("screen_status", "inbox")
        if st not in ("inbox", "included", "excluded"):
            st = "inbox"
        funnel[st] += 1
        lvl = pm.get("evidence_level") or infer_evidence_level(p)
        if lvl not in ("fulltext", "abstract", "metadata_only"):
            lvl = "metadata_only"
        evidence[lvl] += 1
        if pm.get("ocr_needed"):
            evidence["ocr_needed"] += 1
        if pm.get("metadata_conflicts"):
            evidence["metadata_conflicts"] += 1

    roots = env.get("local_roots") or []
    roots_summary = {
        "roots": len(roots),
        "pdf_files": sum(int((r.get("stats") or {}).get("pdf_files", 0)) for r in roots if isinstance(r, dict)),
        "unlinked_files": sum(int((r.get("stats") or {}).get("unlinked_files", 0)) for r in roots if isinstance(r, dict)),
    }
    ssot = load_ssot(project)
    stale = load_stale(project)
    open_stale = sum(1 for m in stale["marks"] if m.get("status") == "open")
    retryable = _retryable_run_ids(project)
    cnki_ready, cnki_age = _cnki_session_health()

    recent = [
        {
            "ts": str(a.get("ts", ""))[:16],
            "cmd": str(a.get("cmd", ""))[:32],
            "summary": str(a.get("summary", ""))[:80],
        }
        for a in (env.get("recent_actions") or [])[-3:]
    ]
    recent.reverse()

    intent = env.get("intent")
    if isinstance(intent, dict):
        intent = {
            "last_goal": str(intent.get("last_goal", ""))[:120],
            "next_focus": str(intent.get("next_focus", ""))[:120],
        }
    else:
        intent = None

    parts = [
        f"课题共 {funnel['total']} 篇（纳入 {funnel['included']} / 待筛 {funnel['inbox']} / 剔除 {funnel['excluded']}）",
        f"全文 {evidence['fulltext']} 篇",
    ]
    if open_stale:
        parts.append(f"{open_stale} 条 SSOT 待复核")
    if retryable:
        parts.append(f"{len(retryable)} 个可续跑任务")
    if evidence["ocr_needed"]:
        parts.append(f"{evidence['ocr_needed']} 份疑似扫描 PDF")
    if cnki_ready and cnki_age is not None:
        parts.append(f"知网会话有效（{cnki_age}h 前）")
    digest = "；".join(parts)[:219] + "。"

    result: Dict[str, Any] = {
        "status": "success",
        "lod": 0,
        "schema_version": LEDGER_SCHEMA_VERSION,
        "project": env.get("project") or (project or "default"),
        "updated_at": env.get("updated_at"),
        "intent": intent,
        "funnel": funnel,
        "evidence": evidence,
        "local_roots": roots_summary,
        "ssot": {
            "parameters": len(ssot["parameters"]),
            "deprecated_terms": len(ssot["deprecated_terms"]),
            "artifacts": len(ssot["artifacts"]),
        },
        "health": {
            "open_stale_marks": open_stale,
            "retryable_runs": retryable,
            "cnki_session_ready": cnki_ready,
            "cnki_session_age_hours": cnki_age,
        },
        "recent_actions": recent,
        "digest": digest,
    }
    import json
    while len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > 1500 and result["recent_actions"]:
        result["recent_actions"] = result["recent_actions"][:-1]
    if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > 1500 and isinstance(result.get("intent"), dict):
        result["intent"] = {
            "last_goal": result["intent"].get("last_goal", "")[:60],
            "next_focus": result["intent"].get("next_focus", "")[:60],
        }
    if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > 1500:
        result["digest"] = result["digest"][:119] + "。"
    return result
