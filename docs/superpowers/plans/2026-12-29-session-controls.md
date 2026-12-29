# Orchestra session controls implementation plan

> For implementers: use test-driven development; exercise the real command dispatcher and tool veto before reporting success.

**Goal:** Implement SC6 from `evidence/session-controls-audit/requirements.md` without changing profile routing or release authority.

**Architecture:** Use Hermes' host-supplied `session_id`. A profile-local SQLite sidecar persists session overrides without changing policy revisions or rollback schema. Slash handlers write; tool and workflow admission paths only read. Do not derive identity from user/model arguments or gateway conversation keys.

**Constraints:** No live-profile changes, network provider calls, production activation or publish. Required verification, disclosure consent, and operator approvals stay in force. No implicit cancellation/fallback. Keep the sealed checkout unchanged.

- [ ] Verify `RegistrationContractTests.test_slash_switches_isolate_sessions_and_keep_profile_policy_unchanged`. Register `/orchestra` and the existing `/orchestrate` alias. Control judges with `/orchestra gates` and workers with `/orchestra routing`; both accept `on`, `off`, `status`, and `reset`. Do not register standalone `/gates`, `/routing`, or `/afk`.
- [ ] Fail then pass actual dispatch and workflow checks: disabled session cannot submit new Orchestra delegation tool calls or create a workflow; optional Judge refuses before disclosure or invocation, mandatory Judge is unchanged. Check existing workers can still be inspected/stopped and another session still works.
- [ ] Verify release-policy isolation and persist/reopen behavior in the pinned-host fixture. Document the exact cutoff (new tool dispatch, not in-flight cancellation), command namespace collisions and unsupported hosts. Run `python -B scripts/verify.py` plus isolated host checks. No commit without the repository gate.
