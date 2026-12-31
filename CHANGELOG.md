# Changelog

## 2.0.0

Milestone M4 GA (`docs/adr/0002-v2-multihost-thin-harness.md` & `docs/archive/plans/m4-2.0.0-spec.md`):

- **Layer 1 · Routing Expansion, Capability Contract v2 & Invariant Gates**:
  - Expanded `evals/skill-routing-cases.json` from 49 to 64 cases across all 32 public commands, negative controls, and ambiguous clarification boundaries; verified by independent read-only semantic routing evaluation (`evals/results/architecture-independent-summary.json`).
  - Upgraded `evals/capability-contract.json` to `schema_version: 2` (`mechanism_status`, `behavioral_evidence`, `known_exclusions`, `transport_limits`, `maximum_licensed_claim`, `measured_snapshot`), auto-generated `docs/CAPABILITY_MATRIX.md`, and added `evals/ci-baselines.json` + `scripts/verify_invariants.py` enforcing 5-way public command lockstep and monotonic CI floors.
  - Hardened `src/humlit/core/ooxml_audit.py` to scan `word/header*.xml`, `word/footer*.xml`, `word/footnotes.xml`, and `word/endnotes.xml` for anonymity leaks (grant numbers, self-identifying institutions, author info labels, and named acknowledgments).
- **Layer 2 · 6×18 MIT Chinese/Bilingual Adversarial Eval Suite**:
  - Added `evals/adversarial/` (18 cases across 6 academic integrity & Chinese blind-review dimensions with reserved `10.99999/humlit.eval.*` DOIs, runtime `.docx` builder, synthetic calibration fixture, and `rubric.json` with 4 Hard Veto redlines).
  - Added pure-stdlib `scripts/evaluate_adversarial.py` (`validate-suite`, `run-cli-baseline` catching 6/6 deterministic adversarial fixtures with 0 FP on clean control `ADV-18`, `score`, `calibrate-kappa`, `compute_ablation_delta`, `merge_pairwise_swap`, `check_rhetoric_invariance`, `prepare-judge`).
- **Layer 3 · Isolated Agent Smoke & 4 Trace Redlines (`TR-01..TR-04`)**:
  - Added `evals/agent_smoke/` (`scenarios.json` `SC-01..SC-06`, isolated harness-only hooks `pre_tool_guard.py`, `post_tool_audit.py`, `stop_delivery_gate.py`, and `run_offline_replay.py`) plus zero-trust `scripts/verify_agent_trace.py` and `.github/workflows/agent-smoke.yml`.
  - Kept user-facing 6-host plugin manifests free of blocking global `hooks.json` in `2.0.0`.

## 2.0.0rc1

Milestone M3 (`docs/adr/0002-v2-multihost-thin-harness.md` & `docs/archive/plans/m3-2.0.0rc1-spec.md`):

- **Four Self-Contained Stage Sub-Skills & Zero Runtime Pollution**:
  - Materialized `skills/humlit-{discover,library,manuscript,review-submit}/` from root `static/` + `references/` via `scripts/generate_skill_index.py` (with rewritten internal relative links, zero escaping `../` links, zero broken links, and `--check` full-tree drift/orphan detection).
  - Removed root `SKILL.md` to prevent 1+4 duplicate skill discovery; untracked `.agents/skills/trellis-*` via `.gitignore`; split `rebuttal` into `static/fragments/task/rebuttal.md` (14 routes) and switched core instructions/retry commands to the installed `humlit` console script.
- **CLI Surface Convergence (42 → 32 Public Commands + 10 Hidden Aliases until `v3.0`)**:
  - Split `src/humlit/cli/registry.py` into `PUBLIC_COMMANDS` (32) and `DEPRECATED_ALIASES` (10), keeping `COMMANDS` (42) for full compatibility; updated `humlit.main` so `--help` renders only the 32 public commands while deprecated aliases execute normally and emit `_harness.deprecated_alias` without breaking single-JSON `stdout`.
  - Converged `format-profile`, `review-rubric`, `journal-profile`, `cite-source-template`, `qual-codebook-template`, `theory-catalog`, `detail` (`read-detail --url`), `projects` (`library --list-projects`), `pdf-meta` (`read-paper --meta/--quality`), and `batch-download` (`download` + `_download_batch.py` split); updated `hints.py`, `ledger.py` (legacy `batch-download` checkpoint compatibility), and `capability-contract.json`.
- **Six-Host Declarative Manifests & `register_skill.py` v2**:
  - Added `.claude-plugin/{plugin,marketplace}.json`, `.cursor-plugin/plugin.json`, root `plugin.json` (Antigravity), `gemini-extension.json`, 4x `skills/humlit-*/agents/openai.yaml` (Codex), and `agentskills.io`-compliant flat string metadata.
  - Upgraded `scripts/register_skill.py` with 9 client roots (`universal`, `antigravity`, `codex`, `claude`, `cursor`, `gemini`, `trae`, `trae-cn`, `openclaw`), Windows `\\?\` / `\\?\UNC\` Junction fix, `--scope`, `--mode copy`, `--skill`, `--status`, `--unregister`, and `--repair` (cleaning legacy `humlit-skills` links across `.trae-cn`).
- **Multi-Subskill Gates, Independent Routing & CI Compliance**:
  - Upgraded `verify_skill_architecture.py`, `verify_release.py` (PEP 440 ↔ SemVer lockstep across all sub-skills and plugin manifests), `evaluate_routing.py`, `smoke_test.py` (8 public chains + deprecated-alias compatibility chain), and added a `skill-compliance` CI job running pinned `skills-ref validate` on Python 3.11+.

## 2.0.0b1

Milestone M2 (`docs/adr/0002-v2-multihost-thin-harness.md`, zero new top-level commands, stays at 42):

- **Thin Harness Core (M2.1)**:
  - Added `src/humlit/core/ledger.py`, `ledger_views.py`, and `hints.py`: Record System v2 (`session.json` v2 reading `{1,2}` with copy-on-write backup `session.v1.<ts>.bak` and `SESSION_SCHEMA_TOO_NEW` guard), `ssot.json` + cascade `stale.json`, `runs/<run_id>.json` checkpoints, LOD 0 `library --head`, throttled trailing `next_hints` (`<=3`, edge-flip, `auto|envelope|stderr|none`), and opt-in `HUMLIT_MAX_STDOUT_BYTES` overflow spill to `.humlit/tmp/`.
  - Extended `library` (`--head`, `--set-intent`, `--screen`, `--status`, `--add-root`, `--scan-local`, `--ssot-set`, `--deprecate`, `--stale`, `--resolve-stale`, `--conflicts`), `batch-search`/`batch-download`/`read-detail` (`--retry-failed`), `pdf-meta --quality`, and `clean-cache` protecting `.humlit/data/` while cleaning `.humlit/tmp/`.
- **Delivery, Blind-Review & Native Word Comments (M2.2)**:
  - Added `src/humlit/core/ooxml_audit.py`, `ooxml_sanitize.py`, and `pdf_audit.py`: threaded `comments.xml` + `commentsExtended.xml` anchor extraction (`read-paper --comments-json`, single-file `rebuttal --from-docx-comments`), `field_depth` Zotero/EndNote/NoteExpress field protection in `patch-docx` (with `--unlink-fields` override), non-destructive `format-apply --strip-metadata` with Zero-Leak post-scan, `format-check --render-pdf --check-ssot`, and `journal-check --check-ssot` + OOXML leak merging.
- **Citation Conservation, Retractions & Survey QC (M2.3–M2.4)**:
  - Added `src/humlit/core/retractions.py` (offline Retraction Watch CC0 CSV with `Reinstatement` override) and `src/humlit/core/citation_audit.py` (`cite --from-file --audit [--check-fidelity] [--retraction-csv]`, offline without requiring a session).
  - Added `src/humlit/core/survey_qc.py` (`data-table --type survey-qc` straightlining, attention check, group balance, Cronbach's alpha/CITC with explicit R/Mplus boundary note).
  - Expanded `scripts/smoke_test.py --mode offline` from 5 to 8 end-to-end chains.

## 2.0.0a1

Milestone M1 of the `v2.0` architecture refactor (`docs/adr/0002-v2-multihost-thin-harness.md`):

- **Packaging & Namespace**: Migrated `scripts/cli/` and `scripts/core/` into `src/humlit/{cli,core}` (keeping `scripts/literature.py` as a backward-compatible shim), fixed `top_level.txt` to expose only `humlit`, added `[tool.setuptools.package-data]` so `venue_index.json.gz` ships inside wheels, moved `selenium` to optional `[cnki]`/`[all]`/`[dev]` extras, and added `src/**` triggers to `platform-adversarial.yml`.
- **Cross-Platform Integrity & CI Gates**: Added `.gitattributes` LF line-ending contract, unified `normalized_text_sha256` across `evaluate_routing.py`, `verify_release.py`, and `verify_skill_architecture.py`, enforced `newline="\n"` on index/JSON writers, fixed portable artifact paths, expanded `verify_release.py` to 6-way PEP 440 version lockstep (including `CHANGELOG.md`) consuming `architecture-independent-summary.json`, un-hardcoded the 48-case routing limit, and added `verify_skill_architecture.py`, dynamic version verification, and wheel asset checking to `ci.yml`.
- **Spec & Documentation Sync**: Moved `compatibility` to a top-level string in `SKILL.md`, added top-level `license: MIT`, quoted `metadata.version`, exposed v1.1 capabilities in `SKILL.md` `description`, and synced `search.md`, `journal-fit.md`, `download.md`, and `core-journals.md`. Added Pillar 1 official academic standards (`references/standards/*.md`) and `ADR-0001`/`ADR-0002`.
- **P0 Functional Bugfixes**:
  - Fixed `docx_cmd.py` skipping Word's first user footnote (`id="1"`) and `type="normal"`.
  - Fixed `cnki_cmd.py` `read-detail --top-n` truncating unpicked papers from `session.json`.
  - Upgraded `zotero.py` to SQLite Online Backup API snapshots, native Zotero 7/8 `citationKey`, `fieldsCombined`, `creatorTypes`, `deletedCollections`, and user-library isolation.
  - Hardened `cnki/driver.py` captcha visibility check (bounding rect/computed style) and made the legacy hardcoded User-Agent opt-in.
  - Bounded `paths.py` upward `.humlit/` discovery to the enclosing Git repo (with `HUMLIT_STATE_DIR` override) and isolated `env_cmd.py` `clean-cache --all` from ledger files/dirs.
  - Added OpenAlex `OPENALEX_API_KEY` Bearer header support, `is_retracted` field propagation, and guard against `filter=is_retracted:false`.

## Unreleased

### Local Library, Long-Document Slicing, Offline Venue Screening & Writing Tools

- Add `zotero` command (`scripts/core/zotero.py`): zero-dependency read-only SQLite snapshot reader (never locks a running Zotero client, never writes back) with collection filtering and local PDF attachment mapping into `.humlit` project sessions.
- Add long-document TOC & chapter slicing (`scripts/core/sections.py`): `read-paper` gains `--numbered`, `--toc`, `--section`, `--max-chars`, and PDF text-layer extraction (with explicit `observability` boundaries); `read-detail` gains `--toc`, `--section`, `--max-chars`, and offline local PDF extraction.
- Add offline international core & CAS Early Warning screening (`scripts/core/venues.py` + `scripts/core/data/venue_index.json.gz`, 30,300+ ISSN): `search` supports `--exclude-warning` and international `--core` tokens (`SCI`, `SSCI`, `AHCI`, `ESCI`, `CCF-A/B/C`); `journal-check` supports optional `--journal-name` offline index signals.
- Upgrade `cite` and `export` (`scripts/core/formatter.py`): add `gbt7714-author-year`, `chinese-econ`, pure-ASCII BibTeX citekeys, `--indices`, `--from-file`, `--rewrite-output`, `--bibtex-output`, and `--in-text`.
- Add `data-table` and `rebuttal` commands (`scripts/core/research_tools.py`, `scripts/cli/research_cmd.py`): deterministic summary/correlation/regression/comparison tables (Markdown, LaTeX `booktabs`, Word three-line `.docx`) and structured peer-review comment parsing with manuscript `[Pn]` anchor linking and `patch-docx` templates.

### CNKI Advanced Retrieval

- Add `--condition` (repeatable, up to 10), `--professional`, `--match` and
  `--cross-language` to `search`; `batch-search` gains `--match` and
  `--cross-language`. Existing arguments keep their behavior.
- Add `retrieval` to the JSON payload: requested vs applied conditions,
  `verified`, the submitted professional expression, and `total_hits`.
- Add `references/search/cnki-advanced-retrieval.md` (concept-group method,
  field and match-mode selection, iteration strategy, anti-patterns) and
  `references/search/cnki-professional-syntax.md` (official CNKI professional
  search grammar).

### Behavior Change (intentional)

- Structured conditions are compiled into a CNKI professional-search expression
  and executed on the professional search page
  (`/kns8s/AdvSearch?type=expert`). Live verification showed the advanced-search
  form uses custom dropdowns with no native `<select>`, so programmatic filling
  could not reliably set field/logic/match controls; the professional page is a
  single textarea that can be written and read back.
- `AND`/`OR`/`NOT` share the same precedence in professional search, so `或者`/
  `不含` are compiled with explicit parentheses against the neighbouring
  condition. Without this, `A AND B OR C` evaluates left-to-right.
- The submitted expression is read back after results render and compared with
  the request; a mismatch returns `CNKI_RETRIEVAL_MISMATCH`. When readback is
  impossible, `retrieval.verified` is `null` rather than claiming success.
- Verified-empty result pages now report `retrieval.total_hits = 0`. CNKI's real
  empty page reads `抱歉，暂无数据，请稍后重试。`, so `请稍后重试` can no longer
  veto an explicit "暂无数据" marker — otherwise a legitimate 0-hit query was
  misreported as an unusable page.
- Local WebDriver connections now bypass `HTTP_PROXY`/`HTTPS_PROXY` by adding
  loopback hosts to `NO_PROXY`. In proxied sandboxes Selenium's request to the
  local driver port was sent to the proxy, which replied `unhandled request`,
  failing every CNKI command with an unrelated-looking error.
- New error codes: `CNKI_INVALID_EXPRESSION`, `CNKI_TOO_MANY_CONDITIONS`,
  `CNKI_CONDITION_NOT_APPLIED`, `CNKI_RETRIEVAL_MISMATCH`,
  `CNKI_OPTION_SOURCE_MISMATCH`.

## 1.0.2

### CNKI First-Run Readiness

- Treat an available Selenium Manager as an on-demand driver provider instead
  of rejecting a clean machine because ChromeDriver is not cached yet.
- Preserve side-effect-free environment checks: the matching driver is
  downloaded only when a real CNKI browser operation starts.
- Return `DRIVER_MISSING` when Selenium Manager cannot provision a driver, and
  validate empty CNKI queries before network or browser startup.

### Live API Reliability

- Send the configured Semantic Scholar API key on citation-network requests.
- Propagate rate limits and source failures instead of returning an empty
  citation graph as a partial success.
- Add opt-in pytest canaries for maintained public APIs and real CNKI network
  and desktop search.

### Verification

- Verify clean-cache ChromeDriver provisioning against Chrome 151 on macOS.
- Complete a real CNKI desktop search and retain deterministic regression
  coverage for preflight, error classification, and empty-input behavior.

## 1.0.1

### macOS Desktop Detection

- Use one shared list of standard macOS Edge/Chrome application paths for
  environment checks and the CNKI browser driver.
- Preserve PATH-based browser detection for Homebrew and custom installations.
- Keep CNKI unavailable when the browser exists but no compatible driver is
  ready, instead of reporting a false-positive desktop capability.

### Verification

- Add regression coverage for standard application paths and PATH fallback.
- Re-run the full test suite, offline end-to-end smoke, live API canary, release
  verifier, and wheel installation checks.

## 1.0.0

### Standalone Project Identity

- Publish HumLit Skills as an independent project with the `humlit-skills`
  Skill and package ID and the `humlit` console command.
- Store runtime data under `.humlit` and use `HUMLIT_*` environment variables.
- Point installation and update checks to
  `ZhuXingcai/HumLit-Skills`.
- Provide one public identity across package metadata, documentation, runtime
  paths, environment variables, and release checks.

### Capability Boundaries

- Add a machine-readable contract covering every command with maturity,
  preconditions, positive/negative use cases, outputs, failures, and smoke
  evidence.
- Separate stable offline, conditional live, conditional desktop,
  Agent-assisted, and experimental capabilities in the Skill router and docs.
- Mark BASE explicit opt-in, remove it from aggregate search and fallback, and
  remove the non-functional executable citation-suggestion workflow.

### End-to-End Reliability

- Restore NSSD against its current JSON form endpoint and share the same
  implementation between sync and async search.
- Add `--source api` for the five maintained public connectors without loading
  CNKI.
- Make DOI download save a signature-verified PDF atomically, with OpenAlex OA
  fallback and an explicit `--link-only` mode.
- Add `pypdf` to runtime metadata and locked dependencies so `pdf-meta` is
  installable rather than a dormant command.

### Verification

- Add an offline artifact smoke runner for research libraries, evidence
  scaffolds, Word/PDF I/O, thesis formatting, review signals, and humanities
  tools.
- Expand scheduled live canaries to all maintained public sources, OA DOI
  resolution, and citation networks.
- Expand positive and negative routing evaluation to general office documents,
  plagiarism-percentage claims, and official editorial decisions.
