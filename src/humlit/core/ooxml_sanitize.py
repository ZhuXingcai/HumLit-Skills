"""Non-destructive OOXML blind-review sanitization with Zero-Leak post-verification."""

from __future__ import annotations

import os
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from lxml import etree

from humlit.core.ooxml_audit import CP_NS, DC_NS, EP_NS, PIC_NS, W_NS, WP_NS, scan_docx_blind_leaks

R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_SAFE_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)

_DROP_EXACT = {"docProps/custom.xml", "word/people.xml"}
_DROP_PATTERNS = (
    re.compile(r"^docProps/thumbnail\."),
    re.compile(r"^word/comments.*\.xml$"),
    re.compile(r"^word/_rels/comments.*\.rels$"),
)
_REMOVE_TAGS = {
    f"{{{W_NS}}}commentRangeStart",
    f"{{{W_NS}}}commentRangeEnd",
    f"{{{W_NS}}}commentReference",
    f"{{{W_NS}}}del",
    f"{{{W_NS}}}moveFrom",
    f"{{{W_NS}}}rPrChange",
    f"{{{W_NS}}}pPrChange",
    f"{{{W_NS}}}tblPrChange",
    f"{{{W_NS}}}trPrChange",
    f"{{{W_NS}}}tcPrChange",
    f"{{{W_NS}}}sectPrChange",
}
_UNWRAP_TAGS = {f"{{{W_NS}}}ins", f"{{{W_NS}}}moveTo"}
_HYPERLINK_TAG = f"{{{W_NS}}}hyperlink"
_LOCAL_PATH_RE = re.compile(r"(?:[A-Za-z]:\\Users\\|/Users/|/home/)[^\s<>\"']{2,}")


def _should_drop(name: str) -> bool:
    if name in _DROP_EXACT:
        return True
    return any(p.search(name) for p in _DROP_PATTERNS)


def _serialize_xml(root: etree._Element) -> bytes:
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def _clean_core_xml(raw: bytes) -> bytes:
    root = etree.fromstring(raw, parser=_SAFE_PARSER)
    for ns, tag in (
        (DC_NS, "creator"),
        (CP_NS, "lastModifiedBy"),
        (DC_NS, "subject"),
        (DC_NS, "description"),
        (CP_NS, "keywords"),
        (CP_NS, "category"),
        (CP_NS, "contentStatus"),
    ):
        node = root.find(f"{{{ns}}}{tag}")
        if node is not None:
            node.text = ""
    rev = root.find(f"{{{CP_NS}}}revision")
    if rev is not None:
        rev.text = "1"
    return _serialize_xml(root)


def _clean_app_xml(raw: bytes) -> bytes:
    root = etree.fromstring(raw, parser=_SAFE_PARSER)
    for tag in ("Company", "Manager", "HyperlinkBase"):
        node = root.find(f"{{{EP_NS}}}{tag}")
        if node is not None:
            node.text = ""
    tpl = root.find(f"{{{EP_NS}}}Template")
    if tpl is not None:
        tpl.text = "Normal.dotm"
    tt = root.find(f"{{{EP_NS}}}TotalTime")
    if tt is not None:
        tt.text = "0"
    return _serialize_xml(root)


def _clean_settings_xml(raw: bytes) -> bytes:
    root = etree.fromstring(raw, parser=_SAFE_PARSER)
    for child in list(root):
        local = etree.QName(child).localname if isinstance(child.tag, str) else ""
        if local in ("rsids", "trackRevisions", "attachedTemplate"):
            root.remove(child)
    return _serialize_xml(root)


def _clean_rels_xml(raw: bytes) -> tuple[bytes, Set[str]]:
    root = etree.fromstring(raw, parser=_SAFE_PARSER)
    dropped_ids: Set[str] = set()
    for rel in list(root):
        target_raw = rel.get("Target") or ""
        target = target_raw.lower()
        tmode = (rel.get("TargetMode") or "").lower()
        remove = False
        if any(tok in target for tok in ("custom.xml", "thumbnail.", "people.xml", "comments")):
            remove = True
        elif tmode == "external" and ("mailto:" in target or _LOCAL_PATH_RE.search(target_raw)):
            remove = True
        if remove:
            rid = (rel.get("Id") or "").strip()
            if rid:
                dropped_ids.add(rid)
            root.remove(rel)
    return _serialize_xml(root), dropped_ids


def _clean_content_types(raw: bytes) -> bytes:
    root = etree.fromstring(raw, parser=_SAFE_PARSER)
    for child in list(root):
        part = (child.get("PartName") or "").lower()
        if any(tok in part for tok in ("custom.xml", "thumbnail.", "people.xml", "comments")):
            root.remove(child)
    return _serialize_xml(root)


def _clean_story_element(
    parent: etree._Element,
    img_counter: List[int],
    dropped_rids: Set[str],
) -> None:
    i = 0
    children = list(parent)
    while i < len(children):
        child = children[i]
        tag = child.tag
        if not isinstance(tag, str):
            i += 1
            continue
        if tag in _REMOVE_TAGS:
            parent.remove(child)
            children.pop(i)
            continue
        should_unwrap = tag in _UNWRAP_TAGS or (
            tag == _HYPERLINK_TAG
            and dropped_rids
            and (child.get(f"{{{R_NS}}}id") or "").strip() in dropped_rids
        )
        if should_unwrap:
            idx = parent.index(child)
            grand_list = list(child)
            parent.remove(child)
            for offset, grand in enumerate(grand_list):
                parent.insert(idx + offset, grand)
            children = list(parent)
            i = idx
            continue
        for attr in list(child.attrib):
            local = attr.split("}", 1)[-1]
            if local.startswith("rsid"):
                del child.attrib[attr]
        if tag in (f"{{{WP_NS}}}docPr", f"{{{PIC_NS}}}cNvPr"):
            img_counter[0] += 1
            generic = f"image_{img_counter[0]:03d}"
            child.set("name", generic)
            for attr in ("descr", "title"):
                if attr in child.attrib:
                    child.set(attr, "")
        _clean_story_element(child, img_counter, dropped_rids)
        i += 1


def _clean_story_xml(raw: bytes, img_counter: List[int], dropped_rids: Optional[Set[str]] = None) -> bytes:
    root = etree.fromstring(raw, parser=_SAFE_PARSER)
    _clean_story_element(root, img_counter, dropped_rids or set())
    for t_node in root.iter(f"{{{W_NS}}}t"):
        if t_node.text and _LOCAL_PATH_RE.search(t_node.text):
            t_node.text = _LOCAL_PATH_RE.sub("[PATH_REMOVED]", t_node.text)
    return _serialize_xml(root)


def _owner_part_for_rels(rels_name: str) -> Optional[str]:
    if rels_name.startswith("word/_rels/") and rels_name.endswith(".rels"):
        return "word/" + rels_name[len("word/_rels/"):-len(".rels")]
    return None


def sanitize_docx_for_blind_review(input_path: Path, output_path: Path) -> Dict[str, Any]:
    """Produce a sanitized copy of input_path and run Zero-Leak post-verification."""
    if not input_path.is_file():
        return {"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {input_path}"}
    if input_path.resolve() == output_path.resolve():
        return {"status": "error", "code": "SAME_INPUT_OUTPUT", "message": "盲审脱敏禁止原地覆盖原稿，请指定新输出路径"}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    actions: List[str] = []
    img_counter = [0]
    cleaned_rels: Dict[str, bytes] = {}
    dropped_rids_by_part: Dict[str, Set[str]] = {}
    tmp_path: Optional[Path] = None

    try:
        with zipfile.ZipFile(input_path, "r") as zin:
            infos = zin.infolist()
            # Pass 1: clean .rels first to collect dropped relationship IDs.
            for info in infos:
                name = info.filename
                if _should_drop(name) or not name.endswith(".rels"):
                    continue
                cleaned_data, dropped_ids = _clean_rels_xml(zin.read(name))
                cleaned_rels[name] = cleaned_data
                owner = _owner_part_for_rels(name)
                if owner and dropped_ids:
                    dropped_rids_by_part.setdefault(owner, set()).update(dropped_ids)

            fd, tmp_name = tempfile.mkstemp(prefix=".sanitize_", suffix=".docx", dir=str(output_path.parent))
            os.close(fd)
            tmp_path = Path(tmp_name)

            # Pass 2: emit clean archive with fresh ZipInfo metadata (strips timestamps/comments/flag_bits).
            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                for info in infos:
                    name = info.filename
                    if _should_drop(name):
                        actions.append(f"dropped:{name}")
                        continue
                    data = cleaned_rels[name] if name in cleaned_rels else zin.read(name)
                    if name == "docProps/core.xml":
                        data = _clean_core_xml(data)
                        actions.append("cleared:docProps/core.xml")
                    elif name == "docProps/app.xml":
                        data = _clean_app_xml(data)
                        actions.append("cleared:docProps/app.xml")
                    elif name == "word/settings.xml":
                        data = _clean_settings_xml(data)
                        actions.append("cleaned:word/settings.xml")
                    elif name == "[Content_Types].xml":
                        data = _clean_content_types(data)
                    elif name.startswith("word/") and name.endswith(".xml") and (
                        name == "word/document.xml"
                        or name.startswith(("word/header", "word/footer", "word/footnotes", "word/endnotes"))
                    ):
                        data = _clean_story_xml(data, img_counter, dropped_rids_by_part.get(name))
                        actions.append(f"sanitized:{name}")
                    fresh = zipfile.ZipInfo(filename=name)
                    fresh.compress_type = zipfile.ZIP_DEFLATED
                    zout.writestr(fresh, data)

        os.replace(tmp_path, output_path)
        tmp_path = None
    except (zipfile.BadZipFile, etree.XMLSyntaxError, OSError, KeyError) as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return {"status": "error", "code": "INVALID_DOCX", "message": f"DOCX 读取或脱敏失败: {exc}"}

    remaining = scan_docx_blind_leaks(output_path)
    return {
        "status": "success",
        "input": str(input_path),
        "output": str(output_path),
        "sanitized_actions": actions,
        "remaining_leaks": remaining,
        "zero_leak_passed": len(remaining) == 0,
    }
