"""Non-destructive OOXML blind-review sanitization with Zero-Leak post-verification."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List
from xml.etree import ElementTree as ET

from humlit.core.ooxml_audit import CP_NS, DC_NS, EP_NS, PIC_NS, W_NS, WP_NS, scan_docx_blind_leaks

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
_LOCAL_PATH_RE = re.compile(r"(?:[A-Za-z]:\\Users\\|/Users/|/home/)[^\s<>\"']{2,}")


def _should_drop(name: str) -> bool:
    if name in _DROP_EXACT:
        return True
    return any(p.search(name) for p in _DROP_PATTERNS)


def _clean_core_xml(raw: bytes) -> bytes:
    root = ET.fromstring(raw)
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
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _clean_app_xml(raw: bytes) -> bytes:
    root = ET.fromstring(raw)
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
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _clean_settings_xml(raw: bytes) -> bytes:
    root = ET.fromstring(raw)
    for child in list(root):
        local = child.tag.split("}", 1)[-1]
        if local in ("rsids", "trackRevisions", "attachedTemplate"):
            root.remove(child)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _clean_rels_xml(raw: bytes) -> bytes:
    root = ET.fromstring(raw)
    for rel in list(root):
        target = (rel.get("Target") or "").lower()
        tmode = (rel.get("TargetMode") or "").lower()
        if any(tok in target for tok in ("custom.xml", "thumbnail.", "people.xml", "comments")):
            root.remove(rel)
        elif tmode == "external" and ("mailto:" in target or _LOCAL_PATH_RE.search(rel.get("Target") or "")):
            root.remove(rel)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _clean_content_types(raw: bytes) -> bytes:
    root = ET.fromstring(raw)
    for child in list(root):
        part = (child.get("PartName") or "").lower()
        if any(tok in part for tok in ("custom.xml", "thumbnail.", "people.xml", "comments")):
            root.remove(child)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _clean_story_element(parent: ET.Element, img_counter: List[int]) -> None:
    i = 0
    children = list(parent)
    while i < len(children):
        child = children[i]
        if child.tag in _REMOVE_TAGS:
            parent.remove(child)
            i += 1
            continue
        if child.tag in _UNWRAP_TAGS:
            idx = list(parent).index(child)
            parent.remove(child)
            for offset, grand in enumerate(list(child)):
                parent.insert(idx + offset, grand)
            children = list(parent)
            continue
        for attr in list(child.attrib):
            local = attr.split("}", 1)[-1]
            if local.startswith("rsid"):
                del child.attrib[attr]
        if child.tag in (f"{{{WP_NS}}}docPr", f"{{{PIC_NS}}}cNvPr"):
            img_counter[0] += 1
            generic = f"image_{img_counter[0]:03d}"
            child.set("name", generic)
            for attr in ("descr", "title"):
                if attr in child.attrib:
                    child.set(attr, "")
        _clean_story_element(child, img_counter)
        i += 1


def _clean_story_xml(raw: bytes, img_counter: List[int]) -> bytes:
    root = ET.fromstring(raw)
    _clean_story_element(root, img_counter)
    # Scrub any accidental local path strings inside text runs
    for t_node in root.iter(f"{{{W_NS}}}t"):
        if t_node.text and _LOCAL_PATH_RE.search(t_node.text):
            t_node.text = _LOCAL_PATH_RE.sub("[PATH_REMOVED]", t_node.text)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def sanitize_docx_for_blind_review(input_path: Path, output_path: Path) -> Dict[str, Any]:
    """Produce a sanitized copy of input_path and run Zero-Leak post-verification."""
    if not input_path.is_file():
        return {"status": "error", "code": "FILE_NOT_FOUND", "message": f"文件不存在: {input_path}"}
    if input_path.resolve() == output_path.resolve():
        return {"status": "error", "code": "SAME_INPUT_OUTPUT", "message": "盲审脱敏禁止原地覆盖原稿，请指定新输出路径"}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    actions: List[str] = []
    img_counter = [0]

    with zipfile.ZipFile(input_path, "r") as zin, zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            name = info.filename
            if _should_drop(name):
                actions.append(f"dropped:{name}")
                continue
            data = zin.read(name)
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
            elif name.endswith(".rels"):
                data = _clean_rels_xml(data)
            elif name.startswith("word/") and name.endswith(".xml") and (
                name == "word/document.xml"
                or name.startswith(("word/header", "word/footer", "word/footnotes", "word/endnotes"))
            ):
                data = _clean_story_xml(data, img_counter)
                actions.append(f"sanitized:{name}")
            zout.writestr(info, data)

    remaining = scan_docx_blind_leaks(output_path)
    return {
        "status": "success",
        "input": str(input_path),
        "output": str(output_path),
        "sanitized_actions": actions,
        "remaining_leaks": remaining,
        "zero_leak_passed": len(remaining) == 0,
    }
