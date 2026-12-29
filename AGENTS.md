# Orchestra repository guidance

This file applies across sessions. Keep it limited to standing repository conventions, verification commands, and safety boundaries. Never put a session's target, goal, assigned project directory or worktree, task list, or progress here. Keep those in the session brief, Hermes `/goal`, and task list as appropriate. Open the authorized checkout through the session or workspace rather than assigning it in this file.

## Work in the right layer

- `engine/`: policy, audit transactions, workflow rules, and Hermes adapters.
- `dashboard/` and `desktop/`: preserve the shared store and REST contract.
- `skills/workflow/`: keep one on-demand entry; don't inject a model catalog eagerly.

Use the [work setup guide](docs/work-setup.md) to distinguish repository guidance from session controls. Follow applicable repository guidance even for a small edit.

## Verify and hand off

- Inspect changes with `python -B -m scripts.project_workflow scope --repo .`. Use `python -B -m scripts.verification_plan` for advisory check selection.
- For an unfamiliar checkout, use the [repository doctor](docs/harness.md#inspect-an-unfamiliar-git-checkout) before running the project's commands. Use an explicit trusted manifest for the [local check suite](docs/harness.md#run-a-project-check-suite).
- Run `python -B scripts/verify.py` before reporting a pass. Use the [isolated host checks](docs/harness.md) for routing, registration, authentication, or loader changes. Never test against the live profile. Name skipped and blocked checks.
- When editing model-visible schemas or the bundled skill, run the pinned context-budget lane. Keep payload validation at the receiving boundary; don't raise the budget to fit duplicate guidance.
- Bind proof to the exact candidate. Use the [handoff](docs/handoff.md) to find the evidence and map index. Keep raw prompts and private configuration out of the checkout.
- Use synthetic aliases and settings in source, fixtures, and public diagrams. Keep private policy exports and trial evidence outside the repository or in ignored local directories. Review both the export and its reachable Git history before publishing. Do not push development refs that contain private test data, even if the current tree is clean; export a reviewed tree with no private history or data.

Operators own route eligibility. Only authorized configured fallbacks can route. A hook is not a sandbox. Installation, activation, and publication require separate authorization.
