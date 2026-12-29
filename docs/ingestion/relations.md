# Source relationships and adoption

## How the sources relate

| Source | Primary contribution | What it needs from another source |
|---|---|---|
| pstack | Independent verification, effort ceilings, decision ledger | Needs a machine-checked record to avoid verdict-as-evidence; mstack supplies the record shape |
| mstack | Four-state, scope-bound evidence records; stale detection; prove-test | Needs an independent verifier to prevent self-verdict; pstack and gstack supply it |
| gstack | Base-branch authority, digest-bound approvals and receipts, measured escalation | Needs a trustworthy record layer; its runtime caps were weaker than its docs |
| astack | Actor-separated authority, artifact binding, context and word budgets | Needs a structured operator surface instead of prose grants; pstack/mstack/gstack supply mechanics |
| Orchestrate (local) | Operator visibility and live configuration panel | Needs bounded schema/evidence rules from upstream concepts |

## Adopted by Orchestra (current code)

1. **Four-state verdicts bound to exact state:** `engine/workflow.py` requires `pass | fail | not_verified | blocked`; `engine/workflow_store.py` binds operator checks and approvals to exact `artifact` (64-hex digest) and `revision`; a changed artifact clears evidence; a policy-change stale run is refused.
2. **Role separation:** the model tool exposes no operator/actor/attestation parameter; model actions are limited; only the operator surface records checks and approves; only the trusted host may record a host outcome.
3. **Bounded configuration:** `engine/policy.py` rejects unknown fields, URL/credential-shaped values, unsafe identifiers and out-of-range values; aliases are explicit provider/model chains; routing defaults disabled; unknown role chains are rejected; no network discovery in policy.
4. **Bounded admissions:** `engine/state.py` checks vision, context and rolling usage within one immediate SQLite transaction; admission caps are explicit; failure refuses instead of selecting an unlisted fallback; events store metadata only.
5. **Queryable operator panel:** Desktop reads normalized, bounded server data; settings changes use CAS revision save and verified readback; drafts survive refresh and stale drafts are locked.
6. **Small runtime surface:** one tool schema, one skill, and optional per-task routing fields; no bundled skill catalog.

## Deferred or rejected

- Automatic model escalation and multi-model councils: no measured solve-rate/cost evidence and upstream caps diverged from docs.
- Formal-methods defaults and mandatory TLA+/Lean proofs: reserved for genuinely high-consequence concurrency, not ordinary work.
- Third-party skill/plugin catalogs and client builds: would add context and maintenance cost without measured benefit.
- Natural-language grant parsing: structured operator CLI/API actions are used instead.
- Repository side-effect automation (push/merge/delete): out of scope for this plugin; Hermes and Git protections still govern those actions.

## Open verification before activation

The [checkout harness](../harness.md) runs project checks without adding always-loaded skill text. Local checks exercise policy parity, failure injection, real-React rendering, and Hermes plugin-host IPC. A disposable native Desktop trial verified authenticated save/readback with routing off. See [progress and evidence](../progress.md#disposable-native-desktop-trial) for the tested scope and the checks still open before live activation.
