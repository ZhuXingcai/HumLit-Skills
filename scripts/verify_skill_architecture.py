#!/usr/bin/env python3
"""Validate HumLit Skills multi-subskill routing, compliance, and context budgets."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from humlit.cli.registry import COMMANDS, DEPRECATED_ALIASES, PUBLIC_COMMANDS  # noqa: E402
from humlit.core._integrity import normalized_text_sha256  # noqa: E402
from evaluate_routing import compute_skills_sha256  # noqa: E402
from generate_skill_index import (  # noqa: E402
    GeneratedIndexError,
    ManifestIndex,
    load_manifest,
    synchronize_skills,
)

ALLOWED_FRONTMATTER_FIELDS = {
    "name",
    "description",
    "license",
    "allowed-tools",
    "metadata",
    "compatibility",
}
FORBIDDEN_RUNTIME_MARKERS = (".trellis", "tests", ".workbuddy", ".venv", ".humlit")


@dataclass(frozen=True)
class ValidationReport:
    errors: Tuple[str, ...]
    stats: Mapping[str, int]

    @property
    def ok(self) -> bool:
        return not self.errors


def _line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _relative_path(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _text_sha256(path: Path) -> str:
    return normalized_text_sha256(path)


def validate_context_budget(
    *,
    skill_path: Path,
    always_load_paths: Sequence[Path],
    skill_limit: int = 65,
    always_load_limit: int = 90,
    pre_task_limit: int = 155,
    skill_char_limit: int = 4000,
    always_load_char_limit: int = 4500,
    pre_task_char_limit: int = 8500,
) -> Tuple[str, ...]:
    skill_lines = _line_count(skill_path)
    always_load_lines = sum(_line_count(p) for p in always_load_paths)
    skill_chars = len(skill_path.read_text(encoding="utf-8"))
    always_load_chars = sum(len(p.read_text(encoding="utf-8")) for p in always_load_paths)
    label = skill_path.parent.name + "/SKILL.md"
    errors = []
    if skill_lines > skill_limit:
        errors.append(f"{label} has {skill_lines} lines; limit is {skill_limit}")
    if always_load_lines > always_load_limit:
        errors.append(f"always-load content has {always_load_lines} lines; limit is {always_load_limit}")
    if skill_lines + always_load_lines > pre_task_limit:
        errors.append(f"{label} pre-task content has {skill_lines + always_load_lines} lines; limit is {pre_task_limit}")
    if skill_chars > skill_char_limit:
        errors.append(f"{label} has {skill_chars} characters; limit is {skill_char_limit}")
    if always_load_chars > always_load_char_limit:
        errors.append(f"always-load content has {always_load_chars} characters; limit is {always_load_char_limit}")
    if skill_chars + always_load_chars > pre_task_char_limit:
        errors.append(f"{label} pre-task content has {skill_chars + always_load_chars} characters; limit is {pre_task_char_limit}")
    return tuple(errors)


def context_statistics(root: Path, manifest: ManifestIndex) -> Dict[str, int]:
    skill_paths = [root / "skills" / s.skill_id / "SKILL.md" for s in manifest.skills]
    max_skill_lines = max((_line_count(p) for p in skill_paths if p.is_file()), default=0)
    max_skill_chars = max((len(p.read_text(encoding="utf-8")) for p in skill_paths if p.is_file()), default=0)
    always_load_lines = sum(_line_count(root / rel) for rel in manifest.always_load)
    always_load_chars = sum(len((root / rel).read_text(encoding="utf-8")) for rel in manifest.always_load)
    return {
        "skills": len(manifest.skills),
        "skill_lines": max_skill_lines,
        "always_load_lines": always_load_lines,
        "pre_task_lines": max_skill_lines + always_load_lines,
        "skill_chars": max_skill_chars,
        "always_load_chars": always_load_chars,
        "pre_task_chars": max_skill_chars + always_load_chars,
    }


def _parse_frontmatter_fields(fm: str) -> Tuple[Dict[str, str], Dict[str, str], List[str]]:
    """Minimal strict-YAML-compatible frontmatter parser for agentskills.io fields."""
    errors: List[str] = []
    top: Dict[str, str] = {}
    meta: Dict[str, str] = {}
    lines = fm.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_-]+):(?:\s*(.*))?$", line)
        if not m:
            errors.append(f"malformed frontmatter line: {line}")
            i += 1
            continue
        key, val = m.group(1), (m.group(2) or "").strip()
        if key not in ALLOWED_FRONTMATTER_FIELDS:
            errors.append(f"unexpected frontmatter field: {key}")
        if key == "metadata":
            i += 1
            while i < len(lines) and (lines[i].startswith("  ") or not lines[i].strip()):
                sub = lines[i]
                if not sub.strip():
                    i += 1
                    continue
                if sub.startswith("    "):
                    errors.append("metadata must be flat string map (no nested dicts)")
                    i += 1
                    continue
                mm = re.match(r"^  ([A-Za-z0-9_-]+):\s*(.+)$", sub)
                if not mm:
                    errors.append(f"malformed metadata line: {sub}")
                else:
                    meta[mm.group(1)] = mm.group(2).strip()
                i += 1
            continue
        if val in (">-", ">", "|", "|-"):
            folded: List[str] = []
            i += 1
            while i < len(lines) and (lines[i].startswith("  ") or not lines[i].strip()):
                if lines[i].strip():
                    folded.append(lines[i].strip())
                i += 1
            top[key] = " ".join(folded)
        else:
            if val.startswith(("{", "[")):
                errors.append(f"strictyaml disallows flow collection in {key}")
            top[key] = val.strip('"').strip("'")
            i += 1
    return top, meta, errors


def _validate_subskill_frontmatter(skill_dir: Path) -> List[str]:
    skill_path = skill_dir / "SKILL.md"
    if not skill_path.is_file():
        return [f"missing {skill_dir.name}/SKILL.md"]
    text = skill_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        return [f"{skill_dir.name}/SKILL.md is missing YAML frontmatter"]
    top, meta, errors = _parse_frontmatter_fields(match.group(1))
    name = unicodedata.normalize("NFKC", top.get("name", ""))
    expected_dir = unicodedata.normalize("NFKC", skill_dir.name)
    if not name or len(name) > 64 or not re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", name):
        errors.append(f"{skill_dir.name}: invalid agentskills name '{name}'")
    if name != expected_dir:
        errors.append(f"{skill_dir.name}: directory name mismatches SKILL.md name '{name}'")
    desc = top.get("description", "")
    if not desc or len(desc) > 1024:
        errors.append(f"{skill_dir.name}: description length {len(desc)} outside 1..1024")
    compat = top.get("compatibility", "")
    if not compat or len(compat) > 500:
        errors.append(f"{skill_dir.name}: compatibility length {len(compat)} outside 1..500")
    if top.get("license") != "MIT":
        errors.append(f"{skill_dir.name}: top-level license must be MIT")
    ver = meta.get("version", "")
    if not ver or not (ver.startswith('"') and ver.endswith('"')):
        errors.append(f"{skill_dir.name}: metadata.version must be a quoted string")
    return errors


def _all_cases(path: Path) -> List[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1:
        raise ValueError("unsupported routing case schema")
    return list(data.get("cases", [])) + list(data.get("extended_cases", []))


def _case_kind(case: dict) -> str:
    explicit = case.get("kind")
    return str(explicit) if explicit else ("positive" if case.get("should_trigger") else "negative")


def _broken_root_markdown_links(root: Path) -> List[str]:
    errors: List[str] = []
    pattern = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
    files: List[Path] = [root / "README.md", root / "evals" / "README.md"]
    files.extend(sorted((root / "static").rglob("*.md")))
    files.extend(sorted((root / "references").rglob("*.md")))
    for path in files:
        if not path.is_file():
            continue
        for raw_target in pattern.findall(path.read_text(encoding="utf-8")):
            target = raw_target.strip().split(maxsplit=1)[0].strip("<>")
            if not target or target.startswith(("#", "http://", "https://", "mailto:")):
                continue
            resolved = (path.parent / target.split("#", 1)[0]).resolve()
            if not resolved.exists():
                errors.append(f"{_relative_path(path, root)} links to missing {target}")
    return errors


def _validate_subskills(root: Path, manifest: ManifestIndex) -> List[str]:
    errors: List[str] = []
    if (root / "SKILL.md").exists():
        errors.append("root SKILL.md must be removed in multi-subskill layout")
    skills_root = root / "skills"
    if not skills_root.is_dir():
        return ["missing skills/ directory"]

    expected_names = {s.skill_id for s in manifest.skills}
    actual_names = {p.name for p in skills_root.iterdir() if p.is_dir()}
    if actual_names != expected_names:
        errors.append(f"skills/ directory mismatch: actual={sorted(actual_names)} expected={sorted(expected_names)}")

    link_re = re.compile(r"(?<!!)\[[^\]]*\]\(([^)]+)\)")
    always_load_paths = tuple(root / p for p in manifest.always_load)
    for skill in manifest.skills:
        sdir = skills_root / skill.skill_id
        errors.extend(_validate_subskill_frontmatter(sdir))
        if not (sdir / "agents" / "openai.yaml").is_file():
            errors.append(f"{skill.skill_id}: missing agents/openai.yaml")
        if (sdir / "SKILL.md").is_file():
            errors.extend(validate_context_budget(skill_path=sdir / "SKILL.md", always_load_paths=always_load_paths))
        sdir_resolved = sdir.resolve()
        for item in sdir.rglob("*"):
            rel_parts = item.relative_to(sdir).parts
            if any(part in FORBIDDEN_RUNTIME_MARKERS for part in rel_parts):
                errors.append(f"{skill.skill_id}: forbidden runtime artifact {item.relative_to(sdir).as_posix()}")
            if item.is_file() and item.suffix == ".md":
                for raw_target in link_re.findall(item.read_text(encoding="utf-8")):
                    target = raw_target.strip().split(maxsplit=1)[0].strip("<>")
                    if not target or target.startswith(("#", "http://", "https://", "mailto:")):
                        continue
                    resolved = (item.parent / target.split("#", 1)[0]).resolve()
                    if not resolved.exists():
                        errors.append(f"{_relative_path(item, root)} links to missing {target}")
                    elif not resolved.is_relative_to(sdir_resolved):
                        errors.append(f"{_relative_path(item, root)} escapes sub-skill root via {target}")
    return errors


def _validate_host_manifests(root: Path) -> List[str]:
    errors: List[str] = []
    checks = [
        (root / ".claude-plugin" / "plugin.json", ("name", "version", "skills")),
        (root / ".claude-plugin" / "marketplace.json", ("name", "plugins")),
        (root / ".cursor-plugin" / "plugin.json", ("name", "version", "skills")),
        (root / "plugin.json", ("name", "version")),
        (root / "gemini-extension.json", ("name", "version")),
    ]
    for path, req_keys in checks:
        if not path.is_file():
            errors.append(f"missing host manifest: {_relative_path(path, root)}")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"invalid JSON in {_relative_path(path, root)}: {exc}")
            continue
        missing = [k for k in req_keys if k not in data]
        if missing:
            errors.append(f"{_relative_path(path, root)} missing keys: {missing}")
    return errors


def _capabilities(root: Path) -> Dict[str, set]:
    data = json.loads((root / "evals" / "capability-contract.json").read_text(encoding="utf-8"))
    return {item["id"]: set(item["commands"]) for item in data.get("capabilities", [])}


def _validate_routes(root: Path, manifest: ManifestIndex, capability_commands: Mapping[str, set]) -> List[str]:
    errors: List[str] = []
    skill_ids = set(manifest.skill_map())
    seen_tasks = set()
    routed_commands = set()
    routed_fragments = set()
    for route in manifest.routes:
        if route.task_id in seen_tasks:
            errors.append(f"duplicate task route: {route.task_id}")
        seen_tasks.add(route.task_id)
        if route.skill_id not in skill_ids:
            errors.append(f"route {route.task_id} references unknown skill {route.skill_id}")
        if not (root / route.fragment).is_file():
            errors.append(f"missing fragment: {route.fragment}")
        routed_fragments.add(route.fragment)
        unknown = set(route.commands) - set(PUBLIC_COMMANDS)
        if unknown:
            errors.append(f"route {route.task_id} has non-public or unknown commands: {sorted(unknown)}")
        routed_commands.update(route.commands)
        unknown_caps = set(route.capabilities) - set(capability_commands)
        if unknown_caps:
            errors.append(f"route {route.task_id} has unknown capabilities: {sorted(unknown_caps)}")
        selected = set().union(*(capability_commands[c] for c in route.capabilities if c in capability_commands))
        missing_contract = set(route.commands) - selected
        if missing_contract:
            errors.append(f"route {route.task_id} commands lack capability coverage: {sorted(missing_contract)}")
        for ref in route.references:
            if not (root / ref).is_file():
                errors.append(f"route {route.task_id} references missing {ref}")

    expected_fragments = {_relative_path(p, root) for p in (root / "static" / "fragments" / "task").glob("*.md")}
    if expected_fragments - routed_fragments:
        errors.append(f"fragment routing mismatch: missing={sorted(expected_fragments - routed_fragments)}")
    if routed_commands != set(PUBLIC_COMMANDS):
        errors.append(f"command routing mismatch: missing={sorted(set(PUBLIC_COMMANDS) - routed_commands)}")
    if set(PUBLIC_COMMANDS) | set(DEPRECATED_ALIASES) != set(COMMANDS):
        errors.append("registry COMMANDS union mismatch")
    return errors


def _validate_content_index(root: Path, manifest: ManifestIndex) -> List[str]:
    indexed = set(manifest.always_load) | {v for _, v in manifest.on_demand}
    for route in manifest.routes:
        indexed.add(route.fragment)
        indexed.update(route.references)
    content_files = {
        _relative_path(p, root)
        for d in ("static", "references")
        for p in (root / d).rglob("*.md")
    }
    errors: List[str] = []
    if content_files - indexed:
        errors.append(f"unindexed content files: {sorted(content_files - indexed)}")
    for rel in sorted(indexed):
        if rel.startswith(("static/", "references/")) and not (root / rel).is_file():
            errors.append(f"indexed content is missing: {rel}")
    oversized = [(_relative_path(p, root), _line_count(p)) for p in sorted((root / "references").rglob("*.md")) if _line_count(p) > 180]
    if oversized:
        errors.append(f"oversized reference files: {oversized}")
    return errors


def _validate_fragment_sections(root: Path) -> List[str]:
    required = ("## 触发条件", "## 排除条件", "## 前置条件", "## 决策流程", "## 命令", "## 输出合同", "## 停止与降级", "## 附件")
    errors: List[str] = []
    for path in sorted((root / "static" / "fragments" / "task").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        positions = [text.find(h) for h in required]
        missing = [h for h, pos in zip(required, positions) if pos < 0]
        if missing:
            errors.append(f"{_relative_path(path, root)} missing standard sections: {missing}")
        elif positions != sorted(positions):
            errors.append(f"{_relative_path(path, root)} standard sections are out of order")
    return errors


def _validate_cases(root: Path, manifest: ManifestIndex) -> Tuple[List[str], Dict[str, int]]:
    cases = _all_cases(root / "evals" / "skill-routing-cases.json")
    routes = manifest.route_map()
    errors: List[str] = []
    ids = [c.get("id") for c in cases]
    if len(ids) != len(set(ids)):
        errors.append("routing case ids must be unique")
    counts = {"positive": 0, "negative": 0, "ambiguous": 0}
    for case in cases:
        kind = _case_kind(case)
        if kind not in counts:
            errors.append(f"routing case {case.get('id')} has unknown kind {kind}")
            continue
        counts[kind] += 1
        if not case.get("should_trigger"):
            continue
        route = routes.get(case.get("task"))
        if route is None:
            errors.append(f"routing case {case.get('id')} has unknown task {case.get('task')}")
            continue
        if case.get("skill") != route.skill_id:
            errors.append(f"routing case {case.get('id')} skill mismatches manifest ({case.get('skill')} != {route.skill_id})")
        if case.get("fragment") != route.fragment:
            errors.append(f"routing case {case.get('id')} fragment mismatches manifest")
        if case.get("command") not in route.commands:
            errors.append(f"routing case {case.get('id')} command mismatches manifest")
    for kind, minimum in (("positive", 24), ("negative", 12), ("ambiguous", 12)):
        if counts.get(kind, 0) < minimum:
            errors.append(f"routing case count for {kind} is {counts.get(kind, 0)}, expected >= {minimum}")
    return errors, counts


def _validate_independent_evaluation(root: Path) -> List[str]:
    path = root / "evals" / "results" / "architecture-independent-summary.json"
    if not path.is_file():
        return ["independent routing evaluation summary is missing"]
    summary = json.loads(path.read_text(encoding="utf-8"))
    errors: List[str] = []
    if summary.get("independent_evaluator") is not True:
        errors.append("routing evaluation is not independent")
    cases_data = json.loads((root / "evals" / "skill-routing-cases.json").read_text(encoding="utf-8"))
    expected_cases = len(cases_data.get("cases", [])) + len(cases_data.get("extended_cases", []))
    if summary.get("cases") != expected_cases:
        errors.append(f"independent routing evaluation must cover {expected_cases} cases")
    for field, minimum in (
        ("trigger_accuracy", 1.0),
        ("skill_accuracy", 1.0),
        ("fragment_accuracy", 1.0),
        ("command_or_clarification_accuracy", 0.9),
    ):
        if summary.get(field, 0) < minimum:
            errors.append(f"independent routing {field} is below {minimum}")
    inputs = summary.get("inputs") or {}
    current = {
        "skills_sha256": compute_skills_sha256(root / "skills"),
        "cases_sha256": _text_sha256(root / "evals" / "skill-routing-cases.json"),
        "rubric_sha256": _text_sha256(root / "evals" / "README.md"),
    }
    for key, digest in current.items():
        if inputs.get(key) != digest:
            errors.append(f"independent routing input is stale: {key}")
    result_path = root / str(summary.get("artifact", ""))
    if not result_path.is_file():
        errors.append("independent routing result artifact is missing")
    elif summary.get("results_sha256") != _text_sha256(result_path):
        errors.append("independent routing result hash mismatch")
    return errors


def validate_repository(root: Path = ROOT) -> ValidationReport:
    errors: List[str] = []
    manifest = load_manifest(root / "manifest.yaml")
    capability_commands = _capabilities(root)
    errors.extend(_validate_subskills(root, manifest))
    errors.extend(_validate_host_manifests(root))
    errors.extend(_validate_routes(root, manifest, capability_commands))
    errors.extend(_validate_content_index(root, manifest))
    errors.extend(_validate_fragment_sections(root))
    errors.extend(_broken_root_markdown_links(root))
    try:
        synchronize_skills(root / "manifest.yaml", root, check=True)
    except GeneratedIndexError as exc:
        errors.append(str(exc))
    case_errors, case_counts = _validate_cases(root, manifest)
    errors.extend(case_errors)
    errors.extend(_validate_independent_evaluation(root))
    context = context_statistics(root, manifest)
    stats = {
        "tasks": len(manifest.routes),
        "commands": len(PUBLIC_COMMANDS),
        "deprecated_aliases": len(DEPRECATED_ALIASES),
        "total_commands": len(COMMANDS),
        "capabilities": len(capability_commands),
        "routing_cases": sum(case_counts.values()),
        "positive_cases": case_counts["positive"],
        "negative_cases": case_counts["negative"],
        "ambiguous_cases": case_counts["ambiguous"],
        **context,
    }
    return ValidationReport(errors=tuple(errors), stats=stats)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    report = validate_repository(args.root.resolve())
    print(json.dumps({
        "status": "success" if report.ok else "error",
        "errors": list(report.errors),
        "stats": dict(report.stats),
    }, ensure_ascii=False, indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
