#!/usr/bin/env python3
"""Register HumLit Skills (multi-subskill or legacy single-skill) with agent clients."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


CLIENT_SKILL_DIRS: Dict[str, Path] = {
    "universal": Path(".agents/skills"),
    "antigravity": Path(".gemini/config/skills"),
    "codex": Path(".codex/skills"),
    "claude": Path(".claude/skills"),
    "cursor": Path(".cursor/skills"),
    "gemini": Path(".gemini/skills"),
    "trae": Path(".trae/skills"),
    "trae-cn": Path(".trae-cn/skills"),
    "openclaw": Path(".openclaw/skills"),
}

PROJECT_CLIENT_SKILL_DIRS: Dict[str, Path] = {
    "universal": Path(".agents/skills"),
    "antigravity": Path(".agents/skills"),
    "codex": Path(".codex/skills"),
    "claude": Path(".claude/skills"),
    "cursor": Path(".cursor/skills"),
    "gemini": Path(".agents/skills"),
    "trae": Path(".trae/skills"),
    "trae-cn": Path(".trae/skills"),
    "openclaw": Path("skills"),
}

LEGACY_SKILL_NAME = "humlit-skills"
MANAGED_MARKER = ".humlit-managed.json"


def _normalize_windows_path(path: Path) -> str:
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        return "\\\\" + text[len("\\\\?\\UNC\\"):]
    if text.startswith("\\\\?\\"):
        return text[len("\\\\?\\"):]
    return text


def _is_directory_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():
                return True
        except OSError:
            pass
    if os.name == "nt":
        try:
            st = os.lstat(path)
        except OSError:
            return False
        attrs = getattr(st, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        if attrs & reparse_flag:
            tag = getattr(st, "st_reparse_tag", 0)
            return tag in (0, 0xA0000003, 0xA000000C)
    return False


def _is_broken_link(path: Path) -> bool:
    if not os.path.lexists(path):
        return False
    if not _is_directory_link(path):
        return False
    try:
        return not path.resolve(strict=True).exists()
    except OSError:
        return True


def _same_source(target: Path, source: Path) -> bool:
    try:
        return target.resolve(strict=True) == source.resolve(strict=True)
    except OSError:
        return False


def _read_managed_marker(target: Path) -> Optional[Dict[str, str]]:
    marker = target / MANAGED_MARKER
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _junction_reparse_data(source: Path) -> bytes:
    import struct

    source_text = _normalize_windows_path(source)
    if source_text.startswith("\\\\"):
        substitute = "\\??\\UNC\\" + source_text.lstrip("\\")
    else:
        substitute = "\\??\\" + source_text
    substitute_bytes = substitute.encode("utf-16-le")
    print_bytes = source_text.encode("utf-16-le")
    path_buffer = substitute_bytes + b"\0\0" + print_bytes + b"\0\0"
    return struct.pack(
        "<LHHHHHH",
        0xA0000003,
        8 + len(path_buffer),
        0,
        0,
        len(substitute_bytes),
        len(substitute_bytes) + 2,
        len(print_bytes),
    ) + path_buffer


def _create_windows_junction(target: Path, source: Path) -> None:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.DeviceIoControl.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPVOID,
    )
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    target.mkdir()
    handle = kernel32.CreateFileW(
        str(target), 0x40000000, 0x00000007, None, 3,
        0x00200000 | 0x02000000, None,
    )
    if handle == wintypes.HANDLE(-1).value:
        target.rmdir()
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        returned = wintypes.DWORD()
        payload = _junction_reparse_data(source)
        buffer = ctypes.create_string_buffer(payload)
        if not kernel32.DeviceIoControl(
            handle, 0x000900A4, buffer, len(payload),
            None, 0, ctypes.byref(returned), None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())
    except Exception:
        kernel32.CloseHandle(handle)
        try:
            target.rmdir()
        except OSError:
            pass
        raise
    kernel32.CloseHandle(handle)


def _create_directory_link(target: Path, source: Path) -> None:
    try:
        target.symlink_to(source, target_is_directory=True)
    except OSError as symlink_error:
        if os.name != "nt":
            raise
        try:
            _create_windows_junction(target, source)
        except OSError as junction_error:
            raise OSError(
                f"symlink failed: {symlink_error}; junction failed: {junction_error}"
            ) from junction_error


def _remove_link_or_managed_copy(target: Path) -> bool:
    if not os.path.lexists(target):
        return False
    if _is_directory_link(target):
        if os.name == "nt" and not target.is_symlink():
            target.rmdir()
        else:
            target.unlink()
        return True
    if target.is_dir() and _read_managed_marker(target) is not None:
        shutil.rmtree(target)
        return True
    return False


def _copy_skill_dir(target: Path, source: Path, repo_root: Path) -> None:
    shutil.copytree(source, target)
    (target / MANAGED_MARKER).write_text(
        json.dumps(
            {"managed_by": "humlit-skills", "source": str(source), "repo": str(repo_root)},
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )


def discover_skill_sources(
    source: Path,
    selected_skills: Optional[Iterable[str]] = None,
) -> List[Tuple[str, Path]]:
    """Return [(skill_name, skill_dir)] from skills/*/SKILL.md or legacy root SKILL.md."""
    skills_dir = source / "skills"
    found: List[Tuple[str, Path]] = []
    if skills_dir.is_dir():
        for child in sorted(skills_dir.iterdir()):
            if child.is_dir() and (child / "SKILL.md").is_file():
                found.append((child.name, child.resolve()))
    elif (source / "SKILL.md").is_file():
        found.append((LEGACY_SKILL_NAME, source.resolve()))

    if selected_skills:
        wanted = set(selected_skills)
        found = [(name, path) for name, path in found if name in wanted]
    return found


def _client_base_dir(client: str, base: Path, scope: str) -> Optional[Path]:
    mapping = PROJECT_CLIENT_SKILL_DIRS if scope == "project" else CLIENT_SKILL_DIRS
    rel = mapping.get(client)
    return (base / rel) if rel is not None else None


def _cleanup_legacy_links(source: Path, base: Path, clients: Iterable[str], scope: str) -> List[Dict[str, str]]:
    """Remove legacy single-skill humlit-skills links pointing to this repo (incl. .trae-cn)."""
    cleaned: List[Dict[str, str]] = []
    candidate_dirs = []
    for client in dict.fromkeys(clients):
        d = _client_base_dir(client, base, scope)
        if d is not None:
            candidate_dirs.append((client, d))
        if scope == "user" and client == "trae":
            candidate_dirs.append(("trae-cn", base / CLIENT_SKILL_DIRS["trae-cn"]))

    seen = set()
    for client, d in candidate_dirs:
        legacy_target = d / LEGACY_SKILL_NAME
        if legacy_target in seen or not os.path.lexists(legacy_target):
            continue
        seen.add(legacy_target)
        points_to_repo = _same_source(legacy_target, source)
        marker = _read_managed_marker(legacy_target) if legacy_target.is_dir() else None
        managed_here = bool(marker and marker.get("repo") == str(source))
        broken = _is_broken_link(legacy_target)
        if (points_to_repo or managed_here or broken) and _remove_link_or_managed_copy(legacy_target):
            cleaned.append({
                "client": client,
                "skill": LEGACY_SKILL_NAME,
                "status": "cleaned_legacy",
                "path": str(legacy_target),
            })
    return cleaned


def _register_one(
    repo_root: Path,
    skill_name: str,
    skill_src: Path,
    base: Path,
    client: str,
    *,
    scope: str = "user",
    mode: str = "link",
    repair: bool = False,
) -> Dict[str, str]:
    target_dir = _client_base_dir(client, base, scope)
    if target_dir is None:
        return {"client": client, "skill": skill_name, "status": "error", "code": "UNKNOWN_CLIENT"}

    target = target_dir / skill_name
    if os.path.lexists(target):
        if mode == "link" and _same_source(target, skill_src):
            return {"client": client, "skill": skill_name, "status": "already_registered", "path": str(target)}
        if _is_broken_link(target):
            if not repair:
                return {
                    "client": client,
                    "skill": skill_name,
                    "status": "error",
                    "code": "BROKEN_LINK",
                    "path": str(target),
                    "message": "发现悬空软链，请加 --repair 自动重建",
                }
            _remove_link_or_managed_copy(target)
        elif mode == "copy" and target.is_dir() and _read_managed_marker(target) is not None:
            if not repair:
                return {"client": client, "skill": skill_name, "status": "already_registered", "path": str(target)}
            _remove_link_or_managed_copy(target)
        elif repair and _is_directory_link(target) and _same_source(target, skill_src):
            _remove_link_or_managed_copy(target)
        else:
            return {
                "client": client,
                "skill": skill_name,
                "status": "error",
                "code": "TARGET_EXISTS",
                "path": str(target),
                "message": "目标位置已存在其他文件，未覆盖",
            }

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if mode == "copy":
            _copy_skill_dir(target, skill_src, repo_root)
        else:
            _create_directory_link(target, skill_src)
    except OSError as exc:
        return {
            "client": client,
            "skill": skill_name,
            "status": "error",
            "code": "COPY_FAILED" if mode == "copy" else "LINK_CREATE_FAILED",
            "path": str(target),
            "message": str(exc),
        }
    return {
        "client": client,
        "skill": skill_name,
        "status": "repaired" if repair else "registered",
        "mode": mode,
        "path": str(target),
    }


def register_skill(
    source: Path,
    home: Path,
    clients: Iterable[str],
    *,
    scope: str = "user",
    mode: str = "link",
    repair: bool = False,
    skills: Optional[Iterable[str]] = None,
) -> dict:
    source = source.expanduser().resolve()
    base = home.expanduser().resolve()
    discovered = discover_skill_sources(source, selected_skills=skills)
    if not discovered:
        return {
            "status": "error",
            "code": "INVALID_SKILL_SOURCE",
            "message": f"No SKILL.md found under {source} or {source / 'skills'}",
            "results": [],
        }

    client_list = list(dict.fromkeys(clients))
    cleaned_legacy: List[Dict[str, str]] = []
    if repair and (source / "skills").is_dir():
        cleaned_legacy = _cleanup_legacy_links(source, base, client_list, scope)

    results: List[Dict[str, str]] = []
    for client in client_list:
        for skill_name, skill_src in discovered:
            results.append(
                _register_one(
                    source, skill_name, skill_src, base, client,
                    scope=scope, mode=mode, repair=repair,
                )
            )
    has_error = any(item["status"] == "error" for item in results)
    registered = sum(
        item["status"] in {"registered", "already_registered", "repaired"}
        for item in results
    )
    out = {
        "status": "partial" if has_error and registered else "error" if has_error else "success",
        "source": str(source),
        "scope": scope,
        "mode": mode,
        "skills": [name for name, _ in discovered],
        "registered": registered,
        "results": results,
    }
    if cleaned_legacy:
        out["cleaned_legacy"] = cleaned_legacy
    return out


def status_skills(
    source: Path,
    home: Path,
    clients: Iterable[str],
    *,
    scope: str = "user",
    skills: Optional[Iterable[str]] = None,
) -> dict:
    source = source.expanduser().resolve()
    base = home.expanduser().resolve()
    discovered = discover_skill_sources(source, selected_skills=skills)
    rows: List[Dict[str, str]] = []
    for client in dict.fromkeys(clients):
        target_dir = _client_base_dir(client, base, scope)
        if target_dir is None:
            rows.append({"client": client, "status": "unknown_client"})
            continue
        for skill_name, skill_src in discovered:
            target = target_dir / skill_name
            if not os.path.lexists(target):
                state = "not_installed"
            elif _is_broken_link(target):
                state = "broken_link"
            elif _same_source(target, skill_src):
                state = "linked"
            elif target.is_dir() and _read_managed_marker(target) is not None:
                state = "copied"
            else:
                state = "conflict"
            rows.append({"client": client, "skill": skill_name, "status": state, "path": str(target)})
    return {"status": "success", "source": str(source), "scope": scope, "results": rows}


def unregister_skills(
    source: Path,
    home: Path,
    clients: Iterable[str],
    *,
    scope: str = "user",
    skills: Optional[Iterable[str]] = None,
) -> dict:
    source = source.expanduser().resolve()
    base = home.expanduser().resolve()
    discovered = discover_skill_sources(source, selected_skills=skills)
    names = [n for n, _ in discovered] or [LEGACY_SKILL_NAME]
    rows: List[Dict[str, str]] = []
    for client in dict.fromkeys(clients):
        target_dir = _client_base_dir(client, base, scope)
        if target_dir is None:
            rows.append({"client": client, "status": "error", "code": "UNKNOWN_CLIENT"})
            continue
        for skill_name in names:
            target = target_dir / skill_name
            if not os.path.lexists(target):
                rows.append({"client": client, "skill": skill_name, "status": "not_installed", "path": str(target)})
            elif _remove_link_or_managed_copy(target):
                rows.append({"client": client, "skill": skill_name, "status": "unregistered", "path": str(target)})
            else:
                rows.append({
                    "client": client,
                    "skill": skill_name,
                    "status": "skipped_unmanaged",
                    "path": str(target),
                })
    return {"status": "success", "source": str(source), "scope": scope, "results": rows}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Register, inspect, repair, or unregister HumLit Skills with agent clients.",
    )
    parser.add_argument(
        "--source",
        default=str(Path(__file__).resolve().parents[1]),
        help="HumLit Skills repository path",
    )
    parser.add_argument(
        "--home",
        default=None,
        help="Home directory (default: $HOME for --scope user, CWD for --scope project)",
    )
    parser.add_argument(
        "--client",
        action="append",
        choices=sorted(CLIENT_SKILL_DIRS),
        required=True,
        help="Client to target; repeat for multiple clients",
    )
    parser.add_argument("--skill", action="append", help="Register only specific sub-skill name(s)")
    parser.add_argument("--scope", choices=["user", "project"], default="user")
    parser.add_argument("--mode", choices=["link", "copy"], default="link")
    parser.add_argument("--repair", action="store_true", help="Repair broken links and clean legacy humlit-skills links")
    parser.add_argument("--status", action="store_true", help="Inspect installation status without modifying files")
    parser.add_argument("--unregister", action="store_true", help="Remove managed HumLit links or copies")
    args = parser.parse_args()

    source = Path(args.source)
    base = (
        Path(args.home)
        if args.home is not None
        else (Path.cwd() if args.scope == "project" else Path.home())
    )
    if args.status:
        result = status_skills(source, base, args.client, scope=args.scope, skills=args.skill)
    elif args.unregister:
        result = unregister_skills(source, base, args.client, scope=args.scope, skills=args.skill)
    else:
        result = register_skill(
            source,
            base,
            args.client,
            scope=args.scope,
            mode=args.mode,
            repair=args.repair,
            skills=args.skill,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
