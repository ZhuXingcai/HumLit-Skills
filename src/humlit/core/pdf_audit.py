"""Cross-platform rendered PDF audit using pdfplumber and pypdf."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

_TOC_ENTRY_RE = re.compile(r"^(.{2,60}?)\s*(?:\.{2,}|…+|·{2,}|\s{3,})\s*(\d{1,4})\s*$")
_HEADING_RE = re.compile(r"^(?:第[一二三四五六七八九十\d]+章|\d+\.\d+(?:\.\d+)?\s+|[一二三四五六七八九十]+、|Chapter\s+\d+)")


def _extract_pdf_metadata_and_annots(pdf_path: Path, issues: List[Dict[str, Any]]) -> tuple[int, Optional[Dict[str, Any]]]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return 0, {"status": "error", "code": "PDF_ENCRYPTED", "message": f"PDF 已加密，无法审计: {pdf_path}"}
        meta = reader.metadata or {}
        total_pages = len(reader.pages)
    except Exception as exc:
        return 0, {"status": "error", "code": "INVALID_PDF", "message": f"PDF 读取失败: {exc}"}

    for key in ("/Author", "/Subject", "/Keywords"):
        val = str(meta.get(key) or "").strip()
        if val:
            issues.append({
                "code": "PDF_METADATA_LEAK",
                "severity": "error",
                "page": 0,
                "detail": f"PDF Info 含非空 {key.lstrip('/')}",
                "excerpt": val[:80],
            })
    for p_idx, page in enumerate(reader.pages, 1):
        annots = page.get("/Annots") or []
        try:
            annot_list = list(annots.get_object()) if hasattr(annots, "get_object") else list(annots)
        except Exception:
            annot_list = []
        for ref in annot_list:
            try:
                obj = ref.get_object()
                subtype = str(obj.get("/Subtype") or "")
            except Exception:
                continue
            if subtype and subtype != "/Link":
                issues.append({
                    "code": "PDF_ANNOTATION_LEAK",
                    "severity": "warning",
                    "page": p_idx,
                    "detail": f"PDF 第 {p_idx} 页存在非超链接批注 {subtype}",
                    "excerpt": subtype,
                })
    return total_pages, None


def _body_lines(page) -> List[str]:
    text = page.extract_text() or ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Ignore pure page numbers at top/bottom edge
    filtered = [ln for ln in lines if not re.fullmatch(r"[-—·\s]*\d{1,4}[-—·\s]*", ln)]
    return filtered


def audit_rendered_pdf(pdf_path: Path, *, max_pages: int = 200) -> Dict[str, Any]:
    """Audit rendered PDF for sparse orphan pages, TOC drift, margin overflow, heading orphans, and blind leaks."""
    if not pdf_path.is_file():
        return {"status": "error", "code": "FILE_NOT_FOUND", "message": f"PDF 文件不存在: {pdf_path}"}

    import pdfplumber

    issues: List[Dict[str, Any]] = []
    total_pages, meta_err = _extract_pdf_metadata_and_annots(pdf_path, issues)
    if meta_err is not None:
        return meta_err
    pages_audited = min(total_pages, max_pages)

    toc_entries: List[tuple[str, int]] = []
    toc_pages: set[int] = set()
    page_texts: List[str] = []
    page_lines: List[List[str]] = []
    page_sizes: List[tuple[int, int]] = []
    blank_pages = 0

    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            for p_idx in range(pages_audited):
                page = pdf.pages[p_idx]
                p_num = p_idx + 1
                w, h = float(page.width), float(page.height)
                page_sizes.append((round(w), round(h)))

                lines = _body_lines(page)
                if not lines:
                    blank_pages += 1
                joined = "\n".join(lines)
                page_texts.append(joined)
                page_lines.append(lines)

                # Detect TOC pages (restricted to front matter <= 15 pages)
                if p_num <= 15:
                    is_toc = bool(re.search(r"目\s*录|Contents", joined, re.IGNORECASE))
                    matched_toc_here = []
                    for ln in lines:
                        m = _TOC_ENTRY_RE.match(ln)
                        if m:
                            matched_toc_here.append((m.group(1).strip(), int(m.group(2))))
                    if is_toc or len(matched_toc_here) >= 2:
                        toc_pages.add(p_num)
                        toc_entries.extend(matched_toc_here)

                # Sparse orphan page check (exclude cover page 1 and TOC pages)
                if p_num > 1 and p_num not in toc_pages and 1 <= len(lines) <= 4:
                    issues.append({
                        "code": "SPARSE_ORPHAN_PAGE",
                        "severity": "warning",
                        "page": p_num,
                        "detail": f"第 {p_num} 页仅 {len(lines)} 行正文，疑似稀疏孤页",
                        "excerpt": " / ".join(lines)[:80],
                    })

                # Trailing heading orphan check
                if len(lines) >= 2 and p_num not in toc_pages:
                    last_ln = lines[-1]
                    if _HEADING_RE.match(last_ln) and len(last_ln) <= 45:
                        issues.append({
                            "code": "ORPHAN_HEADING",
                            "severity": "warning",
                            "page": p_num,
                            "detail": f"第 {p_num} 页末行疑似孤行标题（keepNext 可能失效）",
                            "excerpt": last_ln,
                        })

                # Margin overflow check
                try:
                    words = page.extract_words() or []
                except Exception:
                    words = []
                for wd in words:
                    x0, x1 = float(wd.get("x0", 25)), float(wd.get("x1", w - 25))
                    if x0 < 20 or x1 > w - 20:
                        issues.append({
                            "code": "MARGIN_OVERFLOW",
                            "severity": "warning",
                            "page": p_num,
                            "detail": f"第 {p_num} 页元素越出安全边距（x0={x0:.1f}, x1={x1:.1f}, width={w:.1f}）",
                            "excerpt": str(wd.get("text", ""))[:40],
                        })
                        break
                try:
                    page.flush_cache()
                except Exception:
                    pass
    except Exception as exc:
        return {"status": "error", "code": "INVALID_PDF", "message": f"PDF 渲染层解析失败: {exc}"}

    if pages_audited > 0 and blank_pages / pages_audited >= 0.70:
        issues.append({
            "code": "PDF_NO_TEXT_LAYER",
            "severity": "warning",
            "page": 0,
            "detail": f"已审计 {pages_audited} 页中有 {blank_pages} 页无文本层，疑似扫描件或空白页",
            "excerpt": "",
        })

    # Uniform page-size check
    if len(set(page_sizes)) > 1:
        issues.append({
            "code": "PAGE_SIZE_MISMATCH",
            "severity": "warning",
            "page": 0,
            "detail": f"检测到不一致页面尺寸: {sorted(set(page_sizes))}",
            "excerpt": "",
        })

    # TOC-to-body page reconciliation with inferred front-matter offset
    if toc_entries:
        observed_pairs: List[tuple[str, int, int]] = []
        for title, toc_p in toc_entries:
            norm_t = "".join(title.split())
            found_p = None
            # Prefer exact standalone heading lines over body prose mentions.
            if norm_t:
                for p_idx, lines in enumerate(page_lines):
                    p_num = p_idx + 1
                    if p_num in toc_pages:
                        continue
                    if any("".join(ln.split()) == norm_t for ln in lines):
                        found_p = p_num
                        break
            if found_p is None and norm_t:
                for p_idx, txt in enumerate(page_texts):
                    p_num = p_idx + 1
                    if p_num in toc_pages:
                        continue
                    if norm_t in "".join(txt.split()):
                        found_p = p_num
                        break
            if found_p is not None:
                observed_pairs.append((title, toc_p, found_p))
        if observed_pairs:
            offsets = Counter(actual - toc_p for _, toc_p, actual in observed_pairs)
            dominant_offset = offsets.most_common(1)[0][0]
            for title, toc_p, actual in observed_pairs:
                expected_actual = toc_p + dominant_offset
                if actual != expected_actual:
                    issues.append({
                        "code": "TOC_PAGE_MISMATCH",
                        "severity": "error",
                        "page": actual,
                        "detail": f"目录项“{title}”标页 {toc_p}（按偏移 {dominant_offset:+d} 应在第 {expected_actual} 页），实际在第 {actual} 页",
                        "excerpt": title,
                    })

    by_code = dict(Counter(i["code"] for i in issues))
    return {
        "status": "success",
        "file": str(pdf_path),
        "total_pages": total_pages,
        "pages_audited": pages_audited,
        "truncated": total_pages > pages_audited,
        "toc_entries_checked": len(toc_entries),
        "issues": issues,
        "summary": {"total_issues": len(issues), "by_code": by_code},
        "render_fidelity_note": "基于 PDF 文本/坐标层的跨平台确定性审计，不替代最终目视校对。",
    }
