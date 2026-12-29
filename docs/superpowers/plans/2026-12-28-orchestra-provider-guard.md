# Orchestra provider guard implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Configure a provider's availability check and total concurrent Orchestra worker cap without binding either to the Basalt name.

**Architecture:** Keep provider guard settings in the revisioned policy and publish sanitized health separately. Carry the selected provider rule through bound admission; Hermes verifies the bound provider and leases capacity before commit and releases it when the worker exits.

**Tech Stack:** Python, SQLite, Hermes bound-start and plugin-host IPC, Desktop React, synthetic HTTP fixtures.

**Spec:** [`../specs/2026-12-28-orchestra-provider-guard-design.md`](../specs/2026-12-28-orchestra-provider-guard-design.md).

## Global constraints

- Retain old policy shape and the existing alias roster. No writes to the retained profile during development.
- A configured cap is independent of health, the alias Parallel control, the read-only Hermes session cap, and rolling quotas. It is keyed by canonical provider, covers all Orchestra worker lifetimes in the runtime, and defaults to `1` when enabled.
- Only confirmed offline status disables the status control. Missing, stale, unsupported, or uncertain data must not be persisted or turn an alias off.
- Trust only Hermes-resolved endpoints and credentials. A guarded start must never debit, dispatch, or fall back after refusal.

## Review focus

- Two aliases or sessions using one model must consume separate worker slots; two separately named provider accounts at the same URL must not share the optional cap.
- A timed-out waiter must not free a running worker's slot, and aborted construction or failed commit must not leak it.
- Changing the cap while workers are active must use actual occupancy. Disabling the readiness check must not disable residency protection.
- Confirmed Offline, inconclusive observation, invalid configuration, and provider cap refusal must remain distinct through native readback.
- A save at the wrong revision, unsupported host, or alias autosave during provider editing must not silently save or bypass a provider policy.

## Task 1: Version the policy contract

**Files:** `engine/policy.py`, `engine/state.py`, `engine/host.py`, `dashboard/plugin_api.py`, `tests/test_contract.py`, `tests/contract_cases.json`, `tests/test_bound_start_proposal.py`, `tests/test_bound_start_commit.py`, `tests/test_policy_readback.py`.

**Interface:** Optional policy field `provider_guard` contains `provider`, `check_availability`, `limit_enabled`, and `limit` (default `1`). Persist the canonical selector, using the host's lookup to distinguish a known provider from an arbitrary string. Keep guarded launch evidence separate from the provider/model/endpoint attestation and bind it to the committed policy revision and prepared launch. Refuse save or launch when a requested guard cannot be enforced; never ignore it.

- [ ] Add round-trip and negative fixtures for missing block, each independent checkbox, default `1`, invalid cap, invalid provider, forged or missing proof, stale revision and unbound refusal; run the focused Python tests and verify the relevant assertions fail.
- [ ] Add strict Python parsing and versioned bound-launch plumbing. Preserve the previous unguarded shape during read/transport; accept no proof value invented by Desktop.
- [ ] Run the focused tests and the portable contract suite. Verify policy and original aliases read back after each guarded or refused write.

## Task 2: Enforce readiness and lease capacity in Hermes

**Files:** `docs/patches/orchestra-basalt.patch`, `docs/patches/orchestra-parallel.patch` as needed, `scripts/prepare_host_fixture.py`, `scripts/verify.py`, and provider/parallel loopback fixtures in `scripts/`.

**Interface:** Add provider guard logic at verified named binding, not proposal-time probing. A lease is per worker, keyed by canonical provider; resident protection uses host-declared engine identity. Reuse the current bound-outcome lease release path. Availability returns `online`, `offline`, or `unknown` to Desktop; launch refusals distinguish unknown, offline, and capacity. Preserve pre-existing resident checks even when optional readiness is off.

- [ ] Write synchronized overlay and HTTP tests before changing implementation: one same-model worker allowed at cap `1`, configure higher cap, account for pre-existing work, two provider names at the same bound endpoint, unrelated provider, actual exit after waiter timeout, failed launch, and renamed single-resident endpoint. Assert unchanged ledgers and request counts on refusal, no second completion on cap refusal, and successful re-entry after release.
- [ ] Implement a registered single-resident adapter independent of the provider selector and a bounded host-owned readiness lookup for supported provider bindings. Disallow arbitrary URLs and redirects; sanitize failures. Extend the bound-start lease lifecycle and refusal contract without changing session-slot semantics.
- [ ] Generate and repin the reviewed overlays, then run the provider/parallel loopbacks in both isolation modes and both full pinned-host lanes. Preserve legacy standalone evidence as distinct from the combined candidate lane.

## Task 3: Connect Settings and runtime health

**Files:** `dashboard/plugin_api.py`, `desktop/plugin.js`, `tests/test_policy_readback.py`, `tests/desktop.test.mjs`, `tests/desktop.real-react.test.mjs`.

**Interface:** Add authenticated read-only health tied to committed policy revision and provider identity, alongside existing runtime metadata. Keep the editable draft and admission policy independent from health. The UI must never apply an observation from another revision or provider.

- [ ] Add API and real React tests for separate controls, default `1`, read-only Hermes **Max parallel**, gray disabled **Offline** on matching rows only, recovery to both underlying saved states at the same revision, unknown or stale status, and alias autosave with unsaved provider edits. Run the tests before wiring the controls.
- [ ] Add the Settings controls and authenticated status loop using the existing workflow. Render Offline only for the selected provider and verified observation; preserve saved enablement and unrelated drafts. Show host unsupported rather than offering working-looking controls on an incompatible host.
- [ ] Run the portable suite with the pinned React fixture, then verify portrait at 480 and 545 px, including keyboard interaction and recovery without saving or reloading.

## Task 4: Verify a clean candidate through the operator path

**Files:** `docs/operator.md`, `docs/harness.md`, `docs/handoff.md`, and the C1–C13 candidate evidence ledger.

- [ ] Document how to configure a provider, the independence of the two checkboxes, and how occupancy and health differ. Record the upgrade preflight for single-resident providers and restore any original profile settings after sanctioned rehearsal.
- [ ] Build a clean commit candidate, run `scripts.verify_candidate_release`, and verify its receipt against the exact commit and tree. Recheck C1–C13 rather than reusing prior working-tree evidence.
- [ ] In the retained disposable Desktop profile only after comparing an isolated replay, verify both installed copies, perform a native save/readback and offline/recovery rehearsal, and exercise guarded and independent native dispatch. Report exact artifact and observed outcomes. Never delete or replace the retained profile, sign-in, or alias data.
