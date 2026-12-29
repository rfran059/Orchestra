# Orchestra Workflow Judge Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans or superpowers:subagent-driven-development. Follow RED → GREEN per task.

**Goal:** Run a bounded, separately configured Orchestra Workflow Judge without affecting Hermes `/goal` judging or giving the judge approval authority.

**Architecture:** Alias reservations are enforced in Orchestra's worker admission engine, not just in Desktop. Review policy controls invoke a dedicated, owner-only workflow action; it takes an exact bounded artifact and checks and reads the trusted model identity from the host. Keep CLI, Desktop and existing manual verdicts compatible.

**Spec:** Operator-approved conversation: any enabled alias can be primary or fallback, a separate Judge only checkbox, implicit main model after both configured judges are unavailable, and review policy modes Off, On demand, and Required for selected workflows with separate owner approval.

## Global Constraints

- Do not modify the live profile, providers, production gateway, or any `/goal` settings or behavior.
- Do not run live inference without the operator-authorized disposable connection. Keep shipped checkout helpers offline.
- No automatic approval, silent provider fallback, model tools, full conversation, or hidden audit provenance. Auto is hidden as a dropdown option, not from review evidence.
- Fallback is for unavailable routes, not for Pass, Rework or Stop. Do not silently turn invalid or ambiguous results into a pass.
- Existing saved policies load with review off and no alias restrictions; preserve exact write/readback and historical approval semantics.

## Review Focus

- Direct alias, legacy role, and stale bound/pinned starts cannot use a judge-only alias.
- Preserve eligibility after toggling Judge only back off; a disabled/removed configured reviewer must not be invoked.
- Refuse unauthorized, stale, duplicate or incomplete work before any provider call; bind provider result to exact current run and policy before recording.
- Judge model output and caller inputs are untrusted, cannot attest owner approval, and cannot specify provider credentials or grant themselves more budget.
- No eligible main-model binding must be explicit, not substituted with Hermes auxiliary or goal-judge config.

## Tasks

1. **Worker reservation.** In `engine/policy.py` add optional boolean `judge_only` (`false` by default). Filter model catalog, exact/legacy worker selection, route previews/audit and bound-start revalidation in `engine/state.py`. Tests in `tests/test_alias_catalog.py` exercise direct, role and pinned refusals and admission counter; add bound-start coverage in `tests/test_bound_start_commit.py`. Run those focused suites before moving on.
2. **Review settings and workflow gate.** Add strict optional review fields and exact alias references; validate both dropdowns, mode and selected workflows. Update `desktop/plugin.js` normalizers, reducer and alias table/Review policy controls, including clear/readback on rename, disabled or deleted selections. Add `tests/desktop.real-react.test.mjs` and Python coverage for old payloads, displayed options, settings readback and required verdict before approval.
3. **Judge execution.** Add a trusted provider adapter, bounded primary/fallback/main routing, and an authenticated workflow action requiring explicit confirmation and exact version/artifact. Record actual selected binding and report digest only on verified readback, with an unchanged owner approval boundary. Cover timeout, valid negative result, no eligible route, stale result and authorization with offline/loopback fixtures.
4. **Integration.** Run Python, real React, auth/host and context lanes; check native alias geometry at 480/545/wide in isolation. Document the policy, update diagram readback and run package/receipt/install scan on the exact candidate before any supervised live trial.
