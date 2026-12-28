import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
FIXTURES = Path(__file__).parent / "fixtures"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from humlit.core import search  # noqa: E402
from humlit.core.cnki import search as cnki_search  # noqa: E402
from selenium.common.exceptions import NoSuchElementException  # noqa: E402


class _DomElement:
    def __init__(self, node):
        self.node = node

    @property
    def text(self):
        return self.node.get_text(" ", strip=True)

    def get_attribute(self, name):
        value = self.node.get(name)
        if isinstance(value, list):
            return " ".join(value)
        return value

    def find_element(self, by, selector):
        node = self.node.select_one(selector)
        if node is None:
            raise NoSuchElementException(selector)
        return _DomElement(node)

    def find_elements(self, by, selector):
        return [_DomElement(node) for node in self.node.select(selector)]


def _json_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_openalex_contract_fixture(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(search, "_http_get", lambda *args, **kwargs: _json_fixture("openalex_response.json"))

    papers = search.search_openalex("digital humanities")

    assert papers[0]["doi"] == "10.1000/openalex"
    assert papers[0]["authors"] == "Zhang San"
    assert papers[0]["keywords"] == ["Digital humanities"]


def test_semantic_scholar_contract_fixture(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    captured = {}

    def fixture_response(*args, **kwargs):
        captured.update(kwargs)
        return _json_fixture("semantic_scholar_response.json")

    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "test-key")
    from humlit.core import config
    config.reset()
    monkeypatch.setattr(
        search,
        "_http_get",
        fixture_response,
    )

    papers = search.search_semantic_scholar("social capital")

    config.reset()
    assert papers[0]["doi"] == "10.1000/s2"
    assert papers[0]["journal"] == "Social Research"
    assert papers[0]["keywords"] == ["Sociology"]
    assert captured["headers"] == {"x-api-key": "test-key"}


def test_arxiv_contract_fixture(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    xml = (FIXTURES / "arxiv_response.xml").read_text(encoding="utf-8")
    monkeypatch.setattr(search, "_http_get", lambda *args, **kwargs: xml)

    papers = search.search_arxiv("archives")

    assert papers[0]["arxiv_id"] == "2401.00001v1"
    assert papers[0]["year"] == 2024
    assert papers[0]["oa_url"].endswith("2401.00001v1")


def test_nssd_contract_fixture(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        search,
        "_http_post_form",
        lambda *args, **kwargs: _json_fixture("nssd_response.json"),
    )

    papers = search.search_nssd("乡村治理")

    assert papers[0]["title"] == "数字人文视域下的地方志知识组织"
    assert papers[0]["year"] == 2024
    assert papers[0]["doi"] == "10.1000/nssd"
    assert papers[0]["oa_url"] == "https://ftprp.ncpssd.cn/example.pdf"
    assert papers[0]["pages"] == "10-20"


def test_dblp_contract_fixture(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(search, "_http_get", lambda *args, **kwargs: _json_fixture("dblp_response.json"))

    papers = search.search_dblp("historical archives")

    assert papers[0]["doi"] == "10.1000/dblp"
    assert papers[0]["doc_type"] == "Conference Papers"
    assert papers[0]["is_oa"] is True


def test_base_contract_fixture(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(search, "_http_get", lambda *args, **kwargs: _json_fixture("base_response.json"))

    papers = search.search_base("public history")

    assert papers[0]["title"] == "Open Archives and Public History"
    assert papers[0]["doi"] == "10.1000/base"
    assert papers[0]["keywords"] == ["archives", "public history"]


def test_cnki_result_row_dom_contract_fixture():
    from bs4 import BeautifulSoup

    html = (FIXTURES / "cnki_result_row.html").read_text(encoding="utf-8")
    row = _DomElement(BeautifulSoup(html, "html.parser").select_one("tr"))

    paper = cnki_search._parse_single_row(row)

    assert paper["title"] == "数字人文视域下的地方志研究"
    assert paper["authors"] == "周九; 吴十"
    assert paper["year"] == 2024
    assert paper["cited_by"] == 17
    assert paper["core_type"] == "CSSCI"


def test_cnki_unreachable_stops_before_browser_start(monkeypatch):
    monkeypatch.setattr(
        cnki_search,
        "check_cnki_access",
        lambda: (False, "知网不可访问: connection refused"),
    )
    monkeypatch.setattr(
        cnki_search,
        "_detect_browser",
        lambda: (_ for _ in ()).throw(
            AssertionError("browser must not start when CNKI is unreachable")
        ),
    )

    result = cnki_search.search_cnki("数字人文")

    assert result == [{
        "status": "error",
        "code": "CNKI_UNREACHABLE",
        "message": "知网不可访问: connection refused",
    }]


def test_cnki_empty_query_validates_before_external_checks(monkeypatch):
    calls = []

    def check_access():
        calls.append("network")
        return True, "知网可访问"

    def detect_browser():
        calls.append("browser")
        return "chrome"

    monkeypatch.setattr(cnki_search, "check_cnki_access", check_access)
    monkeypatch.setattr(cnki_search, "_detect_browser", detect_browser)
    monkeypatch.setattr(
        cnki_search,
        "_create_driver",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("driver must not start for an empty query")
        ),
    )

    result = cnki_search.search_cnki("")

    assert result == [{
        "status": "error",
        "code": "NO_KEYWORDS",
        "message": "未提供搜索关键词",
    }]
    assert calls == []


def test_cnki_driver_provision_failure_is_structured(monkeypatch):
    from humlit.core.cnki.driver import DriverStartupError

    monkeypatch.setattr(
        cnki_search,
        "check_cnki_access",
        lambda: (True, "知网可访问"),
    )
    monkeypatch.setattr(cnki_search, "_detect_browser", lambda: "chrome")
    monkeypatch.setattr(
        cnki_search,
        "_create_driver",
        lambda **kwargs: (_ for _ in ()).throw(
            DriverStartupError("DRIVER_MISSING", "driver provisioning failed")
        ),
    )

    result = cnki_search.search_cnki("数字人文")

    assert result == [{
        "status": "error",
        "code": "DRIVER_MISSING",
        "message": "driver provisioning failed",
    }]


def test_cnki_result_page_distinguishes_verified_empty_from_retry_page():
    class Page:
        current_url = "https://kns.cnki.net/kns8s/search"
        title = "检索-中国知网"

        def __init__(self, text):
            self.text = text

        def find_elements(self, *args):
            return []

        def execute_script(self, script):
            return self.text

    empty_page = Page("抱歉，暂无数据。")
    retry_page = Page("抱歉，暂无数据，请稍后重试。拖动下方拼图完成验证")

    assert cnki_search._classify_result_page(empty_page) == "verified_empty"
    assert cnki_search._classify_result_page(retry_page) == "security_gate"


def test_cnki_security_failure_preserves_structured_diagnostics(monkeypatch):
    from humlit.core.cnki.driver import CnkiSecurityError

    fake = type(
        "Driver",
        (),
        {
            "get": lambda self, url: None,
            "quit": lambda self: None,
            "current_url": "https://kns.cnki.net/kns8s/search",
            "title": "检索-中国知网",
        },
    )()
    diagnostics = {
        "url": "https://kns.cnki.net/kns8s/search",
        "security_gate": True,
    }

    monkeypatch.setattr(cnki_search, "check_cnki_access", lambda: (True, "ok"))
    monkeypatch.setattr(cnki_search, "_detect_browser", lambda: "edge")
    monkeypatch.setattr(cnki_search, "_create_driver", lambda **kwargs: fake)
    monkeypatch.setattr(cnki_search, "_load_cookies", lambda driver: None)
    monkeypatch.setattr(cnki_search, "_save_cookies", lambda driver: None)
    monkeypatch.setattr(cnki_search.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        cnki_search,
        "_handle_captcha",
        lambda driver: (_ for _ in ()).throw(
            CnkiSecurityError(
                "CNKI_SECURITY_GATE_UNRESOLVED",
                "verification unresolved",
                diagnostics,
            )
        ),
    )

    result = cnki_search.search_cnki("人工智能")

    assert result == [{
        "status": "error",
        "code": "CNKI_SECURITY_GATE_UNRESOLVED",
        "message": "verification unresolved",
        "diagnostics": diagnostics,
    }]


def test_cnki_batch_startup_security_failure_preserves_error_code(monkeypatch):
    from humlit.core.cnki.driver import CnkiSecurityError

    fake = type(
        "Driver",
        (),
        {
            "get": lambda self, url: None,
            "quit": lambda self: None,
        },
    )()
    diagnostics = {"security_gate": True}

    monkeypatch.setattr(cnki_search, "check_cnki_access", lambda: (True, "ok"))
    monkeypatch.setattr(cnki_search, "_detect_browser", lambda: "edge")
    monkeypatch.setattr(cnki_search, "_create_driver", lambda **kwargs: fake)
    monkeypatch.setattr(cnki_search, "_load_cookies", lambda driver: None)
    monkeypatch.setattr(cnki_search, "_save_cookies", lambda driver: None)
    monkeypatch.setattr(cnki_search.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        cnki_search,
        "_handle_captcha",
        lambda driver: (_ for _ in ()).throw(
            CnkiSecurityError(
                "CNKI_SECURITY_GATE_TIMEOUT",
                "verification timed out",
                diagnostics,
            )
        ),
    )

    result = cnki_search.batch_search_cnki(["人工智能"])

    assert result == {
        "status": "error",
        "code": "CNKI_SECURITY_GATE_TIMEOUT",
        "message": "verification timed out",
        "diagnostics": diagnostics,
    }
