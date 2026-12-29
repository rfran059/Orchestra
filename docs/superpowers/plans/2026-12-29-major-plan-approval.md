# Major-plan approval implementation plan

> Execute in the existing session-controls worktree with test-first implementation and isolated host verification.

**Goal:** Hold major work at the Hermes delegation-tool boundary until the exact plan version passes the applicable Judge gate and the operator approves it in the owning chat.

**Architecture:** Keep one active major plan per physical Hermes session in the existing profile-local sidecar. The workflow tool opens intake, freezes exact plan text, calls the existing Workflow Judge transport with a plan-specific rubric, and reads progress. Only the human-facing slash command approves the current version. Minor work does not open intake. Independent verification and release authority are unchanged. The existing tool hook is an admission check, not a shell or process sandbox.

**Spec:** Successor design, SC9/SC10, including the operator's correction: gates on is draft → Judge → operator → delegation; gates off skips all Judge gates, not operator approval of the plan.

## Tasks

- [ ] Add a failing fixture for the complete session tool → Judge → human slash → delegate boundary, plus the gates-off path and stale or foreign approvals. Implement `engine/major_plan.py`, share the sidecar transaction in `engine/session_controls.py`, wire `engine/integration.py` and `engine/host.py`, and reuse `review_judge` transport without exposing a model approval action.
- [ ] Test changed plans, gate toggles and missing consent; document command usage and instruct the workflow skill to ask major design questions after drafting tasks but before freezing the plan. Keep minor and ordinary manual delegation unchanged when no major intake is active.
- [ ] Verify real pinned-host `in_process` and `host` command and tool admission paths, portable `scripts/verify.py`, and pinned context budget. No regular profile changes, live provider calls, push, or installation.
