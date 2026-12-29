# Orchestra hardening register

Scope: local hardening programme on top of `ba8b54e` before any push, reinstall, or
activation. Baseline (`2026-12-19`): 75 Python tests (71 pass, 4 host-only skipped),
11 Node tests. All findings below were reproduced before being marked fixed; line
numbers are the audit's original references and current lines may have moved.

The two replacement read-only host audits both completed (`deleg_29b9148e` and
`deleg_fc9b4f6a`). One original audit child (`deleg_a0426a59` task 2) had failed with
a provider connection error; its replacement findings are recorded in the Host
integration section.

Status legend: **fixed** = code and regression test landed locally; **accepted
boundary** = documented trust boundary or residual limitation, not a code fix;
**external** = defect in pinned Hermes host outside this repository; **pending** =
work not landed.

## Engine and host arguments (Task 1)

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| E1 | medium | Future-dated usage rows could poison admission after clock rollback (`engine/state.py`). | **fixed**: admission bounds rows to `now + MAX_WINDOW` and prunes future rows; rollback horizon tested. |
| E2 | medium | Schema check outside write transaction allowed concurrent init race. | **fixed**: writes and initialization use `BEGIN IMMEDIATE` and validate schema under the writer lock. Reads of initialized stores use a committed snapshot without taking that lock. `_verify_schema` checks normalized `sqlite_master` DDL; incompatible v1 or partial v0 state is refused without mutation. Tests cover concurrent initialization, the original v1 DDL, and authenticated policy readback while a writer is pending. |
| E3 | medium | Vision/image prompt reserve was absent. | **fixed**: 8 images x 2048 token reserve plus prompt overhead in `Brief.required_context_tokens`; explicit admission tests. |
| E4 | low | Partial v0 schema was adopted and stamped with current version. | **fixed**: expected-table overlap without schema version refused; exact DDL invariants (keys, uniqueness, checks) verified for seeded v1 databases. |
| E5 | low | Legacy `tasks='null'` refusal bypass. | **fixed**: legacy JSON must decode to a list; scalar/object/`null` refused. |
| E6 | low | Brief ignored unknown task fields. | **fixed**: `Brief.parse` accepts only `TASK_KEYS`. |
| E7 | low | Legacy task JSON cap compared characters, not UTF-8 bytes. | **fixed** in `engine/arguments.py`: encoded-byte cap and invalid-Unicode refusal; tests added. |
| E8 | low | Identifier regex accepted URL-like schemes, drive paths, credential-shaped strings. | **fixed**: identifiers are labels; namespaced IDs such as `data:tag` and `file:x` remain valid. URL forms (`://`), drive prefixes, leading slash/backslash, reserved route names, and recognized credential shapes at the start or after any non-alphanumeric separator (including later model path segments) are refused in policy, migration, and Desktop. Credential-shaped legacy policy recovery uses read-only preflight plus backed-up reset; tests. |

## Workflow and workflow store (Task 2)

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| W1 | medium | Agent could overwrite trusted pass with `not_verified`. | **fixed**: trusted pass/fail and revocation never changeable by agent; hardening tests. |
| W2 | medium | Pure workflow doc said agent may report check status, while store exposes no check recording to agents. | **fixed**: docstring distinguishes pure-rule boundary from packaged tool, which exposes no `record_check`; adapter refuses it. |
| W3 | medium | Operator store methods callable by any importer; no runtime operator authentication. | **accepted boundary**: trusted-local-terminal contract documented in operator/control-plane/design docs; OS account separation is the boundary. |
| W4 | medium | Approval/evidence revision accepted bool/float/str as ints. | **fixed**: exact integer and shape validation; hardening tests. |
| W5 | medium | One session could consume the global 1000-run cap. | **fixed**: 100-run per-owner quota checked before global cap; regression tests. |
| W6 | low | Extra keys in run containers passed validation. | **fixed**: exact run keys enforced. |
| W7 | low | Operator actions did not validate artifact digest before comparisons. | **fixed**: `operator_step` validates digest as `Refused`; tests updated. |
| W8 | low | Owner validation allowed whitespace-only/control characters. | **fixed**: `WorkflowStore._owner` trims/validates and `get(owner=...)` validates; tests added. |
| W9 | low | Docs contradiction around `updated_artifact` state. | **fixed**: docstring transition table and argument scope now match implementation; tested. |
| W10 | low | Artifact "non-blank" documentation differed from exact-identity/padded whitespace behavior. | **fixed**: pure rules accept non-blank and preserve whitespace exactly; adapter restricts to 64 lowercase hex; documented and tested. |
| W11 | low | Corrupted stored run body caused unhandled parse/shape errors. | **fixed**: workflow rows are revalidated whenever packaged: real run ID, owner, bounded integer version, whole body via `workflow.validate_run`, and 64-hex artifact digest are all enforced by both `get` and `overview`; corruption tests cover malformed JSON, shape, version strings/overflow, owner whitespace, invalid IDs, and non-digest artifacts. |
| W12 | low | Archive deletes run evidence and keeps only minimal event; no durable archive receipt. | **accepted boundary**: operator docs state body deletion, printed caller record, bounded event metadata retained; durable full receipt would retain evidence indefinitely. |

## Host integration audits

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| H1 | medium | Data path guards missed state/sidecar links and parent-directory links; existing tests bypassed `profile_state`; TOCTOU window remained. | **fixed (best effort)**: `profile_state` rejects links/junctions/reparse points on `plugin-data`, `orchestra`, `state.sqlite3`, and `-journal`/`-wal`/`-shm`; normal and mocked path tests plus POSIX symlink test. The check-to-open TOCTOU window cannot be closed through SQLite's path API; local filesystem tampering remains inside the trusted-OS-account boundary documented in `control-plane.md`. |
| H2 | medium | A validator result does not prove hosted registration and dispatch. | **verified in a disposable profile**: `host-registration-ipc` requires a distinct plugin-host process, mounts and exercises the dashboard through IPC, checks tool session ownership and text/vision admission, and confirms the operator CLI is not registered in this hosted path. Supervised activation still needs the live gateway and Desktop checks. |
| H3 | low | Workflow tool schema description drifted from accepted `artifact` fields. | **fixed**: description now states required for create/revise, optional different replacement artifact on start/submit that resets evidence; host smoke asserts schema and normal flow. |
| H4 | low | Engine loader cache key used only source digest, so two identical copies shared whichever directory loaded first. | **fixed** (`deleg_fc9b4f6a` finding): cache key now includes a normalized resolved-directory key plus source digest; host smoke loads two identical copies and asserts distinct modules and correct origins. Final review added a source-only loader plus meta-path finder that bypasses `.pyc` caching; host smoke edits `workflow.py` same-size/same-mtime with a precompiled pyc and observes the new title. |

## Dashboard API (Task 4)

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| D1 | high | Engine reload loader race across digest check and module load. | **fixed**: one process-wide lock and finder registry survive standalone API remounts; eviction is scoped to the engine directory. A red/green test remounts the API in the same interpreter, verifies old finder retirement and checks one shared engine generation across concurrent old/new handlers. |
| D2 | high | Broken engine syntax/import errors escaped as unhandled 500s. | **fixed**: controlled 503 no-store; partial modules evicted; broken-then-repaired source test. |
| D3 | high | Host forwarder can leak credentials on pre-plugin failures. | **external**: pinned Hermes host issue; report only, do not edit host. |
| D4 | medium | Host forwarder reads unbounded bodies before plugin guard. | **external**: report to host maintainers. |
| D5 | medium | `PUT /policy` performed synchronous module/digest I/O on event loop. | **fixed**: `_modules` and `_save` run via `run_in_threadpool`. |
| D6 | medium | 401/error responses lacked `Cache-Control: no-store`. | **fixed**: route authentication and plugin error responses carry no-store. Host smoke verifies denied access, successful policy readback and a marked stale-write conflict in both isolation modes. |
| D7 | low | `_modules()` return contract should name every module explicitly. | **fixed**: explicitly returns `(host, state, policy, workflow)`. |
| D8 | low | JSON parser accepted NaN/Infinity. | **fixed**: duplicate keys and non-finite constants refused 422; streamed 64 KiB cap; tests. |
| D9 | low | Host smoke did not cover all new failure paths. | **fixed**: host smoke covers auth/no-store, CAS, strict JSON, body caps, loader race, broken source, operator CLI flow, profile path links. |
| D10 | high | Unreadable activity prevented policy reconciliation even when policy remained usable. | **fixed**: authenticated `GET /policy` reads policy and revision only; host and browser fixtures confirm a save can be verified while Overview remains unavailable. |

## Desktop plugin (Task 5)

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| P1 | medium | Tab key handling broke normal focus movement; tabs lacked ARIA wiring. | **fixed**: WAI-ARIA roving tablist with ArrowLeft/Right/Home/End, stable IDs, aria-controls/labelledby, active-only panel render; tests. |
| P2 | medium | Policy controls stayed editable during in-flight save; draft could race reconciliation. | **fixed**: reducer blocks draft edits while saving/savedUnverified; controls disabled; tests. |
| P3 | medium | Save verification compared readback to echoed data instead of requested policy. | **fixed**: readback compared to requested policy and revision; tests. |
| P4 | medium | Unverified save readback did not reconcile dirty/error state. | **fixed**: uncertain outcomes retain the draft and lock saving. Only a bounded, marked no-write refusal with a recognized status is definitive. Policy-only refresh checks both revision and policy; an unchanged revision does not prove a write failed. Tests cover the pinned Hermes Electron error shape, generic 4xx, transport loss, malformed success, and exact versus mismatched readback. |
| P5 | medium | Failed save could leave stale status/reconciliation flags. | **fixed**: `save/fail` clears `savedUnverified`/`pendingSave`; tests. |
| P6 | low | Invalid numeric input not surfaced clearly. | **fixed**: policy validation problem surfaced in settings status. |
| P7 | low | Overview normalization omitted counters/approval fields. | **fixed**: normalization/format tests cover counters and approval evidence. |
| P8 | low | Client complete-form validation vs server defaults undocumented. | **fixed**: operator docs, contract test docstring, and desktop docs state client is stricter and complete-form only. |
| P9 | low | Credential/URL redaction/validation parity with Python policy. | **fixed**: shared `contract_cases.json` fixture (59 cases), identifier parity, secret redaction tests. |
| P10 | medium | Tests used hand-made React stubs; no committed real-React render path. | **fixed**: optional `tests/desktop.real-react.test.mjs` runs when React is resolvable and skips cleanly otherwise; CI includes it. |
| P11 | low | Dead code (`OUTCOMES`, unreachable tone branch, unused test constant). | **fixed**: removed; status tone no longer emits pass/fail; tests. |
| P12 | medium | Additional desktop audit items hidden by transcript truncation. | **fixed by direct re-inspection**: current reducer/component files and 19 Node tests reviewed; no additional defect reproduced. Residual limitation: real-React test is SSR only, not browser DOM click-through. |

## Migration CLI (Task 6)

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| G1 | high | Windows mixed-slash path handling in local-input check. | **removed**: the converter no longer accepts filenames on any platform. |
| G2 | medium | Identifier 192-character cap missing. | **fixed**: 192 cap, drive/leading-slash/URL-form refusal, and credential shapes at any non-alphanumeric boundary refused; namespaced IDs preserved; tests. |
| G3 | medium | Non-boolean alias `enabled` coerced to `True`. | **fixed**: invalid `enabled` disables with warning; tests. |
| G4 | medium | YAML loader parity differences (duplicates, YAML 1.2 booleans/octal). | **fixed**: SafeLoader subclass with duplicate-key refusal and YAML 1.2 resolvers; tests; both PyYAML and ruamel reject oversized integer literals consistently. |
| G5 | low | Huge integers could crash migration. | **fixed**: YAML integer literals over 64 digits are refused as controlled invalid YAML input by both loaders; JSON's parser refusal and out-of-range integer clamping produce warnings/defaults; tests. |
| G6 | medium | `_resolve_config` precedence merged outer backend/alias settings incorrectly. | **fixed**: active nested backend authoritative; shadowed outer fields warned; tests. |
| G7 | low | Duplicate alias names silently overwritten. | **fixed**: duplicates skipped with warning; tests. |
| G8 | low | Case-variant ignored keys produced no warning. | **fixed**: case-insensitive comparisons for warnings; tests. |
| G9 | high | A local-looking filename can resolve to a remote mount. | **removed at the converter boundary**: only caller-opened `--stdin` is accepted. The caller is responsible for stream origin. |
| G10 | high | Checking a Windows path and opening it later cannot establish what was opened. | **removed at the converter boundary**: no filename mode, path checks or opens based on migration input. The stream is capped at 2,000,000 bytes. |
| G11 | low | `sys.dont_write_bytecode` not set before engine import. | **fixed**: set at module top; test asserts no bytecode generated. |
| G12 | low | Missing migration edge tests. | **fixed**: 21 migration tests cover hardening cases. |
| G13 | medium | An explicitly malformed legacy role chain could inherit a default/offline route. | **fixed**: only a missing role or empty list inherits the pair; mixed lists retain valid entries and warn about the rest. |
| G14 | medium | An explicitly malformed `roles` or `role_chain` table could be interpreted as missing. | **fixed**: a non-mapping effective table aborts migration before any draft is emitted. JSON and both YAML loaders cover malformed and intentionally empty inputs. |

## Docs, CI, packaging (Task 7)

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| C1 | high | Docs contradicted each other about temporary disabled install history. | **fixed**: checkpoint §05 and §09 now agree: temporary disabled install removed, live profile has no plugin and never enabled it. |
| C2 | medium | Contract tests overstated Python/JS parity coverage. | **fixed**: docstring states complete-form subset and deliberate client strictness; shared fixture explicitly complete-form. |
| C3 | medium | CI did not install optional test dependencies, so coverage could silently shrink. | **fixed locally**: CI installs both YAML loaders and the API test stack, installs locked React, and runs with `--require-react --require-api`. Required API skips report not verified. Remote CI has not been exercised on this candidate. |
| C4 | medium | Validator warning from prohibited-path literal in docs. | **fixed**: checkpoint §08 prose no longer embeds prohibited path/backslash literals. |
| C5 | medium | Operator docs omitted policy defaults/bounds/complete-form and example. | **fixed**: defaults, complete-form rule, bounds table, and JSON example added. |
| C6 | medium | Design doc claimed no Hermes imports in engine while host/integration import host modules. | **fixed**: design distinguishes pure engine core from host/integration adapters. |
| C7 | low | Ingestion relations said five fields vs four. | **fixed**: says one tool schema, one skill, four delegation parameters. |
| C8 | low | Workflow docstring agent claim mismatch. | **fixed** with W2. |
| C9 | low | Skill said `unverified` instead of `not_verified`. | **fixed** in `skills/workflow/SKILL.md`. |
| C10 | low | Context checkpoint stale "in progress" statements. | **fixed**: historical checkpoints are distinguished from the current checkout verification procedure. |
| C11 | low | Checkpoint claimed dashboard API imports top-level. | **fixed**: checkpoint states lazy route-guard auth helper import and digest-keyed engine modules. |
| C12 | low | Section 07 count mismatch. | **fixed**: §07 states five lows, two migration fixed in §06, three remaining closed there; React note labeled limitation. |
| C13 | low | Operator docs missing status/migration command guidance. | **fixed**: distinguished the one-line `/orchestra status` from the JSON `hermes orchestra status`; documented exact run lookup and migration preview. |
| C14 | low | CI support matrix / README Node/Python claims exceeded tested matrix. | **fixed**: README separates the configured CI matrix and the Node 22.15+ harness requirement from observed local results; remote CI on the candidate is unverified. |

## Final independent review fixes (post-hardening judge)

The entries below record the fixes and the remaining review status:

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| J1 | high | Engine storage schema verification only compared column names/types; identifiers became incompatible with old valid namespaced IDs and credential-shaped legacy policies had no recovery path. | **fixed**: `_verify_schema` now compares exact normalized DDL (keys, unique constraints, `CHECK`, `NOT NULL`, `AUTOINCREMENT`); namespaced labels such as `data:tag`/`file:x` remain valid; `State.policy_preflight()` is read-only and leaks no raw values; `State.reset_policy()` requires CAS revision, refuses valid policy, creates an exclusive SQLite backup via the backup API, and replaces unreadable policy with disabled defaults; CLI commands `policy-preflight` / `policy-reset`; tests cover HEAD DDL readability, structurally incompatible v1 refusal without mutation, and backup/recovery. |
| J2 | high | Credential detection only inspected the start of IDs; later path segments passed policy, migration, and Desktop. | **fixed**: recognized token shapes are refused at start or after any non-alphanumeric separator throughout provider/model IDs in all three validators; `task-model` remains valid; no rejected values echoed; tests in all three suites. |
| J3 | high | The original working-tree review missed untracked files required by the verifier and CI. | **fixed in the staged candidate**: the Git tree contains `scripts/run_unittest.py`, both React manifests, and `docs/supervised-trial.md`, without `node_modules`. The portable and host verifiers passed from an extracted archive of that tree. |
| J4 | high | YAML fallback loaders returned/raised differently on oversized integers. | **fixed**: YAML integer literals over 64 digits are rejected as controlled `InputError`/exit 2 by both PyYAML and ruamel before conversion; CLI/loader tests assert identical refusal and no raw literal echo. |
| J5 | high | Engine reload could reuse stale `.pyc` for same-mtime/same-size source edits; submodules bypassed fresh loader. | **fixed**: `_FreshSourceLoader` compiles source and ignores bytecode; `_EngineFinder` routes engine submodules through it and is removed with evicted generations; HostSmoke precompiles a pyc then edits `workflow.py` same-size/same-mtime and observes the new catalog title. |
| J6 | high | Packaged workflow rows were not fully revalidated (digest syntax, bounded version, owner, ID) and overview bypassed store validation. | **fixed**: `WorkflowStore._stored_row` validates owner, bounded integer version, whole body, and 64-hex artifact digest; `get` and `State.overview` both use it; corruption tests cover malformed bodies, non-digest artifacts, bad version types/overflow, invalid owner, and invalid IDs. |
| J7 | medium | Desktop treated transport failures like explicit HTTP refusals and cleared saving, leaving the draft editable. | **fixed**: `savePolicy` distinguishes 4xx/`{ok:false}` explicit refusals from transport/malformed-2xx ambiguity; `save/ambiguous` locks verification, keeps the draft, clears saving; UI refreshes readback; `load/ok` reconciles both committed and uncommitted outcomes; Node tests cover all paths. |
| J8 | medium | Register/context/progress evidence did not include the final review fixes or fresh counts. | **fixed**: this section, the context checkpoints, and the progress ledger distinguish final runs and known gaps. |
| J9 | medium | Preflight initialized the database and took a write reservation. | **fixed**: deferred read-only SQLite connection, no initialization on missing or blank state; test verifies the committed revision during a pending write. |
| J10 | medium | Underscored integers and signed radix literals diverged across YAML loaders. | **fixed**: matched integer detection and conversion; tests exercise both loaders and CI installs both. |
| J11 | low | Saving the final safe revision made preflight report a valid policy as unreadable. | **fixed**: final revision remains readable and permits identical saves; mutations that would overflow refuse explicitly. Invalid stored revisions are refused without attempting a reset. |
| J12 | medium | An exclusive backup create failure could delete a file created by another writer. | **fixed**: cleanup begins only after successful exclusive creation; race regression verifies the other file survives. |
| J13 | high | The portable verifier inherited the caller's environment and could find React in the live Hermes install; a zero-pass Python suite could report success. | **fixed**: disposable check environments, locked React fixture required in CI, and explicit incomplete status for empty/all-skipped Python discovery. |
| J14 | low | Engine loader test could leave finders for removed fixture directories. | **fixed**: fixture cleanup evicts matching engine generations under the shared lock. |
| J15 | medium | Malformed stored workflow and audit JSON could escape as decoder errors or render an invalid overview. | **fixed**: policy, workflow, and audit readers reject ambiguous or unreadable state with safe refusal messages; tests verify bad rows are not silently repaired or rewritten. |
| J16 | high | Independent migration review found recognized credential families missing from both identifier screens. Desktop also checked alias syntax without checking credential prefixes. | **fixed locally; re-review pending**: migration and server policy share the same validator; Desktop validates aliases as well as provider/model IDs and redacts the newly recognized families in display text. Synthetic tests cover the draft, warnings, stored policy boundary, and Desktop. Pattern matching is not a general secret detector. |
| J17 | medium | Different spellings of the parallel limit let an outer setting beat an inner value or deliberate `null`. | **fixed locally**: normalize the two spellings within each layer before merging; cross-spelling tests cover overrides, shadow warnings, and the default. |
