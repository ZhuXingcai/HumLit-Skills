# ADR-0001: Dual-Layer Research Knowledge Base Architecture

- **Status**: Accepted
- **Date**: 2026-12-28
- **Decision Makers**: Repository Maintainer

## Context

`HumLit-Skills` has grown from a lightweight literature search helper into an auditable academic research skill covering 13 task routes and 42 CLI commands. Continuing to evolve it from ad-hoc feature requests or LLM memory creates three recurring risks:

1. **Standard drift**: Academic citation rules (e.g., GB/T 7714-2025 taking effect 2026-07-01), thesis formatting standards, reporting checklists, and blind-review rules change on multi-year cycles and require traceable primary sources.
2. **Context bloat**: Dumping long reference manuals directly into `SKILL.md` or always-loaded fragments breaks progressive disclosure and degrades routing accuracy.
3. **License and privacy contamination**: Deep competitor teardowns (including non-MIT repositories such as CC BY-NC 4.0 projects) and real thesis writing retrospectives cannot safely live inside a public MIT-licensed repository.

## Decision

Adopt a **dual-layer research knowledge base** with strict separation of concerns:

1. **Public Repository Layer (`HumLit-Skills`)**
   - `references/standards/*.md`: Concise (`<= 180` lines each), MIT-safe summaries of official academic, publishing, and platform standards with effective dates, review dates (`refresh_due`), engineering mappings, and known gaps. Indexed in `manifest.yaml` (`on_demand` and relevant `routing.<task>.references`) so they load only when needed without changing `SKILL.md` byte budgets.
   - `docs/adr/*.md`: Lightweight Architecture Decision Records capturing the context, decision, trade-offs, and reversal conditions behind major skill upgrades.

2. **Private Maintainer Research Layer (External Personal Knowledge Base)**
   - Maintains the master research entity hub, deep architecture teardowns of peer open-source projects, raw official documentation snapshots, and de-identified lessons from real thesis/paper projects.
   - Stays physically outside the Git repository to guarantee zero privacy leakage and strict license separation.

## Hard Boundaries

- **No hoarding fast-changing library APIs**: Tutorials and API references for third-party libraries (`python-docx`, `pdfplumber`, `selenium`, `playwright`, MCP SDKs, etc.) MUST NOT be copied into either knowledge layer. Query live official documentation at implementation time; record only verified engineering constraints and pitfalls (e.g., LibreOffice vs native Word COM table pagination) in ADRs or standards notes.
- **License firewall**: Never copy source code, prompt blocks, or verbatim text from non-MIT-compatible repositories (e.g., CC BY-NC 4.0) into `HumLit-Skills`. Only abstract, independently authored design patterns and factual metadata are permitted.
- **Privacy firewall**: Never commit personal manuscripts, local filesystem paths, institutional credentials, or session artifacts into the repository.

## Four-Pillar Research Roadmap

| Pillar | Scope | Public Layer Location | Status |
| --- | --- | --- | --- |
| **Pillar 1** | Official academic & publishing standards (GB/T 7714-2025/2015, GB/T 7713.1/7713.2, Chinese humanities citation norms, JARS-Quant, PRISMA 2020, blind-review anonymity) | `references/standards/` | Accepted & Seeded (2026-12-28) |
| **Pillar 2** | External platform & desktop ecosystem contracts (CNKI, OpenAlex, Crossref, Retraction Watch, Zotero Connector, Word OOXML) | `references/standards/` & existing `references/search/` | Planned |
| **Pillar 3** | Open-source peer benchmark cards (architecture patterns, trade-offs, licenses) | External private KB only | Seeded in private KB; deep cards planned |
| **Pillar 4** | Agent Skill open specifications (`agentskills.io`, `skills-ref`) & trajectory/adversarial eval benchmarks | `references/standards/` & `evals/` | Planned |

## Consequences

### Positive
- Every future capability upgrade cites verifiable official standards rather than informal recollection.
- `SKILL.md` stays well within its context budget (68 lines / 3,701 chars at acceptance time).
- Public contributors benefit from clear official baselines and ADRs without exposing private data or risking license violations.

### Trade-offs
- Significant architectural decisions require updating both the private research hub and a concise public ADR.
- Each `references/standards/*.md` card must stay `<= 180` lines to pass `scripts/verify_skill_architecture.py` (splitting large standards into focused cards if needed).

## Reversal Conditions

Revisit this decision if `HumLit-Skills` is split into multiple standalone sub-skills/packages (in which case shared standards move into a top-level shared package or plugin docs directory).
