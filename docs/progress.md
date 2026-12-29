# Orchestra progress and evidence

> **Historical checkpoint.** The counts and timings on this page do not establish acceptance for a later tree. Follow the [exact-candidate verification guide](harness.md#verify-an-exact-candidate-and-keep-its-evidence-together) for a fresh result. Historical logs and receipts stay in the maintainer's private workspace.

The offline migration passed its local commit gate. Runtime and handoff evidence
are tracked separately; a local pass is not permission to publish, install,
or enable Orchestra in a live profile.
See [context checkpoints](context-checkpoints.md) and the
[hardening register](hardening-register.md) for the audit trail.

## Local verification

- **Portable:** `python -B scripts/verify.py --require-react --require-api` requires the
  Desktop render and dashboard HTTP checks in addition to the Python suite. Earlier local candidate verification used Python 3.14.9 on Windows and
  Python 3.11.15 on WSL, with Node.js 22.15.0 on both. The evidence log identifies
  the exact archive and counts. Earlier runs do not cover later trees, and local
  execution does not establish remote CI results. At that snapshot the per-command timeout was
  300 seconds, and the full Python suite measured 189.481 seconds before commit.
  That earlier portable snapshot included 458 Python tests, 70 Desktop
  tests, 23 real-React tests, and 20+8 dashboard API tests.
- **Host:** `python -B scripts/verify.py --host-source HERMES_SOURCE` tests both
  registration modes in a disposable home. Use the pinned Git archive in
  [the harness](harness.md#reproduce-the-local-host-check). The Windows symlink
  privilege can cause a reported skip. Provider execution is outside these checks.
- **Harness:** adds no runtime tool schemas or global skill body.
  Project context (`AGENTS.md`) shrank from **1,037 to 837 bytes**. CI is configured
  to use the portable verification entry point; remote execution is not verified.

## Specialized checks
- **In-process and hosted registration:** `scripts/verify.py --host-source HERMES_SOURCE`
  passed both smoke variants. Each validator passed **16/16 checks** with one warning
  for the private route-auth helper. Across a distinct hosted child and the
  in-process variant, authenticated dashboard CAS, session ownership, route
  admission and usage readback passed; provider completion was not exercised. Both
  exposed a 759-byte workflow tool definition and 4 delegation parameters at that snapshot;
  the sealed `677d879` candidate registers three optional delegation fields. The hosted child
  did not register the operator CLI.
- **Failure injection:** `tests/test_failure_injection.py` proves policy saves,
  admissions, transactions, workflow create/step/archive, and schema checks roll back
  cleanly when audit events fail or SQLite is interrupted.
- **Property/fuzz checks:** `tests/test_property_fuzz.py` runs 120 randomized policy
  round-trips/mutations, 90 admission accounting steps, and 18 randomized workflow
  action sequences while checking ownership, version, evidence, and approved-state
  invariants.
- **Cross-language contract:** `tests/contract_cases.json` has **59 complete-form
  policy cases** validated by both Python and Desktop; the fixture deliberately omits
  JSON scalar/float ambiguities that cannot cross JS/Python identically. Client
  validation is intentionally stricter than server defaults and documented.
- **Migration suite:** tests cover the stdin-only interface, JSON and both YAML
  loaders, repeated anchor refusal, referential alias compatibility, integer and
  exponent handling, identifier validation, and same-layer/overlay precedence.
  Tests for an unavailable loader report a skip; the portable CI job installs both.
- **Negative mutation check:** in a scratch copy, weakening `engine/workflow.py::_is_revision` to accept booleans made `tests/test_workflow_hardening.py` fail (`Ran 11 tests`, `FAILED (failures=2)`), confirming the regression guard is live; the production tree was not modified.
- **Coverage gap map (parent process only):** stdlib `trace`/`dis` measurement on the
  stock run is 1032/1677 lines (61.5%); dynamic modules (`engine/host.py`,
  `engine/integration.py`, `dashboard/plugin_api.py`) show 0% under that harness but
  are exercised by HostSmoke and registration smoke. Coverage is a gap map, not a
  target; no coverage dependency was added.

## Verified behavior

- **Engine policy and state:** strict versioned schema, explicit role chains,
  conservative bounds (`max_parallel` 1-12, brief 1,024-64,000 bytes, aliases up to 48,
  context 1,024-10,000,000 tokens, effort through `ultra`), bounded briefs, vision and
  context admission, rolling usage with exact integer accounting, and SQLite
  `BEGIN IMMEDIATE` transactions. Refused briefs charge no usage. Schema init is
  transaction-safe and rejects partial/incompatible schemas.
- **Workflow model and store:** five-playbook fixed catalog, explicit states and
  outcomes, actor-separated lifecycle versus operator evidence/approval, exact artifact
  and revision binding, stale-policy refusal, per-owner quota, corrupt-row fail-closed
  behavior, exact-container validation, and bounded event metadata. Archive deletes the
  run body, prints the record, and keeps only bounded event metadata.
- **Host adapters:** pinned provider/model/optional effort only; attachment hook flags
  images only for an in-process session pinned to Orchestra; hosted isolation requires
  explicit `vision_required: true`; data directory/database/sidecar links are rejected;
  dashboard loader is lock-protected, directory-keyed, digest-reloaded, and fails closed
  on broken source. Operator CLI covers status/run/attest/approve/archive and workflow
  tool exposes no operator arguments or `record_check`.
- **Desktop panel:** one opt-in route `/plugins/orchestra` plus sidebar entry; strict
  complete-form validation, secret/URL/drive redaction and identifier parity, dirty
  draft preservation, save locking, readback verification against the requested policy,
  honest `savedUnverified` handling without fabricated state, accessible tablist
  keyboard handling, and safe plain-text event rendering. The real-React SSR test
  is optional locally and required in CI. An earlier Chromium fixture exercised
  keyboard navigation, validation, saving, stale-write refusal, and refresh; see
  [the historical checkpoint](context-checkpoints.md#19--copied-candidate-and-browser-integration).
  Later browser runs cover invalid labels, lost requests or responses, generic
  HTTP errors, a definitive stale-write refusal using the pinned IPC error
  shape, and policy-only readback when activity is unreadable. Their logs identify
  the exact tested tree and outcomes. These fixtures
  substitute the Desktop SDK transport and do not verify the native Desktop app.
- **Migration preview:** offline JSON/YAML stdin, always a disabled draft on success.
  Input is size-bounded; the caller opens the stream and controls its source. Strict parsing
  rejects duplicate keys, repeated anchors and recursive aliases. Warnings describe
  shadowed or invalid fields. Identifier filtering is not a general secret scan.

## Disposable native Desktop trial

The supervised trial used runtime tree `bd5b62a85ddd3463a1e85e7f0cf1d4d6c6b38389`
in an isolated Electron instance. Both API reads returned `401` without
credentials. The operator saved **Max tasks / call** as `2` with routing off;
the panel and operator CLI independently read back revision `1`. Separate
installed-code fixtures covered route refusal, workflow approval, and recovery.
These results apply to the tested runtime and Desktop build, not to an updated
package or a provider request. The regular profile was not modified.

The `0012472` native trial archived a synthetic run and exported its 10 audit
rows after a manual refresh, excluding all three rows from the control run.
The operator confirmed an unsaved **Max parallel** edit survived Timeline
refresh. The trial Agent was then disabled; the default backend and audit
store were unchanged.

The workflow lifecycle check replays authenticated host responses through the
panel's click handlers. It checks that the export waits for the fresh snapshot,
contains only that run's server-recorded events, and leaves a Settings draft
intact. A second check adds 51 newer events and verifies that exact-run search
still finds and exports the archive after it drops out of Overview. These are
automated host and Desktop checks, not a native Electron trial of this update.

The `c84f306` supervised trial exercised the native Desktop copy and isolated
Agent without provider calls. Receipt preview left verifying run v3 at 0/4;
explicitly recording `Tests pass` produced v4 with 1/4 and one audit event.
Archiving the ready run removed it from active runs and appended event 24
while an unsaved **Max parallel** draft remained. Route preview alone left
policy r0; the explicit save read back r1 with **Max parallel 5** and routing
off. The retained Timeline export for the archived synthetic run matched all
10 stored events, including its archive marker. Migration review showed a
disabled draft without changing r1. Disabling the disposable Agent preserved
the default backend and SQLite audit data. The workspace trial record keeps
the exact observations and keys.

The `2bb986d` supervised retest confirmed both native Windows check menus
were readable in light and dark mode. Both Timeline refresh reads returned
503 during a disposable fault; the operator saw the export disappear, the
unsaved **Max parallel** value stay at 5, and the download return after a
fresh successful read. SQLite baseline, fault, and recovery readbacks were
identical. Trial rollback unloaded Orchestra while preserving the default
backend and audit store. Live Hermes was not changed.

## Known residuals before live activation

- **Fresh provider resolution:** the full named-route fixture fails on Hermes `0d1146454c1f`
  despite passing registration there. It passes on `a6a705983d77` with synthetic
  credentials. An earlier green registration receipt is not enough to select a host.
- **Continuation and provider accounting:** bound starts refuse retained and durable
  continuations in the loopback fixture; legacy routes do not carry this guarantee. Built-in provider
  synonyms now share usage, including earlier admissions. Dynamically registered
  synonyms and generic local selectors are outside that grouping. See the
  [control-plane limits](control-plane.md#counters-and-failures).
- **Hosted IPC is verified in the fixture, not in the active gateway.** The hosted
  child does not register operator subcommands; use the operator CLI only where the
  local Hermes parser exposes `hermes orchestra`. Hosted image tasks require
  `vision_required: true`.
- **Local-OS-account trust boundary:** the workflow store and operator CLI do not
  authenticate callers; an agent running under the same unrestricted account can
  invoke them or race filesystem checks. Use OS account separation, Hermes host
  approvals/sandboxing, and protected Git refs/CI.
- **Path check/open TOCTOU** and SQLite sidecar swapping by the same OS account remain
  possible; `profile_state()` rejects links/junctions/reparse points before opening but
  cannot make SQLite's path open atomic.
- **CI and publication:** the hardening commit has not been pushed; remote CI on the
  hardened tree is unrun. CI installs PyYAML and `ruamel.yaml` for parity and runs Python
  3.11/3.14 on Ubuntu/Windows plus Node 22 tests. CI requires the locked React fixture;
  a standard local run can report a render-test skip when the fixture is absent.
- **Provider execution and live-profile activation** were not exercised.
  The isolated native rollback does not establish rollback on a live profile.

## Remaining before first activation

Before installing a candidate, repeat the checks against its exact commit and
obtain operator approval. Use the [supervised trial checklist](supervised-trial.md)
for save/readback, live-route verification, and rollback. Local test results do
not authorize a push, installation, or activation.
