# HumLit Skills — Multi-Host Install Guide

You are an AI agent. Follow these steps to install HumLit Skills (`v2.0.0rc1+`, 4 stage sub-skills backed by the shared `humlit` CLI).

## 1. Install the Shared Python CLI (`humlit`)

Resolve a Python 3.9+ interpreter (prefer `uv`, `$PYTHON`, Windows `py -3`, `python3`, `python`):

```bash
# Recommended isolated install (full offline + CNKI desktop support)
uv tool install --from "git+https://github.com/ZhuXingcai/HumLit-Skills.git" "humlit-skills[all]"

# Or from a local checkout
<python> -m pip install -r <repo_path>/scripts/requirements.lock
<python> -m pip install --no-deps <repo_path>
```

Verify the CLI:

```bash
humlit --version
humlit check --fix
```

## 2. Install the 4 Stage Sub-Skills (`humlit-discover`, `humlit-library`, `humlit-manuscript`, `humlit-review-submit`)

Choose the method matching your host:

- **Universal / Codex / Cursor / Antigravity / Gemini CLI (`npx skills`)**:
  ```bash
  npx skills add ZhuXingcai/HumLit-Skills
  ```
- **Claude Code Plugin Marketplace**:
  ```bash
  claude plugin marketplace add ZhuXingcai/HumLit-Skills
  claude plugin install humlit@humlit-skills
  ```
- **Pure Python / Offline Multi-Host Registration (`register_skill.py` v2)**:

  | Client flag | User Global Path | Project Scope (`--scope project`) |
  |-------------|------------------|-----------------------------------|
  | `universal` | `~/.agents/skills/humlit-*` | `.agents/skills/humlit-*` |
  | `antigravity` | `~/.gemini/config/skills/humlit-*` | `.agents/skills/humlit-*` |
  | `codex` | `~/.codex/skills/humlit-*` | `.codex/skills/humlit-*` |
  | `claude` | `~/.claude/skills/humlit-*` | `.claude/skills/humlit-*` |
  | `cursor` | `~/.cursor/skills/humlit-*` | `.cursor/skills/humlit-*` |
  | `gemini` | `~/.gemini/skills/humlit-*` | `.agents/skills/humlit-*` |
  | `trae` | `~/.trae/skills/humlit-*` | `.trae/skills/humlit-*` |
  | `trae-cn` | `~/.trae-cn/skills/humlit-*` | `.trae/skills/humlit-*` |
  | `openclaw` | `~/.openclaw/skills/humlit-*` | `skills/humlit-*` |

  ```bash
  <python> <repo_path>/scripts/register_skill.py \
    --source <repo_path> --client universal --client claude --repair
  ```

  - Add `--mode copy` on non-NTFS / restricted drives.
  - Add `--skill humlit-discover` to install only a subset.
  - Upgrading from `v1.x` / `2.0.0b1`: `--repair` automatically removes legacy `humlit-skills` single-skill links (including `.trae-cn`) pointing to this repo without touching unrelated directories.
  - Check or remove with `--status` / `--unregister`.

## 3. Ready

Tell the user:
"HumLit Skills（4 阶段子 Skill + `humlit` CLI）安装完成！开启新会话后，直接说'帮我搜论文'或'检查这篇论文格式'即可使用。"
