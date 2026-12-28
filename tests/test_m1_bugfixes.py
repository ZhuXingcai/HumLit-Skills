import argparse
import io
import json
import sqlite3
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from humlit.cli import cnki_cmd, docx_cmd, env_cmd  # noqa: E402
from humlit.core import paths, search, zotero  # noqa: E402
from humlit.core.cnki import driver as cnki_driver  # noqa: E402


def test_docx_extracts_first_user_footnote(tmp_path):
    doc_path = tmp_path / "notes.docx"
    footnotes_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:t>sep</w:t></w:r></w:p></w:footnote>
      <w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:t>csep</w:t></w:r></w:p></w:footnote>
      <w:footnote w:type="normal" w:id="1"><w:p><w:r><w:t>第一条真实脚注</w:t></w:r></w:p></w:footnote>
      <w:footnote w:id="2"><w:p><w:r><w:t>第二条真实脚注</w:t></w:r></w:p></w:footnote>
    </w:footnotes>"""
    with zipfile.ZipFile(doc_path, "w") as zf:
        zf.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>')
        zf.writestr("word/footnotes.xml", footnotes_xml)

    sections, obs = docx_cmd._extract_docx_auxiliary_text(doc_path)
    joined = "\n".join(sections)
    assert "footnotes" in obs["observed_parts"]
    assert "第一条真实脚注" in joined
    assert "第二条真实脚注" in joined
    assert "sep" not in joined
    assert "csep" not in joined


def test_read_detail_top_n_does_not_truncate_session(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    papers = [
        {"title": f"Paper {i}", "url": f"https://kns.cnki.net/kcms2/article/{i}", "source": "CNKI"}
        for i in range(1, 6)
    ]
    cnki_cmd._save_session(papers)

    def fake_batch_read_detail(*, papers, top_n, fulltext):
        return [{**p, "abstract": f"abs-{p['title']}", "has_fulltext": fulltext} for p in papers]

    import humlit.core.cnki as cnki_pkg
    monkeypatch.setattr(cnki_pkg, "batch_read_detail", fake_batch_read_detail)
    args = SimpleNamespace(top_n=2, indices="", fulltext=False, project=None, toc=False, section=None, max_chars=0)
    cnki_cmd.cmd_read_detail(args)

    saved = cnki_cmd._load_session()
    assert len(saved) == 5
    assert saved[0]["abstract"] == "abs-Paper 1"
    assert saved[1]["abstract"] == "abs-Paper 2"
    assert "abstract" not in saved[4]
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "success"


def test_zotero_online_backup_and_v7_schema(tmp_path):
    db_file = tmp_path / "zotero.sqlite"
    conn = sqlite3.connect(str(db_file))
    conn.executescript("""
        CREATE TABLE libraries (libraryID INTEGER PRIMARY KEY, type TEXT);
        INSERT INTO libraries VALUES (1, 'user'), (2, 'group');
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        INSERT INTO itemTypes VALUES (1, 'journalArticle');
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, libraryID INTEGER, key TEXT, itemTypeID INTEGER, dateModified TEXT);
        INSERT INTO items VALUES (10, 1, 'KEY1', 1, '2026-12-01'), (20, 2, 'GRP1', 1, '2026-12-02');
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, libraryID INTEGER, collectionName TEXT);
        INSERT INTO collections VALUES (1, 1, 'ActiveCol'), (2, 1, 'DeletedCol'), (3, 2, 'GroupCol');
        CREATE TABLE deletedCollections (collectionID INTEGER PRIMARY KEY);
        INSERT INTO deletedCollections VALUES (2);
        CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        CREATE TABLE fieldsCombined (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        INSERT INTO fieldsCombined VALUES (1, 'title'), (2, 'citationKey'), (3, 'extra'), (4, 'date');
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
        INSERT INTO itemDataValues VALUES (1, 'User Paper'), (2, 'zhang2026native'), (3, 'Citation Key: legacy2026'), (4, '2026'), (5, 'Group Paper');
        CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
        INSERT INTO itemData VALUES (10, 1, 1), (10, 2, 2), (10, 3, 3), (10, 4, 4), (20, 1, 5);
        CREATE TABLE creatorTypes (creatorTypeID INTEGER PRIMARY KEY, creatorType TEXT);
        INSERT INTO creatorTypes VALUES (1, 'author'), (2, 'editor');
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INTEGER);
        INSERT INTO creators VALUES (1, 'San', 'Zhang', 0), (2, 'Si', 'Li', 0);
        CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, creatorTypeID INTEGER, orderIndex INTEGER);
        INSERT INTO itemCreators VALUES (10, 1, 1, 0), (10, 2, 2, 1);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);
        CREATE TABLE itemAttachments (itemID INTEGER, parentItemID INTEGER, path TEXT, contentType TEXT);
    """)
    conn.commit()
    conn.close()

    res = zotero.read_zotero_sqlite(tmp_path)
    assert res["status"] == "success"
    assert res["collections"] == ["ActiveCol"]
    assert res["count"] == 1
    paper = res["results"][0]
    assert paper["title"] == "User Paper"
    assert paper["citekey"] == "zhang2026native"
    assert paper["authors"] == "San Zhang"
    assert paper["editors"] == "Si Li"


def test_cnki_captcha_offscreen_placeholder_ignored():
    class FakeDriver:
        def __init__(self, visible):
            self._visible = visible

        def execute_script(self, script, el):
            return self._visible

    assert cnki_driver._is_captcha_element_visible(FakeDriver(False), object()) is False
    assert cnki_driver._is_captcha_element_visible(FakeDriver(True), object()) is True
    assert cnki_driver._configured_cnki_user_agent() == ""


def test_paths_bounded_git_discovery_and_clean_cache_isolation(monkeypatch, tmp_path, capsys):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".humlit").mkdir()
    sub = repo / "chapters" / "ch1"
    sub.mkdir(parents=True)
    monkeypatch.delenv("HUMLIT_STATE_DIR", raising=False)
    monkeypatch.chdir(sub)
    assert paths.state_dir() == (repo / ".humlit").resolve()

    custom = tmp_path / "custom-state"
    monkeypatch.setenv("HUMLIT_STATE_DIR", str(custom))
    assert paths.state_dir() == custom.resolve()

    # Protected ledger files/dirs must survive clean-cache --all
    state = repo / ".humlit"
    for name in ("session.json", "ssot.json", "stale.json", "hint_state.json", "config.json"):
        (state / name).write_text("{}", encoding="utf-8")
    (state / "runs").mkdir()
    (state / "runs" / "r1.json").write_text("{}", encoding="utf-8")
    (state / "projects" / "p1").mkdir(parents=True)
    (state / "projects" / "p1" / "session.json").write_text("{}", encoding="utf-8")
    (state / "cache").mkdir()
    (state / "cache" / "old.json").write_text("{}", encoding="utf-8")
    (state / "stamped.json").write_text('{"_cached_at": "2020-01-01T00:00:00"}', encoding="utf-8")

    monkeypatch.delenv("HUMLIT_STATE_DIR", raising=False)
    monkeypatch.chdir(repo)
    env_cmd.cmd_clean_cache(SimpleNamespace(clean_all=True, dry_run=False))
    payload = json.loads(capsys.readouterr().out)
    assert payload["deleted"] == 2
    assert (state / "ssot.json").is_file()
    assert (state / "stale.json").is_file()
    assert (state / "runs" / "r1.json").is_file()
    assert (state / "projects" / "p1" / "session.json").is_file()
    assert not (state / "cache" / "old.json").exists()
    assert not (state / "stamped.json").exists()


def test_openalex_bearer_header_and_is_retracted(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "test-oa-key-123")
    captured = {}

    def fake_get(url, params=None, headers=None, **kwargs):
        captured["headers"] = headers
        captured["params"] = params
        return {
            "results": [{
                "id": "https://openalex.org/W1",
                "title": "Sample Work",
                "publication_year": 2025,
                "cited_by_count": 3,
                "is_retracted": True,
                "authorships": [],
                "primary_location": {"source": {"display_name": "Test Journal"}},
                "open_access": {"is_oa": False, "oa_url": ""},
                "concepts": [],
            }]
        }

    monkeypatch.setattr(search, "_cache_get", lambda *a, **kw: None)
    monkeypatch.setattr(search, "_cache_set", lambda *a, **kw: None)
    monkeypatch.setattr(search, "_http_get", fake_get)
    res = search.search_openalex("retraction test", limit=1)
    assert captured["headers"] == {"Authorization": "Bearer test-oa-key-123"}
    assert res[0]["is_retracted"] is True


def test_paths_git_root_does_not_escape_parent(monkeypatch, tmp_path):
    parent = tmp_path / "workspace"
    (parent / ".humlit").mkdir(parents=True)
    repo = parent / "repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.delenv("HUMLIT_STATE_DIR", raising=False)
    monkeypatch.chdir(repo)
    assert paths.state_dir() == (repo / ".humlit").resolve()


def test_config_loads_openalex_and_cnki_ua_and_headers(monkeypatch, tmp_path):
    from humlit.core import config
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".humlit").mkdir()
    (tmp_path / ".humlit" / "config.json").write_text(
        json.dumps({"openalex_api_key": "cfg-oa-key", "cnki_user_agent": "CustomUA/1.0"}),
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.delenv("HUMLIT_CNKI_USER_AGENT", raising=False)
    monkeypatch.setattr(config, "_loaded", None)
    assert config.get("openalex_api_key") == "cfg-oa-key"
    assert config.get("cnki_user_agent") == "CustomUA/1.0"

    seen = []
    def fake_get(url, params=None, headers=None, **kwargs):
        seen.append((url, params, headers))
        return {"doi": "https://doi.org/10.1000/abc", "open_access": {"is_oa": False}}

    monkeypatch.setattr(search, "_cache_get", lambda *a, **kw: None)
    monkeypatch.setattr(search, "_cache_set", lambda *a, **kw: None)
    monkeypatch.setattr(search, "_http_get", fake_get)
    search.resolve_openalex_oa("10.1000/abc")
    search._openalex_to_doi("https://api.openalex.org/W123")
    assert all(h == {"Authorization": "Bearer cfg-oa-key"} for _, _, h in seen)
    monkeypatch.setattr(config, "_loaded", None)


def test_check_selenium_optional_and_workflows_module_entry(monkeypatch, tmp_path, capsys):
    import builtins
    import subprocess
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "selenium":
            raise ImportError("no selenium")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    env_cmd.cmd_check(SimpleNamespace(fix=True))
    chk = json.loads(capsys.readouterr().out)
    items = {c["item"]: c for c in chk["checks"]}
    assert items["selenium"]["status"] == "warn"
    assert "pdfplumber" in items
    assert "requirements.txt" not in json.dumps(chk, ensure_ascii=False)

    monkeypatch.setattr(builtins, "__import__", real_import)
    cmds = []
    def fake_run(argv, **kwargs):
        cmds.append(list(argv))
        return SimpleNamespace(stdout='{"status":"success","capabilities":{"search":true,"cnki":true,"download":true}}', stderr="", returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    env_cmd.cmd_workflows(SimpleNamespace(list=False, execute="literature_review_classic", variables='{"topic":"AI"}', dry_run=True))
    wf_out = json.loads(capsys.readouterr().out)
    assert cmds and cmds[0][1:3] == ["-m", "humlit.main"]
    assert wf_out["status"] == "success"
