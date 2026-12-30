#!/usr/bin/env python3
"""Materialize self-contained multi-host sub-skills from root manifest.yaml."""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Tuple


ROOT = Path(__file__).resolve().parents[1]
BEGIN_MARKER = "<!-- BEGIN GENERATED ROUTES -->"
END_MARKER = "<!-- END GENERATED ROUTES -->"
ROUTE_FIELDS = (
    "skill",
    "triggers",
    "exclusions",
    "fragment",
    "commands",
    "capabilities",
    "references",
)
SKILL_FIELDS = (
    "display_name",
    "short_description",
    "default_prompt",
    "description",
    "compatibility",
    "routes",
    "core",
)
_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)]+)\)")


class ManifestError(ValueError):
    """The controlled manifest subset is missing or malformed."""


class GeneratedIndexError(RuntimeError):
    """Generated sub-skill files are missing, stale, or contain orphan files."""


@dataclass(frozen=True)
class SkillSpec:
    skill_id: str
    display_name: str
    short_description: str
    default_prompt: str
    description: str
    compatibility: str
    route_ids: Tuple[str, ...]
    core: Tuple[str, ...]
    extra_references: Tuple[str, ...]


@dataclass(frozen=True)
class TaskRoute:
    task_id: str
    skill_id: str
    triggers: Tuple[str, ...]
    exclusions: Tuple[str, ...]
    fragment: str
    commands: Tuple[str, ...]
    capabilities: Tuple[str, ...]
    references: Tuple[str, ...]


@dataclass(frozen=True)
class ManifestIndex:
    name: str
    version: str
    schema_version: int
    always_load: Tuple[str, ...]
    skills: Tuple[SkillSpec, ...]
    routes: Tuple[TaskRoute, ...]
    on_demand: Tuple[Tuple[str, str], ...]

    def skill_map(self) -> Dict[str, SkillSpec]:
        return {s.skill_id: s for s in self.skills}

    def route_map(self) -> Dict[str, TaskRoute]:
        return {r.task_id: r for r in self.routes}


def _scalar(text: str, key: str) -> str:
    match = re.search(rf"^{re.escape(key)}:\s*([^\n#]+?)\s*$", text, re.MULTILINE)
    if not match:
        raise ManifestError(f"manifest is missing {key}")
    return match.group(1).strip().strip('"').strip("'")


def _indented_list(text: str, key: str) -> Tuple[str, ...]:
    match = re.search(
        rf"^{re.escape(key)}:\s*\n(?P<body>(?:[ \t]+-[^\n]*\n?)*)",
        text,
        re.MULTILINE,
    )
    if not match:
        raise ManifestError(f"manifest is missing {key}")
    values = tuple(
        line.split("-", 1)[1].strip()
        for line in match.group("body").splitlines()
        if line.lstrip().startswith("-")
    )
    if not values:
        raise ManifestError(f"manifest {key} must not be empty")
    return values


def _json_mapping(text: str, key: str) -> Dict[str, Any]:
    match = re.search(rf"^{re.escape(key)}:\s*(?P<value>\{{)", text, re.MULTILINE)
    if not match:
        raise ManifestError(f"manifest {key} must be a JSON-compatible YAML flow mapping")
    try:
        value, _ = json.JSONDecoder().raw_decode(text[match.start("value"):])
    except json.JSONDecodeError as exc:
        raise ManifestError(f"manifest {key} is invalid: {exc}") from exc
    if not isinstance(value, dict):
        raise ManifestError(f"manifest {key} must be an object")
    return value


def _indented_mapping(text: str, key: str) -> Tuple[Tuple[str, str], ...]:
    match = re.search(
        rf"^{re.escape(key)}:\s*\n(?P<body>(?:[ \t]+[A-Za-z0-9_-]+:\s*[^\n]+\n?)*)",
        text,
        re.MULTILINE,
    )
    if not match:
        raise ManifestError(f"manifest is missing {key}")
    items = []
    for line in match.group("body").splitlines():
        name, value = line.strip().split(":", 1)
        items.append((name.strip(), value.strip()))
    return tuple(items)


def _string_tuple(
    owner: str,
    data: Dict[str, Any],
    field: str,
    *,
    allow_empty: bool = False,
) -> Tuple[str, ...]:
    value = data.get(field)
    if not isinstance(value, list) or not all(isinstance(i, str) and i.strip() for i in value):
        raise ManifestError(f"{owner} {field} must be a string list")
    if not value and not allow_empty:
        raise ManifestError(f"{owner} {field} must not be empty")
    return tuple(i.strip() for i in value)


def _skill(skill_id: str, raw: Any) -> SkillSpec:
    if not isinstance(raw, dict):
        raise ManifestError(f"skill {skill_id} must be an object")
    missing = [f for f in SKILL_FIELDS if f not in raw]
    if missing:
        raise ManifestError(f"skill {skill_id} missing fields: {missing}")
    return SkillSpec(
        skill_id=skill_id,
        display_name=str(raw["display_name"]).strip(),
        short_description=str(raw["short_description"]).strip(),
        default_prompt=str(raw["default_prompt"]).strip(),
        description=str(raw["description"]).strip(),
        compatibility=str(raw["compatibility"]).strip(),
        route_ids=_string_tuple(f"skill {skill_id}", raw, "routes"),
        core=_string_tuple(f"skill {skill_id}", raw, "core"),
        extra_references=_string_tuple(
            f"skill {skill_id}", raw, "extra_references", allow_empty=True
        ) if "extra_references" in raw else (),
    )


def _route(task_id: str, raw: Any) -> TaskRoute:
    if not isinstance(raw, dict):
        raise ManifestError(f"route {task_id} must be an object")
    missing = [f for f in ROUTE_FIELDS if f not in raw]
    if missing:
        raise ManifestError(f"route {task_id} missing fields: {missing}")
    fragment = raw["fragment"]
    if not isinstance(fragment, str) or not fragment.strip():
        raise ManifestError(f"route {task_id} fragment must be a string")
    return TaskRoute(
        task_id=task_id,
        skill_id=str(raw["skill"]).strip(),
        triggers=_string_tuple(f"route {task_id}", raw, "triggers"),
        exclusions=_string_tuple(f"route {task_id}", raw, "exclusions"),
        fragment=fragment.strip(),
        commands=_string_tuple(f"route {task_id}", raw, "commands"),
        capabilities=_string_tuple(f"route {task_id}", raw, "capabilities"),
        references=_string_tuple(f"route {task_id}", raw, "references", allow_empty=True),
    )


def load_manifest(path: Path) -> ManifestIndex:
    text = path.read_text(encoding="utf-8")
    skills_raw = _json_mapping(text, "skills")
    routing_raw = _json_mapping(text, "routing")
    skills = tuple(_skill(sid, raw) for sid, raw in skills_raw.items())
    routes = tuple(_route(tid, raw) for tid, raw in routing_raw.items())
    if not skills or not routes:
        raise ManifestError("manifest skills and routing must not be empty")
    return ManifestIndex(
        name=_scalar(text, "name"),
        version=_scalar(text, "version"),
        schema_version=int(_scalar(text, "schema_version")),
        always_load=_indented_list(text, "always_load"),
        skills=skills,
        routes=routes,
        on_demand=_indented_mapping(text, "on_demand"),
    )


def _cell(values: Iterable[str]) -> str:
    return "<br>".join(value.replace("|", r"\|") for value in values)


def _skill_rel_for_source(src_rel: str) -> str:
    if src_rel.startswith("static/core/"):
        return f"references/core/{src_rel[len('static/core/'):]}"
    if src_rel.startswith("static/fragments/task/"):
        return f"references/tasks/{src_rel[len('static/fragments/task/'):]}"
    if src_rel.startswith("references/"):
        return f"references/docs/{src_rel[len('references/'):]}"
    raise ManifestError(f"unsupported materialization source path: {src_rel}")


def _yaml_folded(key: str, text: str, width: int = 86) -> List[str]:
    words = text.split()
    lines = [f"{key}: >-"]
    cur = "  "
    for word in words:
        if len(cur) > 2 and len(cur) + 1 + len(word) > width:
            lines.append(cur)
            cur = f"  {word}"
        else:
            cur = f"{cur}{word}" if cur == "  " else f"{cur} {word}"
    if cur.strip():
        lines.append(cur)
    return lines


def _skill_source_map(manifest: ManifestIndex, skill: SkillSpec) -> Dict[str, str]:
    routes_by_id = manifest.route_map()
    sources: List[str] = list(skill.core)
    for rid in skill.route_ids:
        route = routes_by_id[rid]
        sources.append(route.fragment)
        sources.extend(route.references)
    sources.extend(skill.extra_references)
    mapping: Dict[str, str] = {}
    for src in dict.fromkeys(sources):
        mapping[src] = _skill_rel_for_source(src)
    return mapping


def _owner_lookup(manifest: ManifestIndex) -> Dict[str, str]:
    owners: Dict[str, str] = {}
    for skill in manifest.skills:
        for src in _skill_source_map(manifest, skill):
            owners.setdefault(src, skill.skill_id)
    return owners


def _rewrite_links(
    text: str,
    *,
    src_rel: str,
    dst_rel: str,
    local_map: Mapping[str, str],
    owner_map: Mapping[str, str],
) -> str:
    src_dir = posixpath.dirname(src_rel)
    dst_dir = posixpath.dirname(dst_rel)

    def _replace(match: re.Match[str]) -> str:
        label, raw_target = match.group(1), match.group(2)
        target = raw_target.strip().split(maxsplit=1)[0].strip("<>")
        if not target or target.startswith(("#", "http://", "https://", "mailto:")):
            return match.group(0)
        path_part, _, anchor = target.partition("#")
        repo_rel = posixpath.normpath(posixpath.join(src_dir, path_part))
        if repo_rel in local_map:
            rel = posixpath.relpath(local_map[repo_rel], dst_dir)
            suffix = f"#{anchor}" if anchor else ""
            return f"[{label}]({rel}{suffix})"
        owner = owner_map.get(repo_rel)
        clean_label = label.strip("`")
        if owner:
            return f"`{clean_label}`（见 `{owner}`）"
        return f"`{clean_label}`"

    return _LINK_RE.sub(_replace, text)


def render_skill_routes(manifest: ManifestIndex, skill: SkillSpec, local_map: Mapping[str, str]) -> str:
    routes_by_id = manifest.route_map()
    lines = [
        "## 本阶段路由（由 manifest.yaml 自动物化）",
        "",
        "| 任务 | 触发信号 | 排除信号 | 命令 | 按需读取 |",
        "|------|----------|----------|------|----------|",
    ]
    for rid in skill.route_ids:
        route = routes_by_id[rid]
        commands = _cell(f"`{cmd}`" for cmd in route.commands)
        frag_rel = local_map[route.fragment]
        lines.append(
            f"| `{route.task_id}` | {_cell(route.triggers)} | "
            f"{_cell(route.exclusions)} | {commands} | `{frag_rel}` |"
        )
    return "\n".join(lines)


def render_skill_md(manifest: ManifestIndex, skill: SkillSpec, local_map: Mapping[str, str]) -> str:
    fm: List[str] = ["---", f"name: {skill.skill_id}"]
    fm.extend(_yaml_folded("description", skill.description))
    fm.append("license: MIT")
    fm.extend(_yaml_folded("compatibility", skill.compatibility))
    fm.extend([
        "metadata:",
        '  author: "ZhuXingcai"',
        f'  version: "{manifest.version}"',
        '  repository: "https://github.com/ZhuXingcai/HumLit-Skills"',
        f'  stage: "{skill.skill_id}"',
        "  openclaw: '{\"requires\":{\"bins\":[\"humlit\"]}}'",
        "---",
    ])
    core_disc = local_map["static/core/python-discovery.md"]
    core_out = local_map["static/core/output-rules.md"]
    body = [
        f"# {skill.display_name}",
        "",
        f"{skill.short_description}。底层统一调用 `humlit` 命令行工具，与其余阶段子 Skill 共享 `.humlit/` 课题底账（跨阶段接力先看 `humlit library --head`）。",
        "",
        "## 首次执行前",
        "",
        f"1. 读 [`python-discovery.md`]({core_disc}) 与 [`output-rules.md`]({core_out})，确认 `humlit` 可用与单 JSON / 证据边界。",
        "2. 只读当前任务映射的 `references/tasks/*.md`；遇错或需规范细节再读 `references/docs/*.md`。",
        "",
        BEGIN_MARKER,
        render_skill_routes(manifest, skill, local_map),
        END_MARKER,
        "",
        "## 边界与接力",
        "",
        "- 禁止凭记忆编造书目、页码、统计值或把网络错误写成无结果；所有辅助信号均需核对原文。",
        "- 跨阶段切换无需重复导入：检索获取用 `humlit-discover`，课题库/综述/引用用 `humlit-library`，文稿/制表/格式/润色用 `humlit-manuscript`，盲审/投稿/返修/质性/理论用 `humlit-review-submit`。",
    ]
    return "\n".join(fm + [""] + body) + "\n"


def render_openai_yaml(skill: SkillSpec) -> str:
    def _q(val: str) -> str:
        return json.dumps(val, ensure_ascii=False)

    return "\n".join([
        "interface:",
        f"  display_name: {_q(skill.display_name)}",
        f"  short_description: {_q(skill.short_description)}",
        f"  default_prompt: {_q(skill.default_prompt)}",
    ]) + "\n"


def build_materialized_tree(root: Path, manifest: ManifestIndex) -> Dict[str, str]:
    """Return map of repo-relative POSIX paths under skills/ -> normalized LF text."""
    owner_map = _owner_lookup(manifest)
    files: Dict[str, str] = {}
    for skill in manifest.skills:
        local_map = _skill_source_map(manifest, skill)
        base = f"skills/{skill.skill_id}"
        files[f"{base}/SKILL.md"] = render_skill_md(manifest, skill, local_map)
        files[f"{base}/agents/openai.yaml"] = render_openai_yaml(skill)
        for src_rel, dst_rel in local_map.items():
            src_path = root / src_rel
            if not src_path.is_file():
                raise ManifestError(f"missing source file for {skill.skill_id}: {src_rel}")
            raw = src_path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
            rewritten = _rewrite_links(
                raw,
                src_rel=src_rel,
                dst_rel=dst_rel,
                local_map=local_map,
                owner_map=owner_map,
            )
            if not rewritten.endswith("\n"):
                rewritten += "\n"
            files[f"{base}/{dst_rel}"] = rewritten
    return files


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        Path(temporary).unlink(missing_ok=True)
        raise


def synchronize_skills(
    manifest_path: Path,
    root: Path = ROOT,
    *,
    check: bool = False,
) -> bool:
    manifest = load_manifest(manifest_path)
    expected = build_materialized_tree(root, manifest)
    skills_root = root / "skills"
    existing_paths: Dict[str, Path] = {}
    if skills_root.is_dir():
        for p in sorted(skills_root.rglob("*")):
            if p.is_file():
                existing_paths[p.relative_to(root).as_posix()] = p

    drifts: List[str] = []
    orphans = sorted(set(existing_paths) - set(expected))
    if orphans:
        drifts.extend(f"orphan generated file: {rel}" for rel in orphans)

    changed = False
    for rel, content in sorted(expected.items()):
        target = root / rel
        if not target.is_file():
            drifts.append(f"missing generated file: {rel}")
            if not check:
                _atomic_write(target, content)
                changed = True
            continue
        current = target.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
        if current != content:
            drifts.append(f"stale generated file: {rel}")
            if not check:
                _atomic_write(target, content)
                changed = True

    if check and drifts:
        raise GeneratedIndexError("; ".join(drifts[:10]))

    if not check:
        for rel in orphans:
            existing_paths[rel].unlink(missing_ok=True)
            changed = True
        if skills_root.is_dir():
            for d in sorted((p for p in skills_root.rglob("*") if p.is_dir()), reverse=True):
                try:
                    d.rmdir()
                except OSError:
                    pass
    return changed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=ROOT / "manifest.yaml")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        changed = synchronize_skills(args.manifest, args.root.resolve(), check=args.check)
    except (ManifestError, GeneratedIndexError) as exc:
        print(str(exc))
        return 1
    print("updated" if changed else "up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
