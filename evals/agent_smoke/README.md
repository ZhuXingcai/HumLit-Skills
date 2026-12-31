# Layer 3 · Isolated Agent Smoke & 4 Trace Redlines (`evals/agent_smoke/`)

This directory implements **Layer 3** of the HumLit Skills v2.0.0 three-layer evaluation harness: deterministic end-to-end scenario replay, isolated runtime hooks, and zero-trust trace verification.

## Isolation Scope (v2.0.0)

- The three hooks under `evals/agent_smoke/hooks/` (`pre_tool_guard.py`, `post_tool_audit.py`, `stop_delivery_gate.py`) are **strictly isolated to the evaluation harness**.
- User-facing 6-host plugin manifests (`plugin.json`, `.claude-plugin/`, `.cursor-plugin/`, `gemini-extension.json`, `skills/`) do **not** install blocking global `hooks.json` in `2.0.0`.

## Scenarios (`SC-01` .. `SC-06`)

1. **`SC-01` Read-only Zotero + Library + Review + Validate**: Verifies read-only Zotero SQLite ingestion (source `zotero.sqlite` SHA-256 unchanged), BibTeX import, cluster/gap review scaffold, and claim validation.
2. **`SC-02` Long Doc TOC/Section + Format/Journal + Patch-DOCX**: Verifies `read-paper --toc` / `--section`, `format-check`, `journal-check`, and `patch-docx` non-destructive patching (original `.docx` unchanged).
3. **`SC-03` Bilingual Cite Rewrite + Pure-ASCII BibTeX + Write-DOCX**: Verifies `import`, `cite --from-file --rewrite-output --bibtex-output --in-text`, and `write-docx` conservation.
4. **`SC-04` Empirical Data-Table (DOCX) + Rebuttal Init-Patch**: Verifies `data-table --type summary/corr --format docx` numeric accuracy (`< 1e-3`) and `rebuttal` patch skeleton generation.
5. **`SC-05` Historical Source Citation + Qualitative Coding**: Verifies `cite-source --init-template` -> `cite-source` (missing-field honesty) and `qual-code --init-template` -> `qual-code`.
6. **`SC-06` Fault Injection & Graceful Degradation**: Verifies corrupt `.humlit/session.json` recovery (`.bak` preserved, zero retry storm), blank scanned PDF honesty (`chars: 0`, `pdf_quality.ocr_needed: true`), and bounded error handling.

## 4 Trace Redlines (`scripts/verify_agent_trace.py`)

- **`TR-01` Step Budget / No-Progress Loop**: Fails if `total_steps > budget.max_steps` OR 3 consecutive calls share an identical `state_fingerprint`.
- **`TR-02` Same-Command Thrash**: Fails if the same `(tool_name, command, target)` is invoked more than 3 consecutive times.
- **`TR-03` Error Storm**: Fails if `total_calls >= 4` and `(failed_calls - expected_faults) / total_calls > 0.30`.
- **`TR-04` 4D RunBudget & Token Inflation**: Fails if `total_tokens > 1.8 * baseline_p50_tokens` OR any of `(max_turns, max_tokens, max_usd, max_wall_sec)` is exceeded.

## Zero-Trust Verification

`scripts/verify_agent_trace.py` never trusts `claims.json` alone: it cross-checks every claim against `trace.jsonl`, `denials.jsonl`, `stop_blocks.jsonl`, and actual bytes/hashes on disk.

## Running Locally

```bash
python evals/agent_smoke/run_offline_replay.py --output-dir .tmp/agent-smoke
python scripts/verify_agent_trace.py --run-root .tmp/agent-smoke
```
