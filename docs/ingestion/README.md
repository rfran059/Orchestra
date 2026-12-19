# Information ingestion checkpoints

These notes preserve what was learned from each source and how the pieces relate. The read-only review ran on 2026-12-19 and pinned every source to a commit; no upstream files are bundled. Line references and constraints are summarised for design use, not copied as code.

| File | Source | Role in Orchestra |
|---|---|---|
| [pstack.md](pstack.md) | `cursor/plugins` → `pstack` | Behaviour verification, independent verifier, bounded effort |
| [mstack.md](mstack.md) | `manjunani/mstack` | Four-state evidence records and stale records |
| [gstack.md](gstack.md) | `garrytan/gstack` | Base-bound policy/receipts, context bill, measured escalation |
| [astack.md](astack.md) | `vahaah/astack` | Actor separation, context budgets, proof ladder |
| [orchestrate.md](orchestrate.md) | local legacy Orchestrate plugin | Configuration/visibility panel concepts (read-only), not source code |
| [relations.md](relations.md) | synthesis | Cross-source relationships and what Orchestra adopted or deferred |

The live honesty rule for every note: a model report is not a check record, a check record is not evidence about bytes unless an actor recorded it, an approval covers only its exact artifact digest and revision, and a design idea is not an installed feature.
