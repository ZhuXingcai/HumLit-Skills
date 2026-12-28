"""Unified CLI entry point for HumLit Skills."""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        reconfigure = getattr(stream, "reconfigure", None)
        if encoding and encoding.lower() != "utf-8" and callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


_configure_utf8_stdio()

from humlit.cli._common import SessionDataError, __version__, _output  # noqa: E402
from humlit.cli.registry import COMMANDS  # noqa: E402
from humlit.core.ledger import LedgerError  # noqa: E402


def _detect_command(argv) -> str | None:
    """Return the first non-option token as the candidate subcommand."""
    for tok in argv:
        if not tok.startswith("-"):
            return tok
    return None


def main(*, prog: str = "humlit") -> None:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="HumLit Skills - 学术文献检索工具",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    argv = sys.argv[1:]
    cmd = _detect_command(argv)

    if cmd and cmd in COMMANDS:
        # Lazy load only the module owning the requested command.
        importlib.import_module(COMMANDS[cmd]).add_parser(sub)
        args = parser.parse_args()
        try:
            args.func(args)
        except (SessionDataError, LedgerError) as exc:
            err = exc.as_dict() if isinstance(exc, SessionDataError) else {"status": "error", "code": exc.code, "message": exc.message, **({"backup_path": exc.backup_path} if exc.backup_path else {})}
            _output(err)
        return

    # No command / --help / unknown command: register every command.
    for modpath in dict.fromkeys(COMMANDS.values()):
        importlib.import_module(modpath).add_parser(sub)
    args = parser.parse_args()
    if not getattr(args, "command", None):
        parser.print_help()
        return
    try:
        args.func(args)
    except (SessionDataError, LedgerError) as exc:
        err = exc.as_dict() if isinstance(exc, SessionDataError) else {"status": "error", "code": exc.code, "message": exc.message, **({"backup_path": exc.backup_path} if exc.backup_path else {})}
        _output(err)


if __name__ == "__main__":
    main()
