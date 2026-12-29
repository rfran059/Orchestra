# Session routing implementation plan

> **For agentic workers:** Use superpowers:subagent-driven-development or superpowers:executing-plans. Keep host, UI, and plugin-engine edits disjoint.

**Goal:** Replace the live Settings routing checkbox with a chat-only start/pause control.
**Architecture:** The plugin stores opt-in state beside its existing session controls. The host adds trusted session scope after validating model-visible task parameters. Orchestra checks that scope before routing and again before committing a bound start. Settings stays a policy editor, not an activation surface.
**Tech stack:** Python, SQLite, pinned Hermes plugin-host IPC, Desktop React.
**Spec:** [Session routing](../specs/2026-12-29-session-routing-design.md).

## Constraints and review cases

- No regular Hermes or CPA changes, live activation, release, push, or publishing. No profile writes from chat commands and no automatic backend fallback.
- Routing defaults and resets to on; already-started worker controls remain available. Routing can use the same alias table with the structured workflow off, but cannot override a pending major-plan or scaffold hold.
- Ignore model-supplied identities. Do not accept a profile-level enable as a substitute for a missing host session. Recheck session state before a bound debit; already recorded receipts may be read without launching.
- Preserve alias eligibility, provider guards, limits, workflow gates, existing policy records, and the read-only simulator.

## 1. Host scope

- [ ] In separate isolated source, add regression checks for scope derived from the parent agent and never from a model field, wired into the unbound and bound admission paths with plugin-host serialization.
- [ ] Stamp a reserved, non-schema `_orchestra_session_id` on the provider task payload for the opt-in `session_routing_v1` provider only. Stamp it on the host-validated proposal passed to bound commit; do not change the provider reply shape or receipt-recovery protocol.
- [ ] Prove unrelated backends receive unchanged arguments and missing IDs cannot authorize Orchestra, then save the host patch as a reusable artifact.

## 2. Plugin session state and admission

- [ ] Test the real command surface and two different session IDs. Add `routing` opt-in storage with an off default and no policy revision mutation; handle reset without writing if already off.
- [ ] Test and implement trusted scope validation in `engine/host.py` with the marker and reserved field above. In `engine/state.py`, apply the session-authorized policy context to route/proposal/commit only; preserve pure policy projection and existing migrations. No model-visible identity field.
- [ ] Prove denial before debit with no trusted scope or when off; prove an opted-in session admits on a saved policy whose legacy `enabled` is false. Exercise revoked bound admission and existing worker controls.

## 3. Desktop and end-to-end proof

- [ ] Add a real React regression asserting Settings displays the chat command and no live routing checkbox, without changing save behavior for aliases and limits. Remove the checkbox, its reducer event, and any misleading live status in Settings; keep the preview-only control.
- [ ] Test with real command dispatch and route resolution under `in_process` and `host`, using fixtures only. Run the plugin portable and isolated host checks; document skips and the stock-host limitation without claiming activation.
