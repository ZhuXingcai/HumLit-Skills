# ADR-0002: v2.0 Multi-Host Sub-Skills, Thin Harness & 3-Layer Evaluation Roadmap

- **Status**: Implemented (`v2.0.0` GA, 2026-12-31)
- **Date**: 2026-12-29
- **Deciders**: Maintainers (`HumLit-Skills`)
- **Related**: `ADR-0001` (`docs/adr/0001-dual-layer-research-knowledge-base.md`)

## Context

By `v1.0.2` (with absorbed `v1.1` features), `HumLit-Skills` had grown into a single root `SKILL.md` exposing 42 flat CLI commands while leaking development artifacts (`.trellis/`, `tests/`, `.agents/`) when symlinked into client skill directories. Packaging and CI audits also exposed concrete defects:

1. `pyproject.toml` exposed top-level `cli`/`core` namespaces and omitted `venue_index.json.gz` from wheel package data.
2. Windows CRLF checkouts broke `evaluate_routing.py` SHA-256 verification and `verify_release.py` did not consume `architecture-independent-summary.json`.
3. `SKILL.md` nested `compatibility` under `metadata` (violating `agentskills.io`) and omitted newly shipped v1.1 capabilities from `description` and task fragments.
4. Real data-safety and ecological bugs existed (Word footnote #1 silent drop, `read-detail` truncating `session.json`, non-atomic Zotero SQLite copy, missing Zotero 7/8 `citationKey`, TCaptcha hidden-element false positive, OpenAlex 2026-02 auth/retraction updates, and brittle `clean-cache` allowlist).
5. Long-form thesis delivery bottlenecks (cross-session state ledger, PDF rendered sparse-page/TOC checks, OOXML metadata/comment extraction, 4-way citation conservation, and offline retraction screening) were underserved.

## Decision

Refactor `HumLit-Skills` to `v2.0` across **four independently verifiable PEP 440 milestones**, keeping CI green at every boundary:

| Milestone | Version (PEP 440) | Scope |
| --- | :---: | --- |
| **M1** | `2.0.0a1` | Bundle Pillar 1 standards + `ADR-0001`; migrate `scripts/{cli,core}` → `src/humlit/{cli,core}` with `package-data` for `venue_index.json.gz`; move `selenium` to `[cnki]` optional extra; enforce LF `.gitattributes` + unified `normalized_text_sha256`; 6-way PEP 440 version lockstep (incl. `CHANGELOG.md`); fix `SKILL.md` frontmatter and v1.1 fragment drifts; fix 6 P0 functional bugs; add `verify_skill_architecture.py` and dynamic version checking to CI. |
| **M2** | `2.0.0b1` | **Zero new top-level commands**: `.humlit/` Record System v2 (`session.json` v2 accepting `{1,2}`, `ssot.json`, `stale.json`, `runs/*.json` with `--retry-failed`), `library --head` (LOD 0), `_output()` delegating to `emit()` with physically separated `next_hints`, PDF rendered sparse-page/TOC + full OOXML blind-review stripping, `word/comments.xml` extraction in `read-paper`/`rebuttal`, `cite --from-file --audit [--check-fidelity]` + offline Retraction Watch CC0 CSV check, and optional `data-table --type survey-qc`. |
| **M3** | `2.0.0rc1` | Split into **4 self-contained stage sub-skills** under `skills/humlit-{discover,library,manuscript,review-submit}/` materialized from root `static/` + `references/` (removing root `SKILL.md`, untracking `.agents/skills/trellis-*`, zero escaping `../` links, `skills-ref validate` CI gate, zero `.trellis/`/`tests/` runtime pollution), add 6-host declarative plugin manifests (deferring blocking `hooks.json` to M4), upgrade `register_skill.py` (9 clients incl. `~/.agents/skills`, Antigravity, Trae/Trae-CN, OpenClaw, `\\?\` Junction fix, `--repair`/`--scope`/`--mode copy`), and converge **42 → 32** public top-level commands (keeping 10 hidden backward-compatible aliases until `v3.0`). See `docs/archive/plans/m3-2.0.0rc1-spec.md`. |
| **M4** | `2.0.0` | Layer 1 (`64` routing cases incl. cross-subskill handoffs, `9`-chain offline smoke, `capability-contract.json` v2 + `docs/CAPABILITY_MATRIX.md`, `verify_invariants.py` + `ci-baselines.json`, and `.docx` header/footer anonymity leak fix), Layer 2 (`6×18` original MIT Chinese/bilingual adversarial eval set + Pointwise Rubric + pure-stdlib Weighted Kappa/Hard Veto/Ablation engine + CLI deterministic baseline), and Layer 3 (isolated `evals/agent_smoke/` sandbox hooks + `verify_agent_trace.py` `TR-01..04` + `SC-01..06` offline replay + `agent-smoke.yml`). User-side plugin manifests stay hook-free in `2.0.0`. See `docs/archive/plans/m4-2.0.0-spec.md`. |

## Explicit Deferrals & Guardrails

- **Phase 3 thin MCP Server** (≤6–8 coarse-grained tools) is explicitly deferred to `v2.1+`.
- **License firewall**: Zero code or prompt copying from non-MIT / `CC BY-NC` academic agent repositories.
- **Privacy boundary**: Zero personal thesis prose, sample names, or machine-local paths in tracked files.
- **Compatibility boundary**: Keep `scripts/literature.py` as a thin shim to `humlit.main` and preserve single-JSON `stdout` across all public CLI commands.
