import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from generate_skill_index import (  # noqa: E402
    GeneratedIndexError,
    ManifestError,
    load_manifest,
    synchronize_skills,
)


def _seed_mini_repo(root: Path) -> Path:
    (root / "static" / "core").mkdir(parents=True)
    (root / "static" / "fragments" / "task").mkdir(parents=True)
    (root / "references").mkdir(parents=True)
    (root / "static" / "core" / "python-discovery.md").write_text("# Discovery\n", encoding="utf-8")
    (root / "static" / "core" / "output-rules.md").write_text(
        "# Output\nSee [errors](../../references/error-codes.md).\n",
        encoding="utf-8",
    )
    (root / "static" / "fragments" / "task" / "search.md").write_text(
        "# Search\nSee [errors](../../../references/error-codes.md).\n",
        encoding="utf-8",
    )
    (root / "references" / "error-codes.md").write_text("# Errors\n", encoding="utf-8")
    manifest = root / "manifest.yaml"
    manifest.write_text(
        """
name: humlit-skills
schema_version: 2
version: "2.0.0rc1"
always_load:
  - static/core/python-discovery.md
  - static/core/output-rules.md
skills: {
  "humlit-discover": {
    "display_name": "HumLit Discover",
    "short_description": "检索",
    "default_prompt": "帮我搜论文",
    "description": "Search papers.",
    "compatibility": "Python >=3.9",
    "routes": ["search"],
    "core": ["static/core/python-discovery.md", "static/core/output-rules.md"],
    "extra_references": ["references/error-codes.md"]
  }
}
routing: {
  "search": {
    "skill": "humlit-discover",
    "triggers": ["搜索文献"],
    "exclusions": ["通用网页搜索"],
    "fragment": "static/fragments/task/search.md",
    "commands": ["search"],
    "capabilities": ["public_api_search"],
    "references": ["references/error-codes.md"]
  }
}
on_demand:
  error-codes: references/error-codes.md
""".lstrip(),
        encoding="utf-8",
    )
    return manifest


def test_synchronize_skills_materializes_self_contained_tree(tmp_path):
    manifest = _seed_mini_repo(tmp_path)

    assert synchronize_skills(manifest, tmp_path) is True
    assert synchronize_skills(manifest, tmp_path) is False
    assert synchronize_skills(manifest, tmp_path, check=True) is False

    skill_md = (tmp_path / "skills" / "humlit-discover" / "SKILL.md").read_text(encoding="utf-8")
    assert "name: humlit-discover" in skill_md
    assert "references/tasks/search.md" in skill_md
    search_copy = (
        tmp_path / "skills" / "humlit-discover" / "references" / "tasks" / "search.md"
    ).read_text(encoding="utf-8")
    assert "../docs/error-codes.md" in search_copy
    assert "../../../" not in search_copy
    assert (tmp_path / "skills" / "humlit-discover" / "agents" / "openai.yaml").is_file()


def test_synchronize_skills_check_rejects_drift_and_orphans(tmp_path):
    manifest = _seed_mini_repo(tmp_path)
    synchronize_skills(manifest, tmp_path)

    orphan = tmp_path / "skills" / "humlit-discover" / "orphan.md"
    orphan.write_text("stray", encoding="utf-8")
    with pytest.raises(GeneratedIndexError, match="orphan"):
        synchronize_skills(manifest, tmp_path, check=True)

    # Re-sync cleans orphans automatically
    assert synchronize_skills(manifest, tmp_path) is True
    assert not orphan.exists()

    # Mutating a generated file triggers drift failure
    skill_md = tmp_path / "skills" / "humlit-discover" / "SKILL.md"
    skill_md.write_text("drifted\n", encoding="utf-8")
    with pytest.raises(GeneratedIndexError, match="stale"):
        synchronize_skills(manifest, tmp_path, check=True)


def test_load_manifest_rejects_incomplete_route(tmp_path):
    manifest = _seed_mini_repo(tmp_path)
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text.replace('"commands": ["search"],', '"commands": [],'), encoding="utf-8")

    with pytest.raises(ManifestError, match="commands"):
        load_manifest(manifest)
