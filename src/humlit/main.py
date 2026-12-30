"""Unified CLI entry point for HumLit Skills."""

from __future__ import annotations

import argparse
import importlib
import inspect
import sys


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        reconfigure = getattr(stream, "reconfigure", None)
        if encoding and encoding.lower() != "utf-8" and callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


_configure_utf8_stdio()

from humlit.cli._common import SessionDataError, __version__, _output  # noqa: E402
from humlit.cli.registry import (  # noqa: E402
    COMMANDS,
    DEPRECATED_ALIASES,
    PUBLIC_COMMANDS,
)
from humlit.core.hints import set_active_deprecation  # noqa: E402
from humlit.core.ledger import LedgerError  # noqa: E402


def _detect_command(argv) -> str | None:
    """Return the first non-option token as the candidate subcommand."""
    for tok in argv:
        if not tok.startswith("-"):
            return tok
    return None


def _register_module(modpath: str, sub, *, include_deprecated: bool) -> None:
    module = importlib.import_module(modpath)
    add_parser = module.add_parser
    if "include_deprecated" in inspect.signature(add_parser).parameters:
        add_parser(sub, include_deprecated=include_deprecated)
    else:
        add_parser(sub)


def _run_parsed(args) -> None:
    try:
        args.func(args)
    except (SessionDataError, LedgerError) as exc:
        err = (
            exc.as_dict()
            if isinstance(exc, SessionDataError)
            else {
                "status": "error",
                "code": exc.code,
                "message": exc.message,
                **({"backup_path": exc.backup_path} if exc.backup_path else {}),
            }
        )
        _output(err)


def main(*, prog: str = "humlit") -> None:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="HumLit Skills - 学术文献检索与研究工具",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    argv = sys.argv[1:]
    cmd = _detect_command(argv)

    if cmd and cmd in COMMANDS:
        deprecated = DEPRECATED_ALIASES.get(cmd)
        if deprecated is not None:
            set_active_deprecation(cmd, deprecated[1])
        try:
            _register_module(COMMANDS[cmd], sub, include_deprecated=True)
            args = parser.parse_args()
            _run_parsed(args)
        finally:
            set_active_deprecation(None, None)
        return

    # No command / --help / unknown command: register only public commands.
    for modpath in dict.fromkeys(PUBLIC_COMMANDS.values()):
        _register_module(modpath, sub, include_deprecated=False)
    args = parser.parse_args()
    if not getattr(args, "command", None):
        parser.print_help()
        return
    _run_parsed(args)


if __name__ == "__main__":
    main()
