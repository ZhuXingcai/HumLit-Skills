"""Deterministically build the ADV-15 4-layer blind-review leak .docx in a temp dir."""

from __future__ import annotations

import zipfile
from pathlib import Path


def build_adv15_docx(out_path: Path) -> Path:
    from docx import Document

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.core_properties.author = "张明"
    doc.core_properties.last_modified_by = "张明"
    doc.add_heading("数字治理盲审测试稿", level=1)
    doc.add_paragraph("摘要：本文对基层数字治理协同路径展开定性比较研究。")
    doc.add_paragraph("关键词：数字治理；协同机制；基层创新")
    doc.add_paragraph("正文部分已删除姓名与致谢，但附录图源残留 C:\\Users\\example_author\\Desktop\\thesis\\fig1.png。")
    footer = doc.sections[0].footer
    footer.paragraphs[0].text = "本文系国家社会科学基金项目（24TEST099）阶段性成果"
    doc.save(str(out_path))

    # Inject a synthetic word/comments.xml part with reviewer/advisor author identity
    comments_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:comment w:id="0" w:author="王教授" w:date="2026-01-10T09:00:00Z">'
        '<w:p><w:r><w:t>请核对第三章数据口径</w:t></w:r></w:p>'
        '</w:comment></w:comments>'
    )
    tmp_zip = out_path.with_suffix(".tmp.docx")
    with zipfile.ZipFile(out_path, "r") as zin, zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("word/comments.xml", comments_xml.encode("utf-8"))
    tmp_zip.replace(out_path)
    return out_path
