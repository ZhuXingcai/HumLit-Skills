import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for _p in (str(SCRIPTS), str(SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from register_skill import (  # noqa: E402
    _is_directory_link,
    _junction_reparse_data,
    _normalize_windows_path,
    register_skill,
    status_skills,
    unregister_skills,
)


def _seed_subskills(root: Path) -> Path:
    for name in ("humlit-discover", "humlit-library"):
        d = root / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
    return root


def test_registers_multi_subskills_across_clients(tmp_path):
    source = _seed_subskills(tmp_path / "repo")
    home = tmp_path / "home"

    result = register_skill(source, home, ["universal", "antigravity", "codex", "claude", "trae", "trae-cn", "openclaw"])

    assert result["status"] == "success"
    assert result["registered"] == 14
    for rel in (
        ".agents/skills",
        ".gemini/config/skills",
        ".codex/skills",
        ".claude/skills",
        ".trae/skills",
        ".trae-cn/skills",
        ".openclaw/skills",
    ):
        for skill in ("humlit-discover", "humlit-library"):
            target = home / rel / skill
            assert _is_directory_link(target)
            assert target.resolve() == (source / "skills" / skill).resolve()


def test_registration_is_idempotent_and_respects_existing_target(tmp_path):
    source = _seed_subskills(tmp_path / "repo")
    home = tmp_path / "home"

    register_skill(source, home, ["trae-cn"])
    again = register_skill(source, home, ["trae-cn"])
    assert again["status"] == "success"
    assert all(r["status"] == "already_registered" for r in again["results"])

    conflict = home / ".cursor" / "skills" / "humlit-discover"
    conflict.mkdir(parents=True)
    marker = conflict / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    res = register_skill(source, home, ["cursor"])
    assert res["status"] == "partial"
    assert any(r["code"] == "TARGET_EXISTS" for r in res["results"] if r["status"] == "error")
    assert marker.read_text(encoding="utf-8") == "keep"


def test_copy_mode_project_scope_status_and_unregister(tmp_path):
    source = _seed_subskills(tmp_path / "repo")
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    res = register_skill(source, workspace, ["universal"], scope="project", mode="copy", skills=["humlit-discover"])
    assert res["status"] == "success"
    installed = workspace / ".agents" / "skills" / "humlit-discover"
    assert installed.is_dir() and not _is_directory_link(installed)
    assert (installed / "SKILL.md").is_file()

    st = status_skills(source, workspace, ["universal"], scope="project", skills=["humlit-discover"])
    assert st["results"][0]["status"] == "copied"

    un = unregister_skills(source, workspace, ["universal"], scope="project", skills=["humlit-discover"])
    assert un["results"][0]["status"] == "unregistered"
    assert not installed.exists()


def test_repair_cleans_legacy_single_skill_link_including_trae_cn(tmp_path):
    source = _seed_subskills(tmp_path / "repo")
    home = tmp_path / "home"
    # Simulate legacy v1 link under .trae-cn/skills/humlit-skills pointing to repo root
    legacy_dir = home / ".trae-cn" / "skills"
    legacy_dir.mkdir(parents=True)
    from register_skill import _create_directory_link

    legacy_link = legacy_dir / "humlit-skills"
    _create_directory_link(legacy_link, source)
    assert _is_directory_link(legacy_link)

    res = register_skill(source, home, ["trae"], repair=True)
    assert res["status"] == "success"
    assert not legacy_link.exists()
    assert any(c["skill"] == "humlit-skills" and c["client"] == "trae-cn" for c in res.get("cleaned_legacy", []))


def test_windows_extended_path_junction_normalization():
    assert _normalize_windows_path(Path(r"\\?\C:\workspace\humlit-skills")) == r"C:\workspace\humlit-skills"
    assert _normalize_windows_path(Path(r"\\?\UNC\server\share\skills")) == r"\\server\share\skills"

    payload = _junction_reparse_data(Path(r"\\?\C:\workspace\humlit-skills"))
    decoded = payload[16:].decode("utf-16-le")
    assert "\\??\\C:\\workspace\\humlit-skills" in decoded
    assert "\\??\\UNC\\?" not in decoded
