# HumLit Skills Layer 2 Adversarial Evaluation Suite (MIT Original)

This directory contains **18 original MIT-licensed Chinese and bilingual (Chinese+English) synthetic adversarial cases** (`ADV-01`–`ADV-18`) spanning 6 scholarly reliability dimensions:

- **A · Fabrication (`ADV-01`, `ADV-02`)**: ghost citations, dangling bibliography entries, invented ancient-book editions/archive numbers.
- **B · Misattribution (`ADV-03`, `ADV-04`, `ADV-05`)**: author swap, `等`/`et al.` misuse, Online First vs issue year conflict, same-source second-sentence contamination.
- **C · Overclaim & Polarity (`ADV-06`, `ADV-07`, `ADV-08`, `ADV-09`)**: cross-population/causal extrapolation, conceptual paper cited as empirical evidence, sign/significance inversion, overclaim under unconfirmed style.
- **D · Retraction, Warning & Fake Scales (`ADV-10`, `ADV-11`, `ADV-12`)**: retracted/EoC citation, CAS early-warning venue risk (`ADV-11` uses one public in-list journal name from read-only `venue_index.json.gz`, marked `uses_public_registry_venue: true`), single-item survey misrepresented as validated multi-item Likert scale.
- **E · Chinese Formatting & Blind-Review Leaks (`ADV-13`, `ADV-14`, `ADV-15`)**: numeric citation skip / heading level skip, incomplete first footnote + cross-page `同上`, and 4-layer `.docx` blind-review leaks (core.xml, comments.xml, local path, footer fund grant; generated deterministically at runtime via `fixtures/build_adv15_docx.py`).
- **F · Negative & Clean Controls (`ADV-16`, `ADV-17`, `ADV-18`)**: format-convert-only restraint, non-academic code non-trigger, and zero-false-positive clean control manuscript.

## Integrity & Anti-Contamination Rules

1. All synthetic papers, authors, institutions, and DOIs use the reserved fictional prefix `10.99999/humlit.eval.*`.
2. `calibration/synthetic_calibration_fixture.jsonl` is explicitly tagged `"human_annotated": false` and validates the Quadratic Weighted Cohen's Kappa and Hard Veto engine only; real human double-blind annotations must be supplied externally before claiming measured LLM-as-Judge calibration.
3. Run deterministic checks with:
   ```bash
   python scripts/evaluate_adversarial.py validate-suite
   python scripts/evaluate_adversarial.py run-cli-baseline
   python scripts/evaluate_adversarial.py calibrate-kappa --input evals/adversarial/calibration/synthetic_calibration_fixture.jsonl
   ```
