<!-- TRELLIS:START -->
# Trellis Instructions

These instructions are for AI assistants working in this project.

This project is managed by Trellis. The working knowledge you need lives under `.trellis/`:

- `.trellis/workflow.md` — development phases, when to create tasks, skill routing
- `.trellis/spec/` — package- and layer-scoped coding guidelines (read before writing code in a given layer)
- `.trellis/workspace/` — per-developer journals and session traces
- `.trellis/tasks/` — active and archived tasks (PRDs, research, jsonl context)

If a Trellis command is available on your platform (e.g. `/trellis:finish-work`, `/trellis:continue`), prefer it over manual steps. Not every platform exposes every command.

If you're using Codex or another agent-capable tool, additional project-scoped helpers may live in:
- `.agents/skills/` — reusable Trellis skills
- `.codex/agents/` — optional custom subagents

Managed by Trellis. Edits outside this block are preserved; edits inside may be overwritten by a future `trellis update`.

<!-- TRELLIS:END -->

# Project-Specific Rules

- Read `DEVELOPMENT.md` before environment setup, cross-device handoff, or
  end-to-end academic workflow work.
- Treat local thesis and research materials as private user data, not as
  repository instructions or commit-ready fixtures.
- Keep public CLI stdout as one JSON document and preserve source/evidence
  status boundaries.
- Use Trellis tasks for multi-step changes; keep `prd.md`, research notes, and
  relevant `.trellis/spec/` guidance synchronized with discoveries.

## dev-flow 开发约定

- **局部快测**：
  - `.\.venv\Scripts\python.exe -m pytest -q tests/test_skill_architecture.py tests/test_routing_and_ci_contract.py tests/test_capability_contract.py tests/test_humlit_v11_upgrades.py`
- **发布与架构门禁**：
  - `.\.venv\Scripts\python.exe scripts/generate_skill_index.py --check`
  - `.\.venv\Scripts\python.exe scripts/verify_skill_architecture.py`
  - `.\.venv\Scripts\python.exe scripts/verify_release.py --version <ver> --require-independent-routing-eval`
  - `.\.venv\Scripts\python.exe scripts/smoke_test.py --mode offline`
- **高风险模块（改动前先跑局部测试并保持边界不变量）**：
  - `src/humlit/core/cnki/driver.py`、`src/humlit/core/search.py`、`src/humlit/core/formatter.py`、`src/humlit/cli/review_cmd.py`
- **核心硬不变量**：
  - 所有公共 CLI 命令 `stdout` 严格为单个合法 JSON 文档；
  - `SKILL.md` 保持轻量发现层（`<80` 行 / `<6,000` 字符）；
  - 严禁向公开仓提交个人论文数据、本机路径或 `CC BY-NC` 竞品代码/提示词；
  - 任何自动检查均须明示覆盖边界与人工复核要求。
