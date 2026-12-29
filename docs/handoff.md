# Orchestra work handoff

Use this guide to resume a session or hand a candidate to another maintainer. Start with the [system diagram](architecture.svg) for the routing and workflow boundaries, then open the [operator guide](operator.md) for the relevant control.

## Resume in the owning chat

- Keep standing project conventions in [`AGENTS.md`](../AGENTS.md). Keep the requested outcome, scope, and exact worktree in the session brief.
- Use Hermes' native goal and task list for acceptance criteria and progress. Read back the goal in the owning chat before reusing it. If the host doesn't expose the goal control, record the gap rather than editing the session store or creating a scheduler.
- Record the next actionable task, known blockers, and decisions that still need approval. A green Judge verdict does not replace the owner decision. Routing-only work does not require a new plan, but it cannot bypass an existing plan or scaffold hold.

## Record evidence against the exact source

| Record | What to include |
| --- | --- |
| Source | Worktree and exact commit/tree, or an explicit note that the checkout is dirty. |
| Verification | Executed commands and results, skipped or blocked checks, and the host isolation mode. Fixture checks are not live provider or native Desktop proof. |
| Approval | Exact plan or artifact version, applicable Judge result, and separate owner approval. Record pending decisions as pending. |
| Next action | Remaining acceptance check, missing prerequisites, and whether that action needs operator authorization. |

For a committed range, [render a checkout handoff](four-stack-workflow.md#render-a-checkout-handoff) from explicit results and decisions. The report presents evidence; it doesn't authenticate it. Keep private logs, settings, and detailed development maps outside the published checkout.

## Verify a candidate and rehearse installation separately

1. Run the [exact-candidate gate](harness.md#verify-an-exact-candidate-and-keep-its-evidence-together) and keep the archive, receipt, and logs together. Check the commit and tree on transfer.
2. With separate approval, use the [supervised trial checklist](supervised-trial.md#session-first-acceptance) in a disposable Hermes installation. Read back written settings and verify the owning-chat behavior before relying on it. Pause routing explicitly for settings-only checks: it defaults to on.
3. Treat production installation, routing activation, rollback rehearsal, and publication as separate decisions. Do not publish operator policy or development history containing private test data.
