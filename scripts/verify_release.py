#!/usr/bin/env python3
"""Fail-fast release checks for HumLit Skills (multi-subskill v2.0+)."""

from __future__ import annotations

import argparse
import importlib
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from evaluate_routing import compute_skills_sha256  # noqa: E402
from generate_skill_index import load_manifest  # noqa: E402
from humlit.cli._common import __version__  # noqa: E402
from humlit.cli.registry import COMMANDS, DEPRECATED_ALIASES, PUBLIC_COMMANDS  # noqa: E402
from humlit.core._integrity import normalized_text_sha256  # noqa: E402

_PEP440_RE = r"[0-9]+(?:\.[0-9]+)+(?:(?:a|b|rc)[0-9]+)?"


def pep440_to_semver(version: str) -> str:
    match = re.match(r"^([0-9]+(?:\.[0-9]+)+)(a|b|rc)([0-9]+)$", version)
    if match:
        return f"{match.group(1)}-{match.group(2)}.{match.group(3)}"
    return version


def _routing_cases() -> list:
    data = json.loads((ROOT / "evals" / "skill-routing-cases.json").read_text(encoding="utf-8"))
    return list(data.get("cases", [])) + list(data.get("extended_cases", []))


def _version_from(pattern: str, path: Path) -> str:
    match = re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE)
    if not match:
        raise AssertionError(f"version not found in {path}")
    return match.group(1)


def verify_versions(expected: str) -> None:
    expected_semver = pep440_to_semver(expected)
    manifest = load_manifest(ROOT / "manifest.yaml")
    versions = {
        "runtime": __version__,
        "manifest.yaml": _version_from(rf'^version:\s*"?({_PEP440_RE})"?\s*$', ROOT / "manifest.yaml"),
        "pyproject.toml": _version_from(rf'^version\s*=\s*"({_PEP440_RE})"\s*$', ROOT / "pyproject.toml"),
        "literature.py": _version_from(rf"\(v({_PEP440_RE})\)", SCRIPTS / "literature.py"),
        "CHANGELOG.md": _version_from(rf"^##\s+({re.escape(expected)})\b", ROOT / "CHANGELOG.md"),
    }
    for skill in manifest.skills:
        sp = ROOT / "skills" / skill.skill_id / "SKILL.md"
        versions[f"skills/{skill.skill_id}/SKILL.md"] = _version_from(
            rf'^\s+version:\s*"?({_PEP440_RE})"?\s*$', sp
        )

    mismatches = {name: val for name, val in versions.items() if val != expected}

    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    semver_files = {
        ".claude-plugin/plugin.json": json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version"),
        ".claude-plugin/marketplace.json:metadata": marketplace.get("metadata", {}).get("version"),
        ".cursor-plugin/plugin.json": json.loads((ROOT / ".cursor-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version"),
        "plugin.json": json.loads((ROOT / "plugin.json").read_text(encoding="utf-8")).get("version"),
        "gemini-extension.json": json.loads((ROOT / "gemini-extension.json").read_text(encoding="utf-8")).get("version"),
    }
    for idx, plugin_entry in enumerate(marketplace.get("plugins") or []):
        if isinstance(plugin_entry, dict) and "version" in plugin_entry:
            semver_files[f".claude-plugin/marketplace.json:plugins[{idx}]"] = plugin_entry.get("version")
    for name, val in semver_files.items():
        if val != expected_semver:
            mismatches[name] = f"{val} (expected {expected_semver})"

    if mismatches:
        raise AssertionError(f"version mismatch: expected {expected} / {expected_semver}, got {mismatches}")


def verify_identity() -> str:
    manifest_text = (ROOT / "manifest.yaml").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    setup = (ROOT / "setup.md").read_text(encoding="utf-8")
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")

    if (ROOT / "SKILL.md").exists():
        raise AssertionError("legacy root SKILL.md must be removed in multi-subskill layout")

    required = {
        "manifest.yaml": "name: humlit-skills",
        "pyproject.toml": 'name = "humlit-skills"',
        "console command": 'humlit = "humlit.main:main"',
        "setup repository": "ZhuXingcai/HumLit-Skills",
        "MIT license": "MIT License",
        "HumLit copyright": "HumLit Skills Contributors",
    }
    observed = {
        "manifest.yaml": manifest_text,
        "pyproject.toml": pyproject,
        "console command": pyproject,
        "setup repository": setup,
        "MIT license": license_text,
        "HumLit copyright": license_text,
    }
    missing = [label for label, marker in required.items() if marker not in observed[label]]
    if missing:
        raise AssertionError(f"HumLit identity contract missing: {missing}")

    manifest = load_manifest(ROOT / "manifest.yaml")
    for skill in manifest.skills:
        skill_text = (ROOT / "skills" / skill.skill_id / "SKILL.md").read_text(encoding="utf-8")
        if f"name: {skill.skill_id}" not in skill_text:
            raise AssertionError(f"missing skill identity in skills/{skill.skill_id}/SKILL.md")

    if (ROOT / "docs" / "superpowers").exists():
        raise AssertionError("internal superpowers plans must not be published")
    if (ROOT / "NOTICE").exists():
        raise AssertionError("standalone project must not publish a lineage notice")
    verify_standalone_identity()
    return "humlit-skills"


def verify_standalone_identity() -> None:
    old_brand = "Scholar" + " Kit"
    old_slug = "scholar" + "-kit"
    old_owner = "lott" + "shin"
    removed_score = "quality" + "_score"
    env_prefix = "SCHOLAR"
    removed_env = {
        f"{env_prefix}_{suffix}"
        for suffix in (
            "REQUEST_INTERVAL", "CACHE_TTL_DAYS", "MAILTO", "SAVE_DIR",
            "BROWSER", "BATCH_WINDOW_SIZE", "CNKI_DIRECT_DOMAINS",
            "DRIVER_PATH", "DEBUG_PORT", "KIT_NO_STEALTH", "SKIP_NETWORK_CHECK",
        )
    }
    forbidden = {old_brand.casefold(), old_slug, old_owner, removed_score}
    tracked = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT
    ).decode("utf-8").split("\0")
    violations = []
    for relative in filter(None, tracked):
        if relative == "LICENSE":
            continue
        path = ROOT / relative
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        folded = text.casefold()
        markers = sorted(marker for marker in forbidden if marker in folded)
        markers.extend(name for name in removed_env if name in text)
        if markers:
            violations.append({"path": relative, "markers": markers})
    if violations:
        raise AssertionError(f"standalone identity contains removed compatibility markers: {violations}")


def verify_router() -> None:
    manifest = load_manifest(ROOT / "manifest.yaml")
    manifest_text = (ROOT / "manifest.yaml").read_text(encoding="utf-8")
    skill_texts = {
        s.skill_id: (ROOT / "skills" / s.skill_id / "SKILL.md").read_text(encoding="utf-8")
        for s in manifest.skills
    }
    for case in _routing_cases():
        if not case["should_trigger"]:
            continue
        skill_id = case.get("skill")
        fragment = case["fragment"]
        command = case["command"]
        if skill_id not in skill_texts:
            raise AssertionError(f"unknown or missing skill for case {case['id']}: {skill_id}")
        if not (ROOT / fragment).is_file():
            raise AssertionError(f"missing fragment: {fragment}")
        if fragment not in manifest_text:
            raise AssertionError(f"fragment not routed in manifest: {fragment}")
        if command not in PUBLIC_COMMANDS:
            raise AssertionError(f"non-public or unregistered command in routing case {case['id']}: {command}")
        if f"`{command}`" not in skill_texts[skill_id]:
            raise AssertionError(f"command {command} missing from skills/{skill_id}/SKILL.md")


def _sha256(path: Path) -> str:
    return normalized_text_sha256(path)


def verify_routing_evaluation(expected: str, *, require_independent: bool = False) -> str:
    results_dir = ROOT / "evals" / "results"
    candidates = [
        results_dir / f"v{expected}-independent-summary.json",
        results_dir / "architecture-independent-summary.json",
        results_dir / f"v{expected}-summary.json",
    ]
    summary_path = next((p for p in candidates if p.exists()), None)
    if summary_path is None:
        raise AssertionError(f"no routing evaluation summary found for {expected}")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    if not summary.get("independent_evaluator"):
        if require_independent:
            raise AssertionError(
                "independent routing evaluation is required; the available artifact is self-review only"
            )
        return "self_review_only"

    evaluator = summary.get("evaluator") or {}
    if not all(evaluator.get(f) for f in ("provider", "model", "run_id")):
        raise AssertionError("independent evaluator provenance is incomplete")
    if not summary.get("evaluated_at"):
        raise AssertionError("independent evaluator timestamp is missing")
    if not summary.get("request_sha256") or not summary.get("results_sha256"):
        raise AssertionError("independent evaluator artifact hashes are missing")

    inputs = summary.get("inputs") or {}
    current_hashes = {
        "skills_sha256": compute_skills_sha256(ROOT / "skills"),
        "cases_sha256": _sha256(ROOT / "evals" / "skill-routing-cases.json"),
        "rubric_sha256": _sha256(ROOT / "evals" / "README.md"),
    }
    mismatches = {
        k: {"expected": v, "artifact": inputs.get(k)}
        for k, v in current_hashes.items()
        if inputs.get(k) != v
    }
    if mismatches:
        raise AssertionError(f"independent routing evaluation inputs are stale: {mismatches}")
    return "independent_verified"


def verify_capability_contract() -> int:
    data = json.loads((ROOT / "evals" / "capability-contract.json").read_text(encoding="utf-8"))
    if data.get("schema_version") != 2:
        raise AssertionError("unsupported capability contract schema (expected 2)")
    required = {
        "id", "maturity", "commands", "when_to_use", "when_not_to_use",
        "inputs", "output_contract", "failure_modes", "smoke",
        "mechanism_status", "behavioral_evidence", "known_exclusions",
        "transport_limits", "maximum_licensed_claim", "measured_snapshot",
    }
    covered = set()
    covered_aliases = set()
    capabilities = data.get("capabilities", [])
    for capability in capabilities:
        missing = required - set(capability)
        if missing:
            raise AssertionError(f"capability {capability.get('id')} missing fields: {sorted(missing)}")
        unknown = set(capability["commands"]) - set(PUBLIC_COMMANDS)
        if unknown:
            raise AssertionError(f"capability {capability['id']} has non-public commands: {sorted(unknown)}")
        aliases = set(capability.get("deprecated_aliases", []))
        if aliases - set(DEPRECATED_ALIASES):
            raise AssertionError(f"capability {capability['id']} has unknown aliases: {sorted(aliases - set(DEPRECATED_ALIASES))}")
        covered.update(capability["commands"])
        covered_aliases.update(aliases)
    if covered != set(PUBLIC_COMMANDS):
        raise AssertionError(f"capability contract public command mismatch: missing={sorted(set(PUBLIC_COMMANDS) - covered)}")
    if covered_aliases != set(DEPRECATED_ALIASES):
        raise AssertionError(f"capability contract alias mismatch: missing={sorted(set(DEPRECATED_ALIASES) - covered_aliases)}")
    return len(capabilities)


def verify_dependency_contract() -> None:
    for path in (ROOT / "pyproject.toml", SCRIPTS / "requirements.txt", SCRIPTS / "requirements.lock"):
        if "pypdf" not in path.read_text(encoding="utf-8").lower():
            raise AssertionError(f"pdf-meta dependency missing from {path}")


def verify_smoke_evidence(expected: str) -> None:
    path = ROOT / "evals" / "results" / f"v{expected}-e2e-smoke.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != expected:
        raise AssertionError(f"smoke evidence version mismatch: {data.get('version')}")
    if data.get("offline", {}).get("status") != "success":
        raise AssertionError("offline smoke evidence is not successful")
    if data.get("test_suite", {}).get("failed") != 0:
        raise AssertionError("smoke evidence records failing tests")


def verify_command_help() -> None:
    for command, module_name in COMMANDS.items():
        module = importlib.import_module(module_name)
        if not hasattr(module, "add_parser"):
            raise AssertionError(f"{module_name} has no add_parser")
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "literature.py"), command, "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            raise AssertionError(f"{command} --help failed: {result.stderr}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--require-independent-routing-eval", action="store_true")
    args = parser.parse_args()
    verify_versions(args.version)
    project_name = verify_identity()
    verify_router()
    routing_evaluation = verify_routing_evaluation(
        args.version,
        require_independent=args.require_independent_routing_eval,
    )
    capability_count = verify_capability_contract()
    verify_dependency_contract()
    verify_smoke_evidence(args.version)
    verify_command_help()
    print(json.dumps({
        "status": "success",
        "project": project_name,
        "version": args.version,
        "public_commands": len(PUBLIC_COMMANDS),
        "deprecated_aliases": len(DEPRECATED_ALIASES),
        "commands": len(COMMANDS),
        "capabilities": capability_count,
        "routing_evaluation": routing_evaluation,
        "routing_cases": len(_routing_cases()),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
