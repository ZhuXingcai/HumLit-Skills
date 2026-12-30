import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from humlit.cli.registry import (  # noqa: E402
    COMMANDS,
    DEPRECATED_ALIASES,
    PUBLIC_COMMANDS,
    modules_for,
)

EXPECTED_PUBLIC_COMMANDS = {
    "search", "batch-search", "trends", "citations",
    "download", "auth-cnki", "read-detail",
    "library", "review", "write", "validate", "topics",
    "cite", "export", "import", "zotero", "cite-source",
    "read-paper", "write-docx", "patch-docx", "data-table",
    "format-check", "format-apply", "polish-signals",
    "review-signals", "journal-check", "rebuttal",
    "qual-code", "theory-match",
    "check", "clean-cache", "workflows",
}

EXPECTED_DEPRECATED_ALIASES = {
    "format-profile", "review-rubric", "journal-profile",
    "cite-source-template", "qual-codebook-template", "theory-catalog",
    "detail", "projects", "pdf-meta", "batch-download",
}


def test_all_commands_registered():
    assert set(PUBLIC_COMMANDS.keys()) == EXPECTED_PUBLIC_COMMANDS
    assert len(PUBLIC_COMMANDS) == 32
    assert set(DEPRECATED_ALIASES.keys()) == EXPECTED_DEPRECATED_ALIASES
    assert len(DEPRECATED_ALIASES) == 10
    assert not (set(PUBLIC_COMMANDS) & set(DEPRECATED_ALIASES))
    assert set(COMMANDS.keys()) == EXPECTED_PUBLIC_COMMANDS | EXPECTED_DEPRECATED_ALIASES
    assert len(COMMANDS) == 42


def test_modules_for_dedupes():
    mods = modules_for(["search", "batch-search", "trends"])
    assert mods == ["humlit.cli.search_cmd"]


def test_registry_values_are_strings_not_modules():
    assert all(isinstance(v, str) for v in COMMANDS.values())
