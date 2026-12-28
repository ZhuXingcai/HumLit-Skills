"""Offline 4-way citation conservation audit and local-PDF fidelity evidence scaffold."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

from humlit.core.retractions import check_papers_retractions, normalize_doi

_BIB_HEAD_RE = re.compile(
    r"(?m)^\s*(?:#{1,3}\s*)?(?:参考文献|References|Bibliography|Works\s+Cited)\s*$",
    re.IGNORECASE,
)
_BRACKET_RE = re.compile(r"\[(\d+(?:\s*(?:[,，、]|[-–—~])\s*\d+)*)\]")
_BIB_ENTRY_RE = re.compile(r"(?m)^\s*\[(\d+)\]\s*(.+)$")
_AUTHOR_YEAR_RE = re.compile(
    r"[（(]\s*([A-Z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff\s&.,]{1,36}?)[,，]\s*((?:19|20)\d{2}[a-z]?)\s*[）)]"
)
_DOI_IN_TEXT_RE = re.compile(r"(10\.\d{4,}/[^\s,;)）\]>]+)", re.IGNORECASE)
_MD_FOOTNOTE_DEF_RE = re.compile(r"(?m)^\s*\[\^([^\]]+)\]:\s*(.+)$")
_MD_FOOTNOTE_REF_RE = re.compile(r"\[\^([^\]]+)\](?!:)")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


_TRAILING_SECTION_RE = re.compile(
    r"(?m)^\s*(?:#{1,3}\s*)?(?:附录|致谢|后记|Appendix|Acknowledgements?|Acknowledgments?)\b",
    re.IGNORECASE,
)
_MAX_CITATION_NUM = 1000


def _read_manuscript_and_footnotes(doc_path: Path) -> tuple[str, int]:
    suf = doc_path.suffix.lower()
    if suf == ".docx":
        from docx import Document
        doc = Document(str(doc_path))
        parts = [p.text for p in doc.paragraphs]
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        text = "\n".join(parts)
        fn_count = 0
        try:
            with zipfile.ZipFile(doc_path) as zf:
                if "word/footnotes.xml" in zf.namelist():
                    root = ET.fromstring(zf.read("word/footnotes.xml"))
                    for item in root.iter(f"{_W}footnote"):
                        ntype = (item.get(f"{_W}type") or "").strip()
                        nid = (item.get(f"{_W}id") or "").strip()
                        if ntype in ("separator", "continuationSeparator", "continuationNotice") or nid in ("-1", "0"):
                            continue
                        fn_count += 1
        except Exception:
            pass
        return text, fn_count
    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
        try:
            text = doc_path.read_text(encoding=enc)
            return text, len(_MD_FOOTNOTE_DEF_RE.findall(text))
        except (UnicodeDecodeError, LookupError):
            continue
    text = doc_path.read_text(encoding="utf-8", errors="replace")
    return text, len(_MD_FOOTNOTE_DEF_RE.findall(text))


def _expand_numbers(spec: str, ignored: Optional[List[str]] = None) -> List[int]:
    nums: List[int] = []
    for part in re.split(r"[,，、]\s*", spec.strip()):
        part = part.strip()
        if not part:
            continue
        rm = re.fullmatch(r"(\d+)\s*[-–—~]\s*(\d+)", part)
        if rm:
            a, b = int(rm.group(1)), int(rm.group(2))
            if 1 <= a <= b <= _MAX_CITATION_NUM and (b - a) <= 50:
                nums.extend(range(a, b + 1))
            elif ignored is not None and len(ignored) < 20:
                ignored.append(f"[{part}]")
        elif re.fullmatch(r"\d+", part):
            v = int(part)
            if 1 <= v <= _MAX_CITATION_NUM:
                nums.append(v)
            elif v > _MAX_CITATION_NUM and ignored is not None and len(ignored) < 20:
                ignored.append(f"[{part}]")
    return nums


def _extract_pdf_snippet(pdf_path: Path, sentence: str, *, max_pages: int = 15) -> tuple[Optional[int], str]:
    raw_tokens = re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z]{4,}|\d{4}", sentence)
    tokens: List[str] = []
    for tok in raw_tokens:
        if tok.lower() in ("that", "this", "with", "from", "have", "were", "研究", "表明", "认为", "指出"):
            continue
        if len(tok) > 4 and all("\u4e00" <= ch <= "\u9fff" for ch in tok):
            for step_i in range(0, len(tok) - 1, 2):
                chunk = tok[step_i:step_i + 3]
                if len(chunk) >= 2 and chunk not in tokens:
                    tokens.append(chunk)
        elif tok not in tokens:
            tokens.append(tok)
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(pdf_path))
        best_page = None
        best_score = 0
        best_snippet = ""
        for idx in range(min(len(reader.pages), max_pages)):
            txt = (reader.pages[idx].extract_text() or "").strip()
            if not txt:
                continue
            low = txt.lower()
            hits = [t for t in tokens if t.lower() in low]
            if len(hits) > best_score:
                best_score = len(hits)
                best_page = idx + 1
                anchor = low.find(hits[0].lower())
                start = max(0, anchor - 60)
                best_snippet = txt[start: start + 220].replace("\n", " ").strip()
        return best_page, best_snippet
    except Exception:
        return None, ""


def audit_manuscript_citations(
    doc_path: Path,
    *,
    session_papers: Optional[List[Dict[str, Any]]] = None,
    check_fidelity: bool = False,
    retraction_csv: Optional[Path] = None,
) -> Dict[str, Any]:
    """Offline 4-way citation conservation audit + Retraction Watch check + optional fidelity draft."""
    if not doc_path.is_file():
        return {"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {doc_path}"}

    try:
        full_text, fn_def_count = _read_manuscript_and_footnotes(doc_path)
    except Exception as exc:
        return {"status": "error", "code": "INVALID_MANUSCRIPT", "message": f"文稿读取失败: {exc}"}

    bib_matches = list(_BIB_HEAD_RE.finditer(full_text))
    m_bib = bib_matches[-1] if bib_matches else None
    body = full_text[: m_bib.start()] if m_bib else full_text
    bib_text = full_text[m_bib.end():] if m_bib else ""
    if bib_text:
        m_tail = _TRAILING_SECTION_RE.search(bib_text)
        if m_tail:
            bib_text = bib_text[: m_tail.start()]

    # 1. Numeric citations in body
    appearance: List[int] = []
    seen_nums: set[int] = set()
    ignored_large: List[str] = []
    for m in _BRACKET_RE.finditer(body):
        for n in _expand_numbers(m.group(1), ignored_large):
            if n not in seen_nums:
                seen_nums.add(n)
                appearance.append(n)
    all_cited = sorted(seen_nums)
    gaps = [i for i in range(1, max(all_cited) + 1) if i not in seen_nums] if all_cited else []
    out_of_order = [n for idx, n in enumerate(appearance, 1) if n != idx]

    # 2. Author-year & markdown footnote refs
    ay_hits = [
        f"{m.group(1).strip()}, {m.group(2)}"
        for m in _AUTHOR_YEAR_RE.finditer(body)
    ]
    md_fn_refs = sorted(set(_MD_FOOTNOTE_REF_RE.findall(body)))

    # 3. Bibliography entries
    bib_entries = {int(m.group(1)): m.group(2).strip() for m in _BIB_ENTRY_RE.finditer(bib_text)}
    bib_nums = sorted(bib_entries.keys())
    bib_set = set(bib_nums)
    cited_missing_in_bib = sorted(seen_nums - bib_set) if bib_set else (all_cited if m_bib else [])
    bib_uncited_in_body = sorted(bib_set - seen_nums)

    # 4. Session conservation & retraction check (covers both numbered and author-year bibliographies)
    papers = list(session_papers or [])
    session_overflow = [n for n in all_cited if papers and n > len(papers)]
    local_pdf_count = sum(1 for p in papers if p.get("local_pdf") and Path(str(p["local_pdf"])).is_file())

    retraction_candidates: List[Dict[str, Any]] = list(papers)
    seen_cand_dois = {normalize_doi(p.get("doi")) for p in papers if normalize_doi(p.get("doi"))}
    for num, entry_text in bib_entries.items():
        dm = _DOI_IN_TEXT_RE.search(entry_text)
        if dm:
            nd = normalize_doi(dm.group(1))
            if nd and nd not in seen_cand_dois:
                seen_cand_dois.add(nd)
                retraction_candidates.append({"doi": nd, "title": entry_text[:100], "bib_num": num})
    if bib_text:
        for line in bib_text.splitlines():
            dm = _DOI_IN_TEXT_RE.search(line)
            if dm:
                nd = normalize_doi(dm.group(1))
                if nd and nd not in seen_cand_dois:
                    seen_cand_dois.add(nd)
                    retraction_candidates.append({"doi": nd, "title": line.strip()[:100]})
    retractions = check_papers_retractions(retraction_candidates, csv_path=retraction_csv)

    # 5. Optional fidelity scaffold against local PDFs
    fidelity_draft: List[Dict[str, Any]] = []
    if check_fidelity and papers:
        sentences = re.split(r"(?<=[。！？.!?\n])", body)
        for sent in sentences:
            s = sent.strip()
            if not s:
                continue
            nums_here: List[int] = []
            for m in _BRACKET_RE.finditer(s):
                nums_here.extend(_expand_numbers(m.group(1)))
            for n in dict.fromkeys(nums_here):
                if 1 <= n <= len(papers):
                    p = papers[n - 1]
                    pdf_raw = str(p.get("local_pdf") or "").strip()
                    matched_page, snippet = (None, "")
                    if pdf_raw and Path(pdf_raw).is_file():
                        matched_page, snippet = _extract_pdf_snippet(Path(pdf_raw), s)
                    fidelity_draft.append({
                        "citation_num": n,
                        "body_sentence": s[:240],
                        "paper_title": str(p.get("title") or "")[:120],
                        "local_pdf": pdf_raw or None,
                        "matched_page": matched_page,
                        "pdf_snippet": snippet,
                        "verification_status": "needs_human_or_agent_review",
                    })

    is_conserved = not (gaps or cited_missing_in_bib or bib_uncited_in_body or retractions["retracted_hits"])
    out: Dict[str, Any] = {
        "status": "success",
        "file": str(doc_path),
        "mode": "offline_audit",
        "numeric_citations": {
            "count": len(all_cited),
            "first_appearance_order": appearance,
            "all_cited_numbers": all_cited,
            "ignored_large_brackets": ignored_large,
        },
        "author_year_citations": list(dict.fromkeys(ay_hits))[:50],
        "footnotes": {"definitions_count": fn_def_count, "markdown_refs_count": len(md_fn_refs)},
        "bibliography": {
            "has_section": bool(m_bib),
            "numbered_count": len(bib_nums),
            "session_papers_count": len(papers),
            "session_local_pdf_count": local_pdf_count,
            "session_overflow_numbers": session_overflow,
        },
        "conservation": {
            "is_conserved": is_conserved,
            "gaps": gaps,
            "out_of_order": out_of_order,
            "cited_missing_in_bib": cited_missing_in_bib,
            "bib_uncited_in_body": bib_uncited_in_body,
        },
        "retractions": retractions,
        "boundary_note": "确定性离线引文守恒与核查底稿；语义忠实度与最终引文准确性须由研究者/Agent 对照原文复核。",
    }
    if check_fidelity:
        out["fidelity_draft"] = fidelity_draft
    return out
