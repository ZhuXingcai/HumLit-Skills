import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from humlit.cli.registry import COMMANDS, DEPRECATED_ALIASES, PUBLIC_COMMANDS  # noqa: E402
from humlit.core.workflows import WORKFLOW_TEMPLATES  # noqa: E402


CONTRACT = ROOT / "evals" / "capability-contract.json"
ALLOWED_MATURITY = {
    "stable_offline",
    "conditional_live",
    "conditional_desktop",
    "agent_assisted",
    "experimental",
}
ALLOWED_MECHANISM = {"implemented", "experimental"}
ALLOWED_BEHAVIORAL = {
    "offline_smoke_verified",
    "offline_and_unit_verified",
    "conditional_live_fixture_only",
    "manual_desktop_canary_required",
    "measured",
}


def _contract():
    data = json.loads(CONTRACT.read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    return data


def test_capability_contract_is_complete_and_actionable():
    data = _contract()
    capabilities = data["capabilities"]

    assert len({item["id"] for item in capabilities}) == len(capabilities)
    covered_commands = set()
    covered_aliases = set()
    for item in capabilities:
        assert item["maturity"] in ALLOWED_MATURITY, item["id"]
        assert item["mechanism_status"] in ALLOWED_MECHANISM, item["id"]
        assert item["behavioral_evidence"] in ALLOWED_BEHAVIORAL, item["id"]
        assert item["when_to_use"], item["id"]
        assert item["when_not_to_use"], item["id"]
        assert item["inputs"], item["id"]
        assert item["output_contract"], item["id"]
        assert item["failure_modes"], item["id"]
        assert item["smoke"], item["id"]
        assert item["known_exclusions"], item["id"]
        assert isinstance(item["transport_limits"], str) and item["transport_limits"].strip(), item["id"]
        assert isinstance(item["maximum_licensed_claim"], str) and item["maximum_licensed_claim"].strip(), item["id"]
        snap = item["measured_snapshot"]
        assert isinstance(snap, dict) and "artifact" in snap and "note" in snap, item["id"]
        if item["behavioral_evidence"] == "measured":
            assert snap.get("date") and snap.get("model_family") and snap.get("sample_size"), item["id"]
        assert set(item["commands"]).issubset(PUBLIC_COMMANDS), item["id"]
        aliases = item.get("deprecated_aliases", [])
        assert set(aliases).issubset(DEPRECATED_ALIASES), item["id"]
        covered_commands.update(item["commands"])
        covered_aliases.update(aliases)

    assert covered_commands == set(PUBLIC_COMMANDS)
    assert covered_aliases == set(DEPRECATED_ALIASES)
    assert (covered_commands | covered_aliases) == set(COMMANDS)


def test_experimental_and_agent_assisted_boundaries_are_explicit():
    capabilities = _contract()["capabilities"]
    by_id = {item["id"]: item for item in capabilities}

    base = by_id["base_search"]
    assert base["maturity"] == "experimental"
    assert base["opt_in_only"] is True

    # Dynamic assertion covering all agent_assisted capabilities (incl. peer_review_rebuttal)
    agent_assisted = [item for item in capabilities if item["maturity"] == "agent_assisted"]
    assert len(agent_assisted) >= 6
    assert "peer_review_rebuttal" in {item["id"] for item in agent_assisted}
    for item in agent_assisted:
        assert item["human_or_agent_completion_required"] is True, item["id"]


def test_removed_citation_suggestion_is_not_advertised_as_executable_workflow():
    assert "citation_suggestion" not in WORKFLOW_TEMPLATES

    env_source = (SRC / "humlit" / "cli" / "env_cmd.py").read_text(encoding="utf-8")
    assert '"citation_suggestion": {' not in env_source
