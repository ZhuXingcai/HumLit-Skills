from __future__ import annotations

PUBLIC_COMMANDS: dict[str, str] = {
    "search": "humlit.cli.search_cmd",
    "batch-search": "humlit.cli.search_cmd",
    "trends": "humlit.cli.search_cmd",
    "citations": "humlit.cli.search_cmd",
    "download": "humlit.cli.download_cmd",
    "auth-cnki": "humlit.cli.cnki_cmd",
    "read-detail": "humlit.cli.cnki_cmd",
    "library": "humlit.cli.review_cmd",
    "review": "humlit.cli.review_cmd",
    "write": "humlit.cli.review_cmd",
    "validate": "humlit.cli.review_cmd",
    "topics": "humlit.cli.review_cmd",
    "cite": "humlit.cli.citation_cmd",
    "export": "humlit.cli.citation_cmd",
    "import": "humlit.cli.citation_cmd",
    "zotero": "humlit.cli.citation_cmd",
    "cite-source": "humlit.cli.source_cmd",
    "read-paper": "humlit.cli.docx_cmd",
    "write-docx": "humlit.cli.docx_cmd",
    "patch-docx": "humlit.cli.docx_cmd",
    "data-table": "humlit.cli.research_cmd",
    "format-check": "humlit.cli.format_cmd",
    "format-apply": "humlit.cli.format_cmd",
    "polish-signals": "humlit.cli.polish_cmd",
    "review-signals": "humlit.cli.defense_cmd",
    "journal-check": "humlit.cli.journal_cmd",
    "rebuttal": "humlit.cli.research_cmd",
    "qual-code": "humlit.cli.qual_cmd",
    "theory-match": "humlit.cli.theory_cmd",
    "check": "humlit.cli.env_cmd",
    "clean-cache": "humlit.cli.env_cmd",
    "workflows": "humlit.cli.env_cmd",
}

DEPRECATED_ALIASES: dict[str, tuple[str, str]] = {
    "format-profile": ("humlit.cli.format_cmd", "format-check --init-profile / --validate-profile"),
    "review-rubric": ("humlit.cli.defense_cmd", "review-signals --init-rubric / --validate-rubric"),
    "journal-profile": ("humlit.cli.journal_cmd", "journal-check --init-profile / --validate-profile"),
    "cite-source-template": ("humlit.cli.source_cmd", "cite-source --init-template --type <cat>"),
    "qual-codebook-template": ("humlit.cli.qual_cmd", "qual-code --init-template"),
    "theory-catalog": ("humlit.cli.theory_cmd", "theory-match --list"),
    "detail": ("humlit.cli.cnki_cmd", "read-detail --url <cnki_url>"),
    "projects": ("humlit.cli.review_cmd", "library --list-projects"),
    "pdf-meta": ("humlit.cli.docx_cmd", "read-paper <file.pdf> --meta [--quality]"),
    "batch-download": ("humlit.cli.download_cmd", "download [urls...] [--from-session] [--retry-failed]"),
}

COMMANDS: dict[str, str] = {
    **PUBLIC_COMMANDS,
    **{alias: mod for alias, (mod, _replacement) in DEPRECATED_ALIASES.items()},
}


def modules_for(commands) -> list[str]:
    """去重保序：一组命令名 → 需导入的模块路径列表。"""
    return list(dict.fromkeys(COMMANDS[c] for c in commands if c in COMMANDS))
