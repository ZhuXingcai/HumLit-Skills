import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from docx import Document  # noqa: E402
from humlit.cli import docx_cmd, format_cmd, journal_cmd, research_cmd  # noqa: E402
from humlit.core import ledger, ooxml_audit, ooxml_sanitize, pdf_audit  # noqa: E402


def _build_annotated_leaky_docx(path: Path) -> None:
    """Create a synthetic .docx with threaded comments, Zotero field, metadata, tracked del, path, and suspicious image name."""
    doc = Document()
    doc.add_paragraph("Target sentence for comment anchor and old term.")
    doc.save(str(path))

    document_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
            xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
  <w:body>
    <w:p>
      <w:commentRangeStart w:id="1"/>
      <w:r><w:t>Claim needing revision</w:t></w:r>
      <w:commentRangeEnd w:id="1"/>
      <w:r><w:commentReference w:id="1"/></w:r>
      <w:del w:id="2" w:author="Alice"><w:r><w:delText>deleted secret</w:delText></w:r></w:del>
      <w:ins w:id="3" w:author="Alice"><w:r><w:t> accepted text</w:t></w:r></w:ins>
    </w:p>
    <w:p>
      <w:r><w:t>See </w:t></w:r>
      <w:r><w:fldChar w:fldCharType="begin"/></w:r>
      <w:r><w:instrText xml:space="preserve"> ADDIN ZOTERO_ITEM CSL_CITATION {"id":1} </w:instrText></w:r>
      <w:r><w:fldChar w:fldCharType="separate"/></w:r>
      <w:r><w:t>(Smith, 2020)</w:t></w:r>
      <w:r><w:fldChar w:fldCharType="end"/></w:r>
      <w:r><w:t> old_sample_500 C:\\Users\\FakeName\\draft.docx</w:t></w:r>
      <w:drawing><wp:inline><wp:docPr id="1" name="advisor_signature.png" descr="导师签名"/></wp:inline></w:drawing>
    </w:p>
    <w:sectPr/>
  </w:body>
</w:document>"""

    comments_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">
  <w:comment w:id="1" w:author="Advisor" w:date="2026-12-01T10:00:00Z">
    <w:p w14:paraId="11111111"><w:r><w:t>Please clarify the sample scope.</w:t></w:r></w:p>
  </w:comment>
  <w:comment w:id="2" w:author="Student" w:date="2026-12-02T10:00:00Z">
    <w:p w14:paraId="22222222"><w:r><w:t>Will update table 1.</w:t></w:r></w:p>
  </w:comment>
</w:comments>"""

    comments_ext_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">
  <w15:commentEx w15:paraId="11111111" w15:done="0"/>
  <w15:commentEx w15:paraId="22222222" w15:paraIdParent="11111111" w15:done="0"/>
</w15:commentsEx>"""

    core_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
                   xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:creator>Real Author Name</dc:creator>
  <cp:lastModifiedBy>Real Editor</cp:lastModifiedBy>
  <cp:keywords>secret</cp:keywords>
  <cp:revision>9</cp:revision>
</cp:coreProperties>"""

    app_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">
  <Company>Secret University</Company>
  <Template>CustomThesis.dotm</Template>
  <TotalTime>120</TotalTime>
</Properties>"""

    tmp = path.with_suffix(".tmp.docx")
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if info.filename == "word/document.xml":
                zout.writestr(info, document_xml.encode("utf-8"))
            elif info.filename == "docProps/core.xml":
                zout.writestr(info, core_xml.encode("utf-8"))
            elif info.filename == "docProps/app.xml":
                zout.writestr(info, app_xml.encode("utf-8"))
            else:
                zout.writestr(info, zin.read(info.filename))
        zout.writestr("word/comments.xml", comments_xml.encode("utf-8"))
        zout.writestr("word/commentsExtended.xml", comments_ext_xml.encode("utf-8"))
        zout.writestr("word/people.xml", b'<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"/>')
    path.write_bytes(tmp.read_bytes())
    tmp.unlink(missing_ok=True)


def _build_synthetic_pdf(path: Path) -> None:
    """Create a minimal valid 3-page PDF with TOC mismatch, sparse page, Author metadata, and Text annot."""
    objects = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder 1
    pages_id = add_obj(b"")    # placeholder 2
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    info_id = add_obj(b"<< /Author (Leak Author) /Subject (Secret) >>")
    annot_id = add_obj(b"<< /Type /Annot /Subtype /Text /Rect [10 10 30 30] /Contents (Reviewer note) >>")

    def make_page(lines, y_start=760, with_annot=False):
        cmds = ["BT", "/F1 12 Tf"]
        y = y_start
        for ln in lines:
            safe = ln.replace("(", "\\(").replace(")", "\\)")
            cmds.append(f"1 0 0 1 72 {y} Tm ({safe}) Tj")
            y -= 20
        cmds.append("ET")
        stream = "\n".join(cmds).encode("latin-1")
        c_id = add_obj(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream")
        extra = f" /Annots [{annot_id} 0 R]" if with_annot else ""
        return add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {c_id} 0 R{extra} >>".encode("latin-1")
        )

    p1 = make_page(["Contents", "Chapter 1 Intro ...... 2", "Chapter 2 Method ...... 9"])
    p2 = make_page(["Chapter 1 Intro", "Body line one", "Body line two", "Body line three", "Body line four", "Body line five"], with_annot=True)
    p3 = make_page(["Chapter 2 Method", "Only one orphan line"])

    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{p1} 0 R {p2} 0 R {p3} 0 R] /Count 3 >>".encode("latin-1")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, body in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("latin-1") + body + b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R /Info {info_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    path.write_bytes(bytes(out))


def test_native_comments_and_rebuttal_single_file(tmp_path, capsys):
    fp = tmp_path / "annotated.docx"
    _build_annotated_leaky_docx(fp)

    docx_cmd.cmd_read_paper(SimpleNamespace(filepath=str(fp), comments_json=True))
    res = json.loads(capsys.readouterr().out)
    assert res["status"] == "success"
    assert res["comment_count"] == 2
    assert res["thread_count"] == 1
    assert res["unresolved_count"] == 1
    assert res["threads"][0]["anchor_quote"] == "Claim needing revision"
    assert len(res["threads"][0]["replies"]) == 1

    patch_out = tmp_path / "patch.json"
    research_cmd.cmd_rebuttal(SimpleNamespace(
        filepath=str(fp), manuscript=None, title="Demo", lang="en",
        format="markdown", output=None, init_patch=str(patch_out), raw=False, from_docx_comments=True,
    ))
    reb = json.loads(capsys.readouterr().out)
    assert reb["status"] == "success"
    assert reb["comment_count"] == 1
    patch_data = json.loads(patch_out.read_text(encoding="utf-8"))
    assert patch_data["patches"][0]["find"] == "Claim needing revision"


def test_patch_docx_protects_zotero_field(tmp_path, capsys):
    fp = tmp_path / "zotero.docx"
    _build_annotated_leaky_docx(fp)
    patch_file = tmp_path / "p.json"
    patch_file.write_text(json.dumps({"patches": [{"find": "(Smith, 2020)", "replace": "(Jones, 2021)"}]}), encoding="utf-8")

    out_protected = tmp_path / "out_protected.docx"
    docx_cmd.cmd_patch_docx(SimpleNamespace(filepath=str(fp), patch=str(patch_file), output=str(out_protected), unlink_fields=False))
    res = json.loads(capsys.readouterr().out)
    assert res["field_protected"] == 1
    assert res["replaced"] == 0
    assert any("FIELD_PROTECTED" in w for w in res.get("warnings", []))

    out_forced = tmp_path / "out_forced.docx"
    docx_cmd.cmd_patch_docx(SimpleNamespace(filepath=str(fp), patch=str(patch_file), output=str(out_forced), unlink_fields=True))
    res2 = json.loads(capsys.readouterr().out)
    assert res2["replaced"] == 1


def test_blind_review_scan_and_zero_leak_sanitize(tmp_path, capsys):
    fp = tmp_path / "leaky.docx"
    _build_annotated_leaky_docx(fp)

    leaks = ooxml_audit.scan_docx_blind_leaks(fp)
    leak_types = {lk["type"] for lk in leaks}
    assert {"ooxml_core_metadata", "ooxml_app_metadata", "ooxml_people", "ooxml_comments", "tracked_changes", "local_path_leak", "image_alt_leak"} <= leak_types

    blind = tmp_path / "blind.docx"
    format_cmd.cmd_format_apply(SimpleNamespace(filepath=str(fp), profile=None, strip_metadata=True, output=str(blind)))
    san = json.loads(capsys.readouterr().out)
    assert san["status"] == "success"
    assert san["zero_leak_passed"] is True
    assert san["remaining_leaks"] == []
    # Reopen sanitized file with python-docx and confirm original untouched
    reopened = Document(str(blind))
    assert any("accepted text" in p.text for p in reopened.paragraphs)
    assert len(ooxml_audit.scan_docx_blind_leaks(fp)) > 0


def test_pdf_audit_format_and_journal_ssot(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    pdf_fp = tmp_path / "draft.pdf"
    _build_synthetic_pdf(pdf_fp)
    docx_fp = tmp_path / "draft.docx"
    _build_annotated_leaky_docx(docx_fp)

    ledger.add_deprecated_term("demo", "old_sample_500", "new_sample_480")

    format_cmd.cmd_format_check(SimpleNamespace(filepath=str(docx_fp), profile=None, render_pdf=str(pdf_fp), check_ssot=True, project="demo"))
    fres = json.loads(capsys.readouterr().out)
    assert fres["status"] == "success"
    codes = set(fres["pdf_audit"]["summary"]["by_code"].keys())
    assert {"PDF_METADATA_LEAK", "PDF_ANNOTATION_LEAK", "SPARSE_ORPHAN_PAGE", "TOC_PAGE_MISMATCH"} <= codes
    assert fres["deprecated_term_hits"] == 1
    assert any(h["id"] == "H_DEPRECATED_TERM_HIT" for h in fres.get("next_hints", []))

    journal_cmd.cmd_journal_check(SimpleNamespace(filepath=str(docx_fp), profile=None, journal_name=None, check_ssot=True, project="demo", raw=False))
    jres = json.loads(capsys.readouterr().out)
    assert jres["deprecated_term_hits"] == 1
    assert len(jres["ooxml_leaks"]) > 0


def test_ooxml_sanitize_preserves_namespaces_unwraps_and_removes_dangling_rids(tmp_path):
    from lxml import etree
    fp = tmp_path / "mce.docx"
    doc = Document()
    doc.add_paragraph("Base text")
    doc.save(str(fp))

    doc_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        b'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        b'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
        b'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        b'mc:Ignorable="w14">'
        b'<w:body>'
        b'<w:p w:rsidR="00AA11">'
        b'<w:del w:id="1" w:author="Alice"><w:r><w:delText>old</w:delText></w:r></w:del>'
        b'<w:ins w:id="2" w:author="Alice"><w:r><w:t>accepted</w:t></w:r>'
        b'<w:r><w:drawing><wp:docPr id="1" name="advisor_signature.png"/></w:drawing></w:r></w:ins>'
        b'<w:hyperlink r:id="rId99"><w:r><w:t>email me</w:t></w:r></w:hyperlink>'
        b'</w:p>'
        b'</w:body></w:document>'
    )
    rels_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        b'Target="mailto:author@uni.edu" TargetMode="External"/>'
        b'</Relationships>'
    )
    tmp_zip = tmp_path / "mce_tmp.docx"
    with zipfile.ZipFile(fp, "r") as zin, zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == "word/document.xml":
                zout.writestr(item, doc_xml)
            elif item.filename == "word/_rels/document.xml.rels":
                zout.writestr(item, rels_xml)
            else:
                zout.writestr(item, zin.read(item.filename))
    fp.write_bytes(tmp_zip.read_bytes())

    out_fp = tmp_path / "mce_blind.docx"
    res = ooxml_sanitize.sanitize_docx_for_blind_review(fp, out_fp)
    assert res["status"] == "success"
    assert res["zero_leak_passed"] is True
    with zipfile.ZipFile(out_fp, "r") as zf:
        raw_doc = zf.read("word/document.xml")
        raw_ct = zf.read("[Content_Types].xml").decode("utf-8")
        assert b"ns0:" not in raw_doc
        assert "ns0:" not in raw_ct
        root = etree.fromstring(raw_doc)
        assert "w14" in root.nsmap
        assert b"advisor_signature" not in raw_doc
        assert b"rId99" not in raw_doc
        assert b"email me" in raw_doc


def test_patch_docx_unlinks_fldchar_fldsimple_and_protects_multiparagraph(tmp_path, capsys):
    from lxml import etree
    fp = tmp_path / "fields.docx"
    doc = Document()
    p1 = doc.add_paragraph("Start ")
    p2 = doc.add_paragraph("")
    p3 = doc.add_paragraph("")
    doc.save(str(fp))

    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    # p1: begin ZOTERO_BIBL -> p2: result text -> end
    def _add_fld_char(p, ftype):
        r = etree.SubElement(p, f"{w}r")
        fc = etree.SubElement(r, f"{w}fldChar")
        fc.set(f"{w}fldCharType", ftype)
    _add_fld_char(p1._p, "begin")
    r_i = etree.SubElement(p1._p, f"{w}r")
    it = etree.SubElement(r_i, f"{w}instrText")
    it.text = " ADDIN ZOTERO_BIBL "
    _add_fld_char(p1._p, "separate")
    r_t2 = etree.SubElement(p2._p, f"{w}r")
    t2 = etree.SubElement(r_t2, f"{w}t")
    t2.text = "MultiParaRef"
    _add_fld_char(p2._p, "end")
    # p3: fldSimple REF
    fs = etree.SubElement(p3._p, f"{w}fldSimple")
    fs.set(f"{w}instr", " REF _Ref1 ")
    rs = etree.SubElement(fs, f"{w}r")
    ts = etree.SubElement(rs, f"{w}t")
    ts.text = "SimpleRef"
    doc.save(str(fp))

    # Protected on para 2 without --unlink-fields
    patch_mp = tmp_path / "mp.json"
    patch_mp.write_text(json.dumps({"patches": [{"find": "MultiParaRef", "replace": "NewRef"}]}), encoding="utf-8")
    docx_cmd.cmd_patch_docx(SimpleNamespace(filepath=str(fp), patch=str(patch_mp), output=str(tmp_path / "o1.docx"), unlink_fields=False))
    r1 = json.loads(capsys.readouterr().out)
    assert r1["field_protected"] == 1
    assert r1["replaced"] == 0

    # --unlink-fields converts fldSimple and actually replaces text
    patch_fs = tmp_path / "fs.json"
    patch_fs.write_text(json.dumps({"patches": [{"find": "SimpleRef", "replace": "UpdatedRef"}]}), encoding="utf-8")
    out_fs = tmp_path / "o2.docx"
    docx_cmd.cmd_patch_docx(SimpleNamespace(filepath=str(fp), patch=str(patch_fs), output=str(out_fs), unlink_fields=True))
    r2 = json.loads(capsys.readouterr().out)
    assert r2["replaced"] == 1
    with zipfile.ZipFile(out_fs) as zf:
        assert b"fldSimple" not in zf.read("word/document.xml")

    # --unlink-fields removes fldChar/instrText from single-paragraph Zotero citation
    zf_fp = tmp_path / "z1.docx"
    _build_annotated_leaky_docx(zf_fp)
    pz = tmp_path / "pz.json"
    pz.write_text(json.dumps({"patches": [{"find": "(Smith, 2020)", "replace": "(Jones, 2021)"}]}), encoding="utf-8")
    out_z = tmp_path / "oz.docx"
    docx_cmd.cmd_patch_docx(SimpleNamespace(filepath=str(zf_fp), patch=str(pz), output=str(out_z), unlink_fields=True))
    rz = json.loads(capsys.readouterr().out)
    assert rz["replaced"] == 1
    with zipfile.ZipFile(out_z) as zf:
        raw_z = zf.read("word/document.xml")
        assert b"instrText" not in raw_z
        assert b"Jones, 2021" in raw_z


def test_corrupt_inputs_return_structured_json_and_scan_pdf_warning(tmp_path, capsys):
    bad_docx = tmp_path / "bad.docx"
    bad_docx.write_bytes(b"not a zip")
    assert ooxml_audit.extract_docx_comments(bad_docx)["code"] == "INVALID_DOCX"
    assert ooxml_sanitize.sanitize_docx_for_blind_review(bad_docx, tmp_path / "out.docx")["code"] == "INVALID_DOCX"

    bad_pdf = tmp_path / "bad.pdf"
    bad_pdf.write_bytes(b"not a pdf")
    format_cmd.cmd_format_check(SimpleNamespace(filepath=str(bad_docx), profile=None, render_pdf=str(bad_pdf), check_ssot=False, project=None))
    fres = json.loads(capsys.readouterr().out)
    assert fres["status"] == "error"
    assert fres["code"] == "INVALID_PDF"

    # Blank/scan PDF emits PDF_NO_TEXT_LAYER
    from humlit.core.pdf_audit import audit_rendered_pdf
    scan_pdf = tmp_path / "scan.pdf"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offs = [0]
    for i, b in enumerate(objs, 1):
        offs.append(len(buf))
        buf.extend(f"{i} 0 obj\n".encode() + b + b"\nendobj\n")
    xp = len(buf)
    buf.extend(f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode())
    for o in offs[1:]:
        buf.extend(f"{o:010d} 00000 n \n".encode())
    buf.extend(f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xp}\n%%EOF\n".encode())
    scan_pdf.write_bytes(bytes(buf))
    sres = audit_rendered_pdf(scan_pdf)
    assert "PDF_NO_TEXT_LAYER" in sres["summary"]["by_code"]


def test_journal_check_exposes_real_cas_warning_and_history(tmp_path, capsys):
    import gzip
    idx = json.loads(gzip.open(ROOT / "src" / "humlit" / "core" / "data" / "venue_index.json.gz", "rt", encoding="utf-8").read())
    active_name = next(iter(idx["cas_active_title"]))
    hist_name = next(k for k in idx["cas_hist_title"] if k not in idx["cas_active_title"])
    docx_fp = tmp_path / "d.docx"
    _build_annotated_leaky_docx(docx_fp)

    journal_cmd.cmd_journal_check(SimpleNamespace(filepath=str(docx_fp), profile=None, journal_name=active_name, check_ssot=False, project=None, raw=False))
    j1 = json.loads(capsys.readouterr().out)
    assert j1["venue_index_signals"]["is_warning"] is True
    assert j1["venue_index_signals"]["cas_warning"] is not None
    assert j1["venue_index_signals"]["warning_reason"] is not None

    journal_cmd.cmd_journal_check(SimpleNamespace(filepath=str(docx_fp), profile=None, journal_name=hist_name, check_ssot=False, project=None, raw=False))
    j2 = json.loads(capsys.readouterr().out)
    assert j2["venue_index_signals"]["warning_history"] is not None


def test_ooxml_audit_scans_header_footer_footnotes_and_endnotes(tmp_path):
    docx_fp = tmp_path / "parts_leak.docx"
    doc = Document()
    doc.add_paragraph("Clean body text.")
    doc.save(str(docx_fp))

    w_ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    parts = {
        "word/header1.xml": f"<w:hdr {w_ns}><w:p><w:r><w:t>作者简介：张三，某高校教授</w:t></w:r></w:p></w:hdr>",
        "word/footer1.xml": f"<w:ftr {w_ns}><w:p><w:r><w:t>国家社会科学基金项目（24BZZ001）资助</w:t></w:r></w:p></w:ftr>",
        "word/footnotes.xml": f"<w:footnotes {w_ns}><w:footnote w:id=\"1\"><w:p><w:r><w:t>笔者所在的示例大学调研组提供数据</w:t></w:r></w:p></w:footnote></w:footnotes>",
        "word/endnotes.xml": f"<w:endnotes {w_ns}><w:endnote w:id=\"1\"><w:p><w:r><w:t>特别感谢李四教授的指导</w:t></w:r></w:p></w:endnote></w:endnotes>",
    }
    tmp = tmp_path / "parts_leak.tmp.docx"
    with zipfile.ZipFile(docx_fp, "r") as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        for part_name, xml_text in parts.items():
            zout.writestr(part_name, xml_text.encode("utf-8"))
    docx_fp.write_bytes(tmp.read_bytes())

    leaks = ooxml_audit.scan_docx_blind_leaks(docx_fp)
    found_parts = {lk["part"] for lk in leaks if str(lk.get("type", "")).startswith("ooxml_part_")}
    assert found_parts == set(parts.keys()), leaks
