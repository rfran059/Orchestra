# Delegation billing canary implementation plan

**Goal:** Rehearse the held-out protocol’s timing and charge-attribution check without dispatching agents.

**Architecture:** A checkout-only verifier joins coordinator request records to an independently exported, operator-normalized USD ledger. The coordinator window includes delivery and grading. The verifier neither fetches a ledger nor launches agents, and cannot prove that supplied files came from their claimed sources.

**Spec:** [Delegation evaluation](../../delegation-evaluation.md), and the operator’s frozen `heldout-v1/protocol.md`.

## Constraints

- Do not read credentials, connect to models, change Hermes configuration, or modify the frozen cases.
- Require one parent and at least one child, a single monotonic clock window, and exact request coverage in the ledger. Never infer dollars from model rates or tokens. Synthetic input cannot count as observed evidence.

## Implementation

- [x] Add `tests/test_delegation_canary.py` with a successful synthetic join and refusals for missing or duplicated attempts, estimate/credit/unknown charges, mixed windows, boolean amounts, incomplete clocks and observations outside the coordinator window.
- [x] Run `python -B -m unittest discover -s tests -p test_delegation_canary.py` and confirm the missing verifier is the failure.
- [x] Add `scripts/delegation_canary.py`: `verify_capture(capture, ledger, *, synthetic)` returns totals or raises `InvalidEvaluation`; `main` reads bounded duplicate-key-checked JSON, prints a report, and returns 2 for invalid input.
- [x] Add a sample input pair and explain the CLI’s limited proof in `docs/delegation-evaluation.md`. Run the CLI on the fixture and verify no observed result is produced.
- [x] Run the portable suite.

Before a paid canary, confirm that the provider can supply settled request-level USD or equivalent independently attributable settled evidence. Obtain a spend ceiling from the operator. These are not covered by the synthetic lane.
