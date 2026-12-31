#!/usr/bin/env python3
"""Orthogonal invariant checks: 5-way public command lockstep, CI floors, and CAPABILITY_MATRIX.md."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Set


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from generate_skill_index import load_manifest  # noqa: E402
from humlit.cli.registry import PUBLIC_COMMANDS  # noqa: E402
from smoke_test import OFFLINE_CHECKS  # noqa: E402


MATRIX_PATH = ROOT / "docs" / "CAPABILITY_MATRIX.md"


def _extract_readme_commands(readme_path: Path) -> Set[str]:
    text = readme_path.read_text(encoding="utf-8")
    anchor = "## 命令索引"
    start = text.find(anchor)
    if start < 0:
        return set()
    end = text.find("\n## ", start + len(anchor))
    section = text[start:] if end < 0 else text[start:end]
    found: Set[str] = set()
    for line in section.splitlines():
        if not line.startswith("| `humlit-"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2:
            found.update(re.findall(r"`([a-z][a-z0-9-]*)`", cells[1]))
    return found


def check_five_way_command_lockstep(root: Path = ROOT) -> List[str]:
    """Verify public commands agree across registry, manifest, 4 sub-skills, capability-contract, and README."""
    errors: List[str] = []
    reg_cmds = set(PUBLIC_COMMANDS)

    manifest = load_manifest(root / "manifest.yaml")
    manifest_cmds = {cmd for route in manifest.routes for cmd in route.commands}
    if manifest_cmds != reg_cmds:
        errors.append(f"manifest vs registry public command mismatch: diff={sorted(manifest_cmds ^ reg_cmds)}")

    skill_cmds: Set[str] = set()
    for skill in manifest.skills:
        sp = root / "skills" / skill.skill_id / "SKILL.md"
        if not sp.is_file():
            errors.append(f"missing sub-skill SKILL.md: {skill.skill_id}")
            continue
        text = sp.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("| `") and not line.startswith("| 任务"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cells) >= 4:
                    skill_cmds.update(re.findall(r"`([a-z][a-z0-9-]*)`", cells[3]))
    if skill_cmds != reg_cmds:
        errors.append(f"sub-skills SKILL.md vs registry mismatch: diff={sorted(skill_cmds ^ reg_cmds)}")

    contract = json.loads((root / "evals" / "capability-contract.json").read_text(encoding="utf-8"))
    contract_cmds = {cmd for item in contract.get("capabilities", []) for cmd in item.get("commands", [])}
    if contract_cmds != reg_cmds:
        errors.append(f"capability-contract vs registry mismatch: diff={sorted(contract_cmds ^ reg_cmds)}")

    readme_cmds = _extract_readme_commands(root / "README.md")
    if readme_cmds != reg_cmds:
        errors.append(f"README command table vs registry mismatch: diff={sorted(readme_cmds ^ reg_cmds)}")

    return errors


def render_capability_matrix(root: Path = ROOT) -> str:
    contract = json.loads((root / "evals" / "capability-contract.json").read_text(encoding="utf-8"))
    lines = [
        "# HumLit Skills Capability Claim Ceiling Matrix",
        "",
        "> Auto-generated from `evals/capability-contract.json` (schema v2) by `scripts/verify_invariants.py --render-capability-matrix`. Do not edit manually.",
        "",
        "| Capability | Maturity | Commands | Behavioral Evidence | Maximum Licensed Claim | Key Exclusions |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in contract.get("capabilities", []):
        cmds = ", ".join(f"`{c}`" for c in item["commands"])
        excl = "; ".join(item["known_exclusions"]).replace("|", r"\|")
        claim = str(item["maximum_licensed_claim"]).replace("|", r"\|")
        lines.append(
            f"| `{item['id']}` | `{item['maturity']}` | {cmds} | `{item['behavioral_evidence']}` | {claim} | {excl} |"
        )
    lines.extend([
        "",
        "## Evidence Boundary Notes",
        "",
        "- `offline_smoke_verified` / `offline_and_unit_verified` denote deterministic local verification only; they do not claim cross-family LLM Judge scores unless `measured_snapshot.date` and `model_family` are populated.",
        "- `conditional_live_fixture_only` and `manual_desktop_canary_required` depend on live upstream services or local desktop browser + lawful institutional access.",
    ])
    return "\n".join(lines) + "\n"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def check_baselines_and_snapshots(root: Path = ROOT, *, require_layer23: bool = True) -> List[str]:
    errors: List[str] = []
    floors = json.loads((root / "evals" / "ci-baselines.json").read_text(encoding="utf-8")).get("floors", {})
    manifest = load_manifest(root / "manifest.yaml")
    cases_data = json.loads((root / "evals" / "skill-routing-cases.json").read_text(encoding="utf-8"))
    routing_total = len(cases_data.get("cases", [])) + len(cases_data.get("extended_cases", []))
    contract = json.loads((root / "evals" / "capability-contract.json").read_text(encoding="utf-8"))
    caps = contract.get("capabilities", [])
    test_files = len(list((root / "tests").glob("test_*.py")))

    if len(manifest.skills) < floors.get("min_subskills", 4):
        errors.append(f"subskills {len(manifest.skills)} < floor {floors['min_subskills']}")
    if len(manifest.routes) < floors.get("min_tasks", 14):
        errors.append(f"tasks {len(manifest.routes)} < floor {floors['min_tasks']}")
    if len(PUBLIC_COMMANDS) > floors.get("max_public_commands", 32):
        errors.append(f"public commands {len(PUBLIC_COMMANDS)} > ceiling {floors['max_public_commands']}")
    if len(caps) < floors.get("min_capabilities", 19):
        errors.append(f"capabilities {len(caps)} < floor {floors['min_capabilities']}")
    if routing_total < floors.get("min_routing_cases", 64):
        errors.append(f"routing cases {routing_total} < floor {floors['min_routing_cases']}")
    if len(OFFLINE_CHECKS) < floors.get("min_offline_smoke_chains", 9):
        errors.append(f"offline smoke chains {len(OFFLINE_CHECKS)} < floor {floors['min_offline_smoke_chains']}")
    if test_files < floors.get("min_test_files", 55):
        errors.append(f"test files {test_files} < floor {floors['min_test_files']}")

    for item in caps:
        art = (item.get("measured_snapshot") or {}).get("artifact")
        if not art or not (root / art).exists():
            errors.append(f"capability {item['id']} measured_snapshot.artifact missing: {art}")

    if require_layer23:
        adv_path = root / "evals" / "adversarial" / "cases.json"
        if not adv_path.is_file():
            errors.append("missing Layer 2 evals/adversarial/cases.json")
        else:
            adv_count = len(json.loads(adv_path.read_text(encoding="utf-8")).get("cases", []))
            if adv_count < floors.get("min_adversarial_cases", 18):
                errors.append(f"adversarial cases {adv_count} < floor {floors['min_adversarial_cases']}")
        scen_path = root / "evals" / "agent_smoke" / "scenarios.json"
        if not scen_path.is_file():
            errors.append("missing Layer 3 evals/agent_smoke/scenarios.json")
        else:
            sc_count = len(json.loads(scen_path.read_text(encoding="utf-8")).get("scenarios", []))
            if sc_count < floors.get("min_agent_smoke_scenarios", 6):
                errors.append(f"agent smoke scenarios {sc_count} < floor {floors['min_agent_smoke_scenarios']}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--render-capability-matrix", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--skip-layer23", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    matrix_path = root / "docs" / "CAPABILITY_MATRIX.md"
    rendered = render_capability_matrix(root)

    if args.render_capability_matrix:
        _atomic_write(matrix_path, rendered)
        print(json.dumps({"status": "success", "rendered": str(matrix_path)}, ensure_ascii=False))
        return 0

    errors: List[str] = []
    errors.extend(check_five_way_command_lockstep(root))
    errors.extend(check_baselines_and_snapshots(root, require_layer23=not args.skip_layer23))
    if not matrix_path.is_file():
        errors.append("docs/CAPABILITY_MATRIX.md is missing (run --render-capability-matrix)")
    else:
        current = matrix_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if current != rendered:
            errors.append("docs/CAPABILITY_MATRIX.md is out of date with evals/capability-contract.json")

    print(json.dumps({"status": "success" if not errors else "error", "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
