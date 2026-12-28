"""OOXML native Word comment threads, dynamic citation field protection, and blind-review leak scanning."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
W15_NS = "http://schemas.microsoft.com/office/word/2012/wordml"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
EP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_W = f"{{{W_NS}}}"
_W14 = f"{{{W14_NS}}}"
_W15 = f"{{{W15_NS}}}"

_PROTECTED_FIELD_RE = re.compile(
    r"(?:ADDIN\s+(?:ZOTERO_|EN\.|NE\.|NoteExpress|CSL_CITATION)|\b(?:TOC|REF|PAGEREF|SEQ|CITATION|BIBLIOGRAPHY)\b)",
    re.IGNORECASE,
)
_LOCAL_PATH_RE = re.compile(r"(?:[A-Za-z]:\\Users\\|/Users/|/home/)[^\s<>\"']{2,}")
_SUSPICIOUS_IMAGE_RE = re.compile(r"(签名|签字|校徽|公章|印章|signature|logo|author)", re.IGNORECASE)


def _para_text(el: ET.Element) -> str:
    return "".join((node.text or "") for node in el.iter(f"{_W}t"))


def _extract_comment_anchors(archive: zipfile.ZipFile) -> Dict[str, Dict[str, str]]:
    """Map comment ID -> {anchor_paragraph: '[Pn]', anchor_quote: '...'} across nested/multi-para ranges."""
    if "word/document.xml" not in archive.namelist():
        return {}
    root = ET.fromstring(archive.read("word/document.xml"))
    anchors: Dict[str, Dict[str, str]] = {}
    quote_parts: Dict[str, List[str]] = {}
    active: set[str] = set()
    p_idx = 0

    for para in root.iter(f"{_W}p"):
        p_idx += 1
        label = f"[P{p_idx}]"
        para_full = _para_text(para)
        for node in para.iter():
            tag = node.tag
            if tag == f"{_W}commentRangeStart":
                cid = (node.get(f"{_W}id") or "").strip()
                if cid:
                    active.add(cid)
                    anchors.setdefault(cid, {"anchor_paragraph": label, "anchor_quote": ""})
                    quote_parts.setdefault(cid, [])
            elif tag == f"{_W}commentRangeEnd":
                cid = (node.get(f"{_W}id") or "").strip()
                active.discard(cid)
            elif tag == f"{_W}commentReference":
                cid = (node.get(f"{_W}id") or "").strip()
                if cid and cid not in anchors:
                    anchors[cid] = {"anchor_paragraph": label, "anchor_quote": para_full[:160]}
            elif tag == f"{_W}t" and active and node.text:
                for cid in active:
                    quote_parts.setdefault(cid, []).append(node.text)

    for cid, parts in quote_parts.items():
        if cid in anchors:
            anchors[cid]["anchor_quote"] = "".join(parts).strip()[:240]
    return anchors


def extract_docx_comments(filepath: Path) -> Dict[str, Any]:
    """Extract native Word comments with w15 reply threads, done status, and body anchors."""
    if not filepath.is_file():
        return {"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {filepath}"}
    with zipfile.ZipFile(filepath) as archive:
        names = set(archive.namelist())
        if "word/comments.xml" not in names:
            return {
                "status": "success",
                "file": str(filepath),
                "comment_count": 0,
                "thread_count": 0,
                "unresolved_count": 0,
                "threads": [],
                "flat_comments": [],
            }
        anchors = _extract_comment_anchors(archive)
        ext_map: Dict[str, Dict[str, Any]] = {}
        if "word/commentsExtended.xml" in names:
            ext_root = ET.fromstring(archive.read("word/commentsExtended.xml"))
            for ce in ext_root.iter(f"{_W15}commentEx"):
                pid = (ce.get(f"{_W15}paraId") or "").strip()
                if pid:
                    done_raw = (ce.get(f"{_W15}done") or "").strip().lower()
                    ext_map[pid] = {
                        "parent_para_id": (ce.get(f"{_W15}paraIdParent") or "").strip(),
                        "done": done_raw in ("1", "true"),
                    }

        c_root = ET.fromstring(archive.read("word/comments.xml"))
        flat: List[Dict[str, Any]] = []
        by_para_id: Dict[str, Dict[str, Any]] = {}
        for item in c_root.iter(f"{_W}comment"):
            cid = (item.get(f"{_W}id") or "").strip()
            paras = list(item.findall(f"{_W}p"))
            text = "\n".join(_para_text(p) for p in paras).strip()
            last_para_id = (paras[-1].get(f"{_W14}paraId") or "").strip() if paras else ""
            ext_info = ext_map.get(last_para_id, {})
            anchor = anchors.get(cid, {"anchor_paragraph": "", "anchor_quote": ""})
            rec: Dict[str, Any] = {
                "id": cid,
                "author": item.get(f"{_W}author") or "",
                "initials": item.get(f"{_W}initials") or "",
                "date": item.get(f"{_W}date") or "",
                "text": text,
                "para_id": last_para_id,
                "parent_para_id": ext_info.get("parent_para_id", ""),
                "done": bool(ext_info.get("done", False)),
                "anchor_paragraph": anchor["anchor_paragraph"],
                "anchor_quote": anchor["anchor_quote"],
            }
            flat.append(rec)
            if last_para_id:
                by_para_id[last_para_id] = rec

    roots: Dict[str, Dict[str, Any]] = {}
    root_order: List[str] = []
    for rec in flat:
        ppid = rec["parent_para_id"]
        if not ppid or ppid not in by_para_id:
            roots[rec["id"]] = {**rec, "replies": [], "resolved": rec["done"]}
            root_order.append(rec["id"])
    for rec in flat:
        ppid = rec["parent_para_id"]
        if ppid and ppid in by_para_id:
            cur = by_para_id[ppid]
            seen = {rec["para_id"]}
            while cur["parent_para_id"] and cur["parent_para_id"] in by_para_id and cur["parent_para_id"] not in seen:
                seen.add(cur["parent_para_id"])
                cur = by_para_id[cur["parent_para_id"]]
            if cur["id"] in roots:
                roots[cur["id"]]["replies"].append(rec)
                if rec["done"]:
                    roots[cur["id"]]["resolved"] = True

    threads = [roots[rid] for rid in root_order]
    unresolved = sum(1 for t in threads if not t["resolved"])
    return {
        "status": "success",
        "file": str(filepath),
        "comment_count": len(flat),
        "thread_count": len(threads),
        "unresolved_count": unresolved,
        "threads": threads,
        "flat_comments": flat,
    }


def _classify_field_plugin(instr: str) -> str:
    upper = instr.upper()
    if "ZOTERO_" in upper:
        return "zotero"
    if "EN." in upper:
        return "endnote"
    if "NE." in upper or "NOTEEXPRESS" in upper:
        return "noteexpress"
    if "CSL_CITATION" in upper:
        return "csl"
    return "word_field"


def paragraph_has_protected_field(paragraph, find_text: str) -> Optional[Dict[str, Any]]:
    """Return protected field info if find_text overlaps a dynamic citation/structural field."""
    if not find_text:
        return None
    p_el = getattr(paragraph, "_p", None)
    if p_el is None:
        return None
    depth = 0
    stack_instr: List[List[str]] = []
    stack_phase: List[str] = []
    segments: List[tuple[str, Optional[Dict[str, Any]]]] = []

    for child in list(p_el):
        tag = child.tag
        if tag == f"{_W}fldSimple":
            instr = child.get(f"{_W}instr") or ""
            txt = _para_text(child)
            info = {"plugin": _classify_field_plugin(instr), "instr_preview": instr.strip()[:80]} if _PROTECTED_FIELD_RE.search(instr) else None
            if txt:
                segments.append((txt, info))
            continue
        if tag != f"{_W}r":
            continue
        for sub in list(child):
            if sub.tag == f"{_W}fldChar":
                ftype = sub.get(f"{_W}fldCharType")
                if ftype == "begin":
                    depth += 1
                    stack_instr.append([])
                    stack_phase.append("instr")
                elif ftype == "separate" and stack_phase:
                    stack_phase[-1] = "result"
                elif ftype == "end" and depth > 0:
                    depth -= 1
                    stack_instr.pop()
                    stack_phase.pop()
            elif sub.tag == f"{_W}instrText" and stack_instr and sub.text:
                stack_instr[-1].append(sub.text)
            elif sub.tag == f"{_W}t" and sub.text:
                info = None
                if depth > 0 and stack_instr:
                    joined = "".join(stack_instr[-1])
                    if _PROTECTED_FIELD_RE.search(joined):
                        info = {"plugin": _classify_field_plugin(joined), "instr_preview": joined.strip()[:80]}
                segments.append((sub.text, info))

    full = "".join(t for t, _ in segments)
    pos = full.find(find_text)
    if pos < 0:
        return None
    end = pos + len(find_text)
    cursor = 0
    for txt, info in segments:
        seg_end = cursor + len(txt)
        if info is not None and not (seg_end <= pos or cursor >= end):
            return info
        cursor = seg_end
    return None


def scan_docx_blind_leaks(filepath: Path) -> List[Dict[str, Any]]:
    """Read-only OOXML scan for blind-review metadata, comments, revisions, paths, and image names."""
    leaks: List[Dict[str, Any]] = []
    if not filepath.is_file():
        return leaks
    with zipfile.ZipFile(filepath) as archive:
        names = set(archive.namelist())
        if "docProps/core.xml" in names:
            root = ET.fromstring(archive.read("docProps/core.xml"))
            for ns, tag, label in (
                (DC_NS, "creator", "author"),
                (CP_NS, "lastModifiedBy", "last_modified_by"),
                (DC_NS, "subject", "subject"),
                (DC_NS, "description", "description"),
                (CP_NS, "keywords", "keywords"),
                (CP_NS, "category", "category"),
            ):
                node = root.find(f"{{{ns}}}{tag}")
                val = (node.text or "").strip() if node is not None else ""
                if val:
                    leaks.append({"type": "ooxml_core_metadata", "severity": "error", "part": "docProps/core.xml", "detail": f"core.xml 含非空 {label}", "excerpt": val[:80]})
        if "docProps/app.xml" in names:
            root = ET.fromstring(archive.read("docProps/app.xml"))
            for tag in ("Company", "Manager", "HyperlinkBase"):
                node = root.find(f"{{{EP_NS}}}{tag}")
                val = (node.text or "").strip() if node is not None else ""
                if val:
                    leaks.append({"type": "ooxml_app_metadata", "severity": "error", "part": "docProps/app.xml", "detail": f"app.xml 含非空 {tag}", "excerpt": val[:80]})
            tpl = root.find(f"{{{EP_NS}}}Template")
            tpl_val = (tpl.text or "").strip() if tpl is not None else ""
            if tpl_val and tpl_val.lower() not in ("normal.dotm", "normal.dot", "normal"):
                leaks.append({"type": "ooxml_app_template", "severity": "warning", "part": "docProps/app.xml", "detail": "app.xml 含自定义模板名", "excerpt": tpl_val[:80]})
        if "docProps/custom.xml" in names:
            leaks.append({"type": "ooxml_custom_props", "severity": "warning", "part": "docProps/custom.xml", "detail": "存在 custom.xml 自定义属性部件", "excerpt": ""})
        for n in sorted(names):
            if n.startswith("docProps/thumbnail."):
                leaks.append({"type": "ooxml_thumbnail", "severity": "warning", "part": n, "detail": "存在首页缩略图（可能含未脱敏封面）", "excerpt": ""})
            elif n == "word/people.xml":
                leaks.append({"type": "ooxml_people", "severity": "error", "part": n, "detail": "存在 word/people.xml 协作者身份记录", "excerpt": ""})
            elif re.match(r"^word/comments.*\.xml$", n):
                leaks.append({"type": "ooxml_comments", "severity": "error", "part": n, "detail": "存在残留 Word 批注部件", "excerpt": ""})
            elif n.endswith((".xml", ".rels")):
                raw = archive.read(n).decode("utf-8", errors="ignore")
                pm = _LOCAL_PATH_RE.search(raw)
                if pm:
                    leaks.append({"type": "local_path_leak", "severity": "error", "part": n, "detail": "XML/关系文件泄露本机绝对路径", "excerpt": pm.group(0)[:100]})
                if n.endswith(".rels") and "mailto:" in raw.lower():
                    leaks.append({"type": "mailto_leak", "severity": "error", "part": n, "detail": "外部关系含 mailto: 邮箱链接", "excerpt": ""})
                if n.startswith("word/") and not n.startswith("word/comments"):
                    if f"<w:del " in raw or f"<w:ins " in raw:
                        leaks.append({"type": "tracked_changes", "severity": "error", "part": n, "detail": "存在未接受的修订标记 (<w:ins>/<w:del>)", "excerpt": ""})
                    if n == "word/document.xml" or n.startswith(("word/header", "word/footer")):
                        try:
                            root = ET.fromstring(raw)
                            for attr_el in list(root.iter(f"{{{WP_NS}}}docPr")) + list(root.iter(f"{{{PIC_NS}}}cNvPr")):
                                label = " ".join(attr_el.get(k) or "" for k in ("name", "descr", "title")).strip()
                                if label and _SUSPICIOUS_IMAGE_RE.search(label):
                                    leaks.append({"type": "image_alt_leak", "severity": "warning", "part": n, "detail": "图片名称或替代文本含敏感词", "excerpt": label[:80]})
                        except ET.ParseError:
                            pass
    return leaks


def check_text_against_ssot(text: str, project: Optional[str] = None) -> Dict[str, Any]:
    """Check manuscript text against project ssot.json deprecated_terms and open stale marks."""
    from humlit.core.ledger import load_ssot, load_stale

    ssot = load_ssot(project)
    stale = load_stale(project)
    open_stale = sum(1 for m in stale["marks"] if m.get("status") == "open")
    matches: List[Dict[str, Any]] = []
    total_hits = 0
    for entry in ssot.get("deprecated_terms") or []:
        term = str(entry.get("term") or "").strip()
        if not term:
            continue
        count = text.count(term)
        if count > 0:
            total_hits += count
            idx = text.find(term)
            excerpt = text[max(0, idx - 20): idx + len(term) + 20].replace("\n", " ")
            matches.append({
                "term": term,
                "replace_with": entry.get("replace_with", ""),
                "count": count,
                "excerpt": excerpt,
            })
    return {
        "deprecated_term_hits": total_hits,
        "matches": matches,
        "open_stale_marks": open_stale,
    }
