# Hermes development harness

The development harness lives in the checkout, not in the installed plugin. It adds no tool schema, background process, global skill, or profile setting. `AGENTS.md` is the project-scoped entry point; the executable verifier and test output, not the agent's summary, are the basis for a result.

## Start from a fresh checkout

Open a terminal at the Orchestra repository root. If you use a coding agent, start it there so the project-scoped [`AGENTS.md`](../AGENTS.md) is in scope. You don't need Hermes installed to run the portable checks. Don't copy `skills/workflow/` into a global skills directory or edit `config.yaml`: Orchestra registers that skill when it loads, and the skill calls Orchestra's runtime tool.

Use a development Python (CI uses 3.11 and 3.14) and Node 22.15 or later in the 22.x series. Create a virtual environment in the checkout:

```sh
python -m venv .venv
```

Activate it with `source .venv/bin/activate` on Linux or macOS, `source .venv/Scripts/activate` in Windows Git Bash, or `& .\.venv\Scripts\Activate.ps1` in PowerShell. Then [run the portable checks](#first-slice-one-verification-entry-point). Use `python -m pip` so dependencies go into that environment, not into Hermes's runtime or a different Python installation.

## Choose a local playbook

From Orchestra's root, list the supported task phrases and playbook IDs:

```sh
python -B -m scripts.project_workflow choose
```

Then choose one primary outcome. For example, to see Bugfix and its required checks, run:

```sh
python -B -m scripts.project_workflow choose --task bugfix
```

You can pass `bugfix` instead of the phrase. The chooser ignores case and extra spaces. It lists the options rather than guessing if the input is unrecognized or combines multiple outcomes. Add `--json` for a structured result. Exit `0` means the command listed choices or recommended a playbook; `2` means it could not match the task. The chooser does not launch checks, contact Hermes, or create a workflow run.

## Inspect local change scope

From the Orchestra checkout, run this against the exact root of a trusted Git worktree:

```sh
python -B -m scripts.project_workflow scope --repo .
```

Add `--json` for the versioned `orchestra.change-scope.v1` record. A successful inventory exits `0` whether the worktree is clean or dirty. The report counts staged, unstaged, untracked, and conflicted paths separately. A path changed in both the index and worktree counts in both; conflicts have their own count. Git-reported renames include both paths. Only the first 100 rows are shown, but omitted rows still count toward the totals. Git can report an unstaged move as a deletion plus an untracked path.

This is an inventory of Git-visible changes, not a fingerprint or test verdict. It excludes ignored files, changes already committed at `HEAD`, and changes inside submodules. It takes no lock against concurrent edits. An incomplete scan exits `2` and leaves counts unknown, including when Git reports warnings, index flags hide changes, or a tracked path uses an external clean filter. The command does not stage, commit, push, run project checks, or contact Hermes. Use a Git version that supports `--no-lazy-fetch`.

## Plan verification from Git scope

From the Orchestra checkout, ask for a verification plan before running the
checks:

```bash
python -B -m scripts.verification_plan
```

The plan recommends the required portable React and dashboard API checks. If
changed paths also affect routing, the operator panel, or the context budget,
it lists the corresponding isolated host flags and the paths that triggered
them. New or unclassified code paths select all host groups. A rename counts
both paths. Add `--base BASE_COMMIT` with the full ID of an ancestor of `HEAD`
to include committed changes; add `--json` to keep the two inventories separate
in a machine-readable report. The inventory excludes ignored files and changes
inside submodules; review them separately if your change depends on them.

Exit `0` means the plan was generated, not that checks passed. Exit `2` means
the scope could not support a recommendation, for example, because Git hid
paths, the inventory was truncated, or the working tree has conflicts. This
command does not run checks, bind proof to checkout bytes, or authorize a
commit, install, or release. Exact candidates still need the full release lane.

## Inspect an unfamiliar Git checkout

From the Orchestra checkout, run the doctor before starting an agent in another
project. No Hermes installation or profile access is required:

```sh
python -B -m scripts.project_workflow doctor --repo PROJECT_ROOT --cwd RELATIVE_DIR
```

Replace `PROJECT_ROOT` with the exact Git worktree root and `RELATIVE_DIR` with
the intended starting directory relative to that root. Omit `--cwd` to check
the root. In the JSON report, `likely` marks the leading instruction candidates
in startup order. `conditional_fallback` marks an alternate that can load if a
higher-priority file has no usable content. `shadowed` marks a farther or
lower-priority Hermes Markdown name skipped by the pinned nearest-file lookup,
even when the nearest plain file is empty. Zero-byte files are otherwise marked
`empty`.

The doctor never reads instruction bodies. Its byte advisory counts the raw
sizes of likely files, not the effective prompt or token cost. The default is
5,000 bytes; override it with `--budget-bytes`. Whitespace-only files,
readability, content deduplication, sanitization, truncation, and rules fetched
after startup can change what Hermes actually loads. To confirm an active
session's sources, use Hermes [`/context`](https://hermes-agent.nousresearch.com/docs/user-guide/features/context-files).
Links, reparse points, unsupported file types, and incomplete scans prevent a
complete estimate rather than being followed or guessed. The doctor refuses
paths outside the supplied root and paths crossing into another repository.

`verification` reports whether `.orchestra/check-suite.json` is absent,
structurally valid, invalid, or unverified. The doctor reads only that explicit
manifest, returns its check count, and never prints arguments or runs checks.
Exit `0` means the inventory completed, even if the byte advisory is exceeded
or the manifest is missing. Exit `2` means an unavailable or incomplete
inventory, or an invalid or unreadable declaration. Neither exit is a test
verdict. Review a declared manifest before you run it explicitly.

## Measure a brief before delegation

From the Orchestra checkout, measure an explicit local draft without routing:

```sh
python -B -m scripts.project_workflow brief-preview --input examples/brief-preview.json
```

Supply a UTF-8 JSON object with one `tasks` array of one to twelve drafts and
at most 256 KiB total. Use the Orchestra-visible task fields: `goal`, optional
`context`, `agent_role`, `alias`, `vision_required`, `min_context_tokens`, and
`route_pin`. Omit host-managed `index`. The preview uses the admission parser;
it doesn't validate an attachment, pin, or alias against a host or saved policy.

The output reports each row's one-based position, goal and context bytes
combined, required context reserve, and whether vision was declared. The
reserve is not a tokenizer measurement or a provider window guarantee. The
command prints no task text, alias, provider, model, or file path. Exit `0`
means measured, not admitted; exit `2` means the input was unavailable or
invalid, with no partial measurements. It makes no state writes, looks up no
providers, and dispatches no children. Keep real drafts out of Git and use the
synthetic example when checking the command itself.

## Check route expectations offline

Use `route-check` when reviewing a raw policy JSON file. Feed it named batches
of the same [scenario measurements](control-plane.md#ordered-batch-rehearsal)
used by Desktop; never put task text or credentials in these fixtures.

```sh
python -B -m scripts.project_workflow route-check \
  --policy examples/route-check-policy.json --manifest examples/route-check-cases.json
```

The [example manifest](../examples/route-check-cases.json) shows how to expect an
exact alias, provider, model and configured effort, or a refusal with
`selected: null`. Each named batch starts with an empty admission ledger in
memory. List order sets the task position; a selected route uses one simulated
slot. The command uses literal identities: it cannot verify live provider
ownership, historic usage, runtime availability, or host launch behavior.
It reads only the two supplied files and makes no project or Hermes writes.

Exit `0` means all rows matched, even rows expecting a refusal. Exit `1` reports
only mismatches with their batch ID and one-based row number. Exit `2` means an
input was unavailable or invalid and no assertion verdict is issued. Orchestra's
declared check suite runs the example and records exit `2` as not verified.

## Run a project check suite

Use `check-suite` to run a project's usual checks and produce one evidence
bundle without a running Hermes instance or an installed plugin. From the
Orchestra checkout, inspect its [declared suite](../.orchestra/check-suite.json) first:

```sh
python -B -m scripts.project_workflow check-suite --plan \
  --manifest .orchestra/check-suite.json
```

The plan prints the ordered argument arrays, timeouts, and incomplete exit
codes, including defaults. Orchestra gives the full portable verifier 2,100
seconds: up to 1,800 seconds for Python discovery, plus a shared 300-second
margin for the remaining checks, matching the candidate gate. The plan
validates the entire manifest without running checks or inspecting a
worktree. Exit `0` means the manifest parsed, not that any check passed.
The plan isn't an evidence bundle. Don't share it if it contains private
arguments.

After reviewing and trusting the manifest, run the suite and preview its results:

```sh
python -B -m scripts.project_workflow check-suite --repo . \
  --manifest .orchestra/check-suite.json --show-output > "$EVIDENCE_BUNDLE"
python -B -m scripts.project_workflow evidence-preview --repo . \
  --bundle "$EVIDENCE_BUNDLE"
```

Set `EVIDENCE_BUNDLE` to an output path outside the target worktree so the
receipt doesn't become part of what you're checking. For a different project,
pass its exact Git root and an explicit, trusted manifest. Replace the example
commands with commands you already run for that project. The tool doesn't
discover or execute manifests on startup. On Windows, use native executables
rather than `.cmd` or `.bat` launchers.

The UTF-8 JSON manifest has schema `orchestra.check-suite.v1` and one to eight
ordered `checks`. Each entry gives a `kind` (`test`, `build`, or `lint`) and an
`argv` array (program and arguments, no shell parsing). Optional `timeout`
sets a per-check limit in seconds (1–3,600; default 120).
`not_verified_exits` lists documented nonzero exit codes (1–255) that mean the
check couldn't finish rather than failed. Omit these fields to use defaults.
An optional top-level `deadline_seconds` (1–3,600) bounds the whole suite;
after it expires, the running check is recorded as a timeout and later checks
are blocked. An optional `coverage` array maps up to 16 declared behaviors to
a 1-based check index or `null`; native Desktop rows must be `null`, and the
receipt preview shows them as not exercised by checkout commands. Coverage is
a declaration, not a centrally validated assertion about a command's internals.

The suite executes only after validating the entire manifest. It checks each
command against the same Git-visible checkout and stops launching checks if
that observation changes or becomes unavailable, or a command times out or is
interrupted. Later checks are marked blocked. Ordinary failures don't prevent
independent checks from running. The suite exits `0` only when every check
passes, `1` if any check fails, or `2` otherwise. Previewing a bundle isn't a
passing suite or a workflow attestation.

Use manifests and check code you trust: this isn't a sandbox, and matching
observations don't prove which files a command read or detect edits restored
between observations. The bundle includes exact arguments, not command output.
Keep credentials and private task text out of those arguments.

## Use offline four-stack checkout checks

These checkout-only commands extend the harness without loading the plugin or
adding model-visible tools. Detailed schemas and exit behavior are in the
[four-stack workflow guide](four-stack-workflow.md).

| Command | Purpose and boundary |
|---|---|
| `python -B -m scripts.lane_check ...` | Validate declared delegation lanes at a base, or compare one returned commit's net diff against its lane. Reports scope violations; not a sandbox. |
| `python -B -m scripts.review_continuity ...` | Select a clean reviewed ancestor from an explicit checkpoint fixture, carry unresolved findings, and report committed growth. Advisory; no review result transfers. |
| `python -B -m scripts.verification_plan --trusted-base COMMIT` | Add a trusted ancestor's `.orchestra/proof-floor.json` lanes to the recommendation. A candidate cannot weaken the floor. |
| `python -B -m scripts.eval_regression ...` | Compare previously collected evaluation captures offline, list paired critical regressions, and exercise a pure grader against known-good and known-broken controls. No provider calls. |
| `python -B -m scripts.eval_budget --plan PLAN.json` | Price a caller-supplied evaluation budget plan offline, keeping estimated, metered, and unknown calls/time/cost distinct and reporting cap status. No provider calls or enforcement. |
| `python -B -m scripts.evidence_ledger --plan PLAN.json [--ledger FILE]` | Render append-only evidence-ledger TSV rows with monotonic ids and formula-prefix neutralization. Never edits the ledger or authenticates evidence. |
| `python -B -m scripts.review_reuse --repo . --base BASE --reviewed OLD --current NEW [--path PATH]...` | Compare stable local Git patch ids to report reusable or rerun. No commits, rebase, provider calls, or proof a past run passed. |
| `python -B -m scripts.mode_budget --plan PLAN.json --repo .` | Count read-set and worker-card words against caller-supplied caps offline. No host mode enforcement or provider calls. |
| `python -B -m scripts.base_red ...` | Attribute an already observed failure using complete base and head observations and committed history. A pre-existing failure is still red. |
| `python -B -m scripts.flaky_triage ...` | Repeat one trusted command with a preserved seed to distinguish never reproduced, reproduced, and consistently failing. A pass is not a repair. |
| `python -B -m scripts.host_diagnostics --fixture FILE` | Report configured, observed, and unavailable host signals separately. A stored policy with no observed registration is not healthy. |
| `python -B -m scripts.visual_baseline ...` | Record or compare byte-exact PNG baselines with a full renderer identity. No screenshot capture, and browser parity cannot attest native Electron. |
| `python -B -m scripts.requirements_trace ... [--explicit]` | Scan explicit spec, test, and source roots for R-NNN references and report gaps or orphans, or check declared requirement/control links and reasoned exemptions in both directions. File declarations only, not proof of behavior. |
| `python -B -m scripts.perf_probe ...` | Repeat one trusted local command, check exit status, and compare median timing above threshold and observed spread. Not a provider benchmark. |
| `python -B -m scripts.phase_plan ...` | Preview ready and blocked slices from declared dependencies, file boundaries, and caller-completed proof predicates. Schedules nothing. |
| `python -B -m scripts.decision_log record|report ...` | Keep project-local decision rationale and supersession links. Records grant no permission. |
| `python -B -m scripts.release_notes ...` | Draft notes from new committed `.orchestra/changes/*.md` fragments only. No tags or publishing. |

Treat outputs as local diagnostics unless a command explicitly runs a trusted
check. None of these commands initializes a live profile, polls a queue,
dispatches work, or authorizes installation, activation, or publication.

## Record a local check verdict

Pass one trusted command explicitly. This example checks the upstream inventory matrix and preserves the test runner's incomplete exit code:

```sh
python -B -m scripts.project_workflow evidence --repo . --kind test \
  --timeout 60 --not-verified-exit 2 --show-output -- \
  python -B -m scripts.run_unittest tests -p test_upstream_gap_matrix.py --require-all
```

Use `--kind build` or `--kind lint` with your project's own check command. The collector runs at the exact checkout root. It does not discover commands or interpret shell syntax. On Windows, use an executable such as `python.exe` or `node.exe` directly instead of a `.cmd` or `.bat` wrapper.

The versioned JSON goes to stdout: **pass** (`0`) means the command exited zero; **fail** (`1`) means it completed with a nonzero exit; **not verified** (`2`) means it timed out, was interrupted, or returned an explicitly mapped incomplete exit code; **blocked** (`2`) means it could not start. A runner that exits zero after skipping checks only proves that exit code. Child output is excluded from the record; `--show-output` sends it to stderr instead. Only basic process environment variables are inherited. The record does include the supplied arguments, so do not put credentials in them.

`checkout_binding: null` means the record is not tied to file contents. It is not an attestation or approval. A checkout working directory is not a sandbox: commands can write files, read other locations, or use the network with the caller's permissions, and a timeout does not guarantee cleanup of every descendant process. Use trusted commands only. This collector does not contact Hermes or update workflow state.

### Check whether a verdict still matches your checkout

1. From Orchestra's root, collect evidence with `--bind-checkout`. Save the JSON **outside the checkout being checked**, so the receipt itself doesn't change the observed files:

   ```sh
   python -B -m scripts.project_workflow evidence --repo . --kind test \
     --bind-checkout -- python -B -m unittest discover -s tests \
     -p test_project_workflow.py > ../orchestra-check.json
   ```

2. Before using the record, compare it with the checkout:

   ```sh
   python -B -m scripts.project_workflow evidence-status --repo . \
     --record ../orchestra-check.json
   ```

The comparison returns `matches` (`0`), `stale` (`1`), or `unverified` (`2`). It compares the recorded Git commit, staged entries, and bytes of tracked and non-ignored untracked regular files, including staged and unstaged differences. The check keeps its observed exit code: if it exits zero but changes the observed checkout, the collector reports `not_verified` instead of `pass`. If the initial checkout can't be observed, the collector doesn't launch the check. The collector refuses hidden index entries, conflicts, submodules and symbolic links rather than treating them as ordinary files.

`matched_before_after` records two matching observations, not an atomic snapshot. The scan doesn't cover ignored build products, dependency environments or external files; it can't detect a change that was undone between observations. A matching receipt does not confirm that the check passed, authenticate the receipt, or approve a workflow.

### Preview evidence before recording a workflow check

Use the local preview to review saved check records without running any of their commands or recording workflow checks. From Orchestra's root, run:

```sh
python -B -m scripts.project_workflow evidence-preview --repo . \
  --record ../orchestra-check.json
```

Repeat `--record` for additional receipts, or use `--bundle` with a UTF-8 JSON object whose `schema` is `orchestra.check-evidence-bundle.v1` and whose `records` array contains the receipt objects, not paths. The preview accepts one to 32 receipts. An individual `--record` file can be up to 64 KiB; a `--bundle` file can be up to 256 KiB. Malformed input prevents previewing the whole batch.

The preview shows each **reported verdict** separately from the **checkout comparison**. A failed check can match the current checkout, and a reported pass can be stale. Omit `--repo` to skip checkout comparison. Add `--json` for structured output with comparison reasons. Exit `0` means the preview succeeded, regardless of the reported results; `2` means the preview couldn't be produced. Neither mode echoes command arguments. Review the source receipts before deciding whether to record a check in Desktop for the exact workflow run and artifact.

### Rehearse a feature or bugfix locally

From Orchestra's root, run either example with Python and Git on your development machine:

```sh
python -B examples/local_workflow.py feature
python -B examples/local_workflow.py bugfix
```

The feature adds `farewell`; the bugfix trims spaces around a name. Each creates a temporary Git repository, recommends the appropriate playbook, observes a failing assertion, edits the sample, and passes the same check. The preview shows the original failure as `stale` and the passing record as `matches`. The example cleans up its temporary repository and receipts. It does not change your checkout, contact Hermes, or record workflow checks.

### Prepare a review worksheet

From Orchestra's root, combine the uncommitted change inventory, saved check results, and any decisions you explicitly want a reviewer to consider:

```sh
python -B -m scripts.project_workflow review --repo . \
  --record ../orchestra-check.json --decision "Confirm the rollback plan"
```

Use `--json` for a structured worksheet. You can omit receipts and decisions, repeat `--record` or use `--bundle`, and supply up to 32 `--decision` entries of 500 characters each. The worksheet includes supplied decision text, so don't put credentials or private data in it.

Add `--base BASE_COMMIT` to include committed changes separately from the index
and working tree. Replace `BASE_COMMIT` with the full lowercase ID of the local
ancestor you intend to review against. The worksheet records both commit IDs and
compares their trees, without fetching or reading file contents into the report.
A rename counts as one deletion and one addition. Counts cover the whole delta;
each inventory displays at most 100 rows. The command does not choose a base for
you. A missing, abbreviated, or non-ancestor base makes the worksheet incomplete
without hiding the other sections. In JSON, `--base` adds `committed_scope` under
`orchestra.review-worksheet.v2`; omitting it preserves the v1 format.

The committed delta, uncommitted inventory, and receipt comparison are separate
observations, not an atomic snapshot.

Exit `0` means the worksheet rendered, even if checks report failures, evidence is stale, or decisions remain open. Exit `2` means an input or inventory couldn't be processed. The worksheet preserves available sections when a scan or receipt read fails. It doesn't run checks, record results, or approve a change.

## Check that a regression test catches the old behavior

Use `prove_test` when a passing `unittest` case isn't enough to show that it
catches the bug. Run it from the Orchestra checkout against a trusted local
Python project. The test must run with the standard library and the project's
Git-visible files. Temporary copies are not a sandbox; don't run untrusted code.

```sh
python -B -m scripts.prove_test --repo PROJECT_ROOT --base BASE_COMMIT \
  --test-file test_trim.py --implementation trim.py \
  --test-id test_trim.TrimTest.test_padded \
  --expected-assertion trim-padded-text
```

Replace `PROJECT_ROOT` with the project checkout root and `BASE_COMMIT` with
the full local ancestor ID. Use paths relative to that root and specify the
exact message from the test method's `AssertionError`. The command captures
one candidate and runs fresh copies at the same path. It substitutes only the
implementation file's Git blob in the middle copy. It refuses Git-visible
Python bytecode caches rather than risk testing stale code. It doesn't check
out the historical tree, use ignored files, or modify the source or index.

Exit `0` reports `verified` only for pass → expected assertion → pass and a
matching checkout readback. A wrong assertion, import error, timeout, edit to
the observed checkout, or always-passing result returns `not_verified` (exit
`2`). The JSON records the node, file digests, and observations, not raw test
output. It is a local regression result, not a workflow check receipt or approval.

## First slice: one verification entry point

`python -B scripts/verify.py` runs the Python suite, structural tool-schema lint, and Desktop syntax and test checks. Full Python discovery has a 30-minute limit because process-heavy Windows fixtures can exceed 15 minutes. A timeout is **not verified**, never a pass. Both portable and host checks isolate home and temporary paths and forward only operating-system process settings. The portable mode also accepts an explicit `ORCHESTRA_REACT_ROOT` pointing to a test `node_modules` directory; it never discovers React in a Hermes profile. To reproduce the CI check locally:

```sh
python -m pip install --disable-pip-version-check -r tests/requirements-ci.txt
npm ci --prefix tests/react --ignore-scripts --no-audit --no-fund
python -B scripts/verify.py --require-react --require-api
git show --check --diff-merges=first-parent --format=oneline HEAD
```

The Git check covers whitespace introduced by `HEAD`, not uncommitted changes. Plain local runs can skip optional API and React tests when their dependencies are absent. CI requires both: `--require-api` runs the policy and retained activity HTTP suites as distinct gates and reports skipped coverage as **not verified**. The portable API tests use FastAPI, real HTTP responses and a disposable SQLite store; they do not require Hermes or prove the real host's admission boundary.

Portable verification prints a non-blocking advisory if the checkout's
`AGENTS.md` exceeds 5,000 bytes. Keep it concise where practical, but retain
architecture, constraints, and handoff details agents need to work correctly.
The advisory does not truncate the file or affect the exit status. Hermes
controls prompt truncation separately through `context_file_max_chars`; an
explicit value of 20,000 sets a 20,000-character cap. Without an override, the
pinned Hermes version uses 20,000 characters as its fallback and can use a
higher limit for larger model windows. Orchestra does not change that setting.

`--require-react` renders a minimal element before the separate `desktop-react-tests`
gate. If the required fixture or Node runtime cannot render it, that gate is
**not verified** (exit `2`). The Desktop unit checks still run. An assertion
failure in any check remains a failure (exit `1`), even if another check is incomplete.

The portable Python suite requires `ruamel.yaml` for the registration contract. It reads `plugin.yaml` and calls the shipped `register(ctx)` with a recording context and stubbed Hermes imports. The manifest and entry point must each match the fixed tool and hook allowlists; the entry point must also register exactly the shipped on-demand workflow skill, the Orchestra provider, and the two operator entry points. A second registration of the same name also fails. This checks the plugin's declared and emitted surface, not actual host loading or tool deferral.

To check only Orchestra's tool schemas, run:

```sh
python -B -m scripts.lint_tool_schema
```

The check reads the actual Orchestra registration and generates delegation
parameter fragments with empty and configured alias catalogs. It rejects
duplicate tool names, missing tool or delegation-field descriptions, and
malformed `required` lists under `properties` and `items`. It does not inspect
other Hermes tools, interpret JSON Schema references or composition, or access
a profile. An invalid schema exits `1` with the field path.

`python -B scripts/verify.py --host-source HERMES_SOURCE` uses the current interpreter and an explicit Hermes checkout. Replace `HERMES_SOURCE` with the checkout path and use an interpreter with Hermes's dependencies. The verifier runs the host suite, then registration smoke both in-process and through a real plugin-host child. It uses a disposable home, does not forward provider credentials from the caller's environment, and disables project plugins and dependency provisioning. The smoke checks authenticated dashboard requests, policy save/readback, stale-revision refusal, session ownership, and route admission without invoking a model. It does not test the user's gateway or Desktop UI.

Use the separate modes rather than a single always-heavy command: the common path needs neither Hermes nor a profile, while callers who change a host seam can request its proof directly. Do not dynamically discover or execute check commands from agent-authored text.

To exercise the Timeline across the backend-to-renderer boundary, install the checkout's locked React test dependencies and add `--timeline-render` to the host invocation. The check renders the authenticated `/overview` response from the real admission and workflow fixtures with the Desktop module copied into the disposable home. Expect a `PASS host-timeline-render` line in each selected registration mode. This is a React check with the SDK imports stubbed, not a native Electron or live provider test.

Add `--rollback-rehearsal` to `--host-source` to check both baseline registration modes. It uses Hermes's backend setter in a temporary profile: select Orchestra from the saved delegation config, record fixture admissions, restore the saved default backend while activity returns 503 and policy is still enabled, then disable the fixture's registration and prove the default route still resolves. It compares the SQLite contents before and after the whole rollback without writing policy in between. Expect a `PASS host-rollback-rehearsal` line in each isolation mode. It does not start a child or verify native Desktop, running sessions, or a production rollback.

Add `--workflow-lifecycle` to `--host-source` to exercise workflow evidence with the locked React fixture. The registered Hermes tool creates and advances synthetic runs. An attached in-process CLI parser records synthetic attestations and refuses approval for the wrong artifact; this is not full CLI startup. The ASGI dashboard test refuses an anonymous write and verifies the authenticated save by independent readback. The renderer checks approved, historical, and archived snapshots using React server-rendering with SDK imports stubbed, not a browser or native Electron. No provider is configured and the scenario does not invoke one. The disposable home and scrubbed environment are fixture isolation, not an OS network sandbox; use a trusted host checkout and React dependency root.

The base host suite also checks legacy migration across the converter CLI and authenticated dashboard router. Conversion leaves the test home and policy unchanged. The dashboard rejects an unauthenticated save, accepts the exact disabled draft, refuses a stale write, and shows zero admissions after a route is refused because policy is disabled.

## Reproduce the local host check

The fresh-route check passed against an unmodified Git archive of Hermes commit
`a6a705983d77be85fa50121eb5f7768f4f6c321d`, tree
`0226d3eb1179b675d4cc54ea522c58d9244c3b04`. The older host `0d1146454c1f`
passes registration but fails the new check. Use a host repository that
contains that commit and a Python interpreter with its dependencies. From an Orchestra
checkout, run the following with a scratch directory outside either checkout:

```sh
HOST_REV=a6a705983d77be85fa50121eb5f7768f4f6c321d
git -C "$HERMES_REPO" rev-parse "$HOST_REV^{tree}"
git -C "$HERMES_REPO" archive --format=tar -o "$HOST_ARCHIVE" "$HOST_REV"
test "$(git get-tar-commit-id < "$HOST_ARCHIVE")" = "$HOST_REV"
tar -xf - -C "$HERMES_SOURCE" < "$HOST_ARCHIVE"
"$HERMES_PYTHON" -B scripts/verify.py --host-source "$HERMES_SOURCE"
```

Set `HERMES_REPO` to the source repository, `HOST_ARCHIVE` to a new scratch
tar path, `HERMES_SOURCE` to an empty scratch directory, and `HERMES_PYTHON`
to the interpreter path. Stop if any command fails; record the tree ID and
test results together. `--host-source` tests the bytes in the supplied
directory. It does not verify a Git revision or inspect working-tree status.
Use the archive rather than inferring provenance from a checkout's HEAD.
Expect separate
`PASS host-tests`, `PASS host-registration`, and `PASS host-registration-ipc`
lines. On Windows, the native symbolic-link test reports a skip if the process
lacks that privilege. The hosted refusal test can log a `DelegationRouteError`
wrapped in `ValueError`. The smoke checks registration, admission, and the
resolved provider, model, and endpoint for a fresh named route under an `auto`
local parent. It does not exercise continuation, child transport, or provider
execution. CI does not run this host mode. These results don't authorize installation.

For the experimental v2 admission bridge, append `--classified-admission`
and use the patched host source, not the unmodified archive. The extra native
and hosted checks cut over a disposable database and use two distinct
canonical `custom:` selectors with the same model. They verify authenticated
policy write and independent readback, that duplicate and unproven selectors
leave the revision unchanged, that both budgets are counted independently,
and that an exhausted budget refuses another admission. The dashboard requires
an authenticated host-supplied selector snapshot to save enabled v2 policies;
without one, the policy can still be read or disabled, and usage is unknown.
The snapshot proves declaration identity, not final endpoint or transport.
The binder is a fixture; neither credentials nor inference are tested. The
harness cutover is disposable-only. Operators use the documented
`storage-preflight` and `storage-cutover` commands with explicit approval.

Append `--bound-start-gate` with the separate experimental launch overlay to
exercise the real child builder, runner and v3 ledger together in a disposable
home. This check refuses to report a pass without the overlay and its fixtures.
It covers mismatched bindings, stops during commit, saturated admission workers,
and late or lost replies without sending provider requests. A timed-out attempt
may already have a debit; verify it with the read-only receipt lookup, never by
retrying the write. The routing smoke also uses the normal `delegate_task`
entry point and a registered in-process provider: identical sibling routes
receive separate attempt IDs, malformed grants never start a conversation,
and older retained and durable routes refuse replay after the mode changes.
Conversations are stubbed.

Use `--bound-start-ipc` to additionally require the deadline-aware pipe tests and
a smoke test with the Orchestra backend running in a separate Hermes plugin
process. It drives `delegate_task` through the real SQLite ledger and checks the
JSONL frames in both directions for synthetic connection material and verifies
that the reverse lookup returns only selector identity. This checks the IPC
payload, not the worker's environment. An ineligible binding spends
nothing. When a successful commit acknowledgment is withheld, the child does
not start and a separate read finds the receipt without spending again. If
every considered route is capped, the proposal returns only a fixed
`admission_limit` code. Hermes rejects it before binding or committing a start.
The host test also rejects unrecognized or widened refusal documents without
displaying their content. This
verifies the local admission path, not provider inference, billing, store
replacement, or readiness for live cutover.

Add `--bound-start-loopback` to propose two tasks for the same last slot in
both isolation modes. Exactly one child sends an HTTP request to an ephemeral
`127.0.0.1` Chat Completions fixture. The endpoint checks the exact model,
synthetic credential, and recorded admission before returning its streamed
marker. The other child is refused at commit, with a refusal event but no
second request, receipt, or debit, even with an eligible fallback. The admitted
child must refuse `continue` both with its retained record and after the fixture
removes that record to force durable lookup. Neither attempt can send a request
or change the child record, admission ledger, receipts, or audit rows. A fresh
spawn pinned to the exhausted alias must report `admission_limit` and record a
route refusal at the observed policy revision, without another HTTP request or
debit. Combine this flag with `--timeline-render` to render the authenticated
`/overview` from the same completed and refused delegations.
Both isolation modes must show **Route admitted** and **Route refused** in the
Routes filter and the revision in the Policy filter. The two refusal rows
distinguish selection-time exhaustion from commit-time exhaustion. This does
not imply coverage of all child-start failures.
The test process guards its Python
socket paths and skips unrelated model discovery and title calls. This is
not an OS network sandbox, a test of a remote provider, or a native Desktop
trial. The report records assertions and counts, not the fixture credential
or raw requests.

### Prepare the patched admission fixture

Use a trusted local Git repository with the pinned Hermes commit and no
`info/attributes` overrides. Use Git that supports `--no-lazy-fetch` and Python
with `tarfile.data_filter` (patched 3.11 or newer). Set `HOST_OVERLAY` to
`orchestra-host-admission-overlay.patch` from the review evidence. That patch
is not included in the Orchestra runtime. Use an existing, writable scratch
directory with at least 1 GB free for `SCRATCH_DIR`.

### Verify an exact candidate and keep its evidence together

Before creating the local candidate commit, run `python -B scripts/verify.py` and the mstack commit gate from the Orchestra checkout. The gate is an external dependency supplied by the installed `mstack:commit` skill, not a script bundled with Orchestra. Stage only the intended files. Run `gate.py check` with the exact commit message before committing, then `gate.py last --files` with the same file list. Keep those results separately from the candidate lanes. If the gate is unavailable or refuses the change, do not bypass it.

Run the release harness from a trusted Orchestra checkout with the
pre-provisioned test interpreter and locked React fixture. Pass a full
Orchestra commit ID and the checkout roots, not a branch or directory below a root:

```sh
"$HERMES_PYTHON" -B -m scripts.verify_candidate_release --repo "$ORCHESTRA_REPO" \
  --commit "$ORCHESTRA_COMMIT" --hermes-repo "$HERMES_REPO" \
  --admission-overlay "$HOST_OVERLAY" --react-root "$REACT_NODE_MODULES" --scratch "$SCRATCH_DIR"
```

The command loads the nominated React fixture and renders a minimal element.
It then exports the named commit and runs a read-only publication privacy
preflight on that exact tar before extraction. If the scan is clean, it checks
the extracted file inventory and bytes against its Git tree, compares the
packages, runs the portable suite with React and API required, and runs the full
pinned Hermes lane. The portable lane has a 35-minute deadline, allowing up to
30 minutes for Python discovery plus time for the other portable checks. A
timeout remains **not verified**, even if the independent checks pass. If the
archived commit includes the child-outcome or Basalt overlay, the release gate
requires its tests and matches its patch digest against the host's preparation
record. Basalt requires the child-outcome overlay. Each invocation has its own directory;
it never tests changes in the source checkout.
On exit `0`, the schema-2 `receipt.json` records the run ID, Orchestra and
Hermes revisions, overlay digests, both package roots relative to the receipt,
and SHA-256 digests for the candidate archive and each of the three logs. Its
`privacy` report identifies the same archive digest. Check the receipt before
using the logs. The package check compares files on disk; it does not prove
which files a running process loaded.

To run only the privacy preflight on an uncompressed candidate tar, run:

```sh
python -B -m scripts.candidate_privacy "$CANDIDATE_TAR"
```

Set `CANDIDATE_TAR` to the exact Git export. The scanner checks credential-file
names and selected private-key, token, and personal-home path literals. It
reports rule codes and member ordinals, not matched values or member names.
Exit `0` means none of its rules matched, `1` means a disclosure was found, and
`2` means the scan could not finish. On failure the release runner retains the
archive and a redacted `privacy.json` but does not extract the source or issue
a pass receipt. Do not share a failed archive. The scan is limited to the tar;
it is not a general secret audit or a replacement for the Hermes install scan.

Open `release-summary.md` next to the receipt for a human-readable account of
the three successful lanes, unverified coverage, and operator actions. The
summary links to the receipt and logs without copying their output. Keep these
files together, and use the summary only with the completed receipt from the
same run. The summary does not ingest local check reports or grant approval.

Exit `1` means a mismatch or failed test; exit `2` means verification could not
finish. A stopped or failed run retains diagnostic output but produces no pass
receipt. Treat the checkout, candidate code, interpreter and dependencies as
trusted inputs. The export is writable: the checks detect changes that persist
at verification checkpoints, not modifications made and restored between them.
The receipt is local evidence, not a signed attestation, a native trial, proof
of provider execution, or permission to install.

#### Check an evidence bundle after transfer

From a trusted Orchestra checkout, compare a candidate ZIP or extracted evidence
directory with candidate IDs from your review record, not from the bundle itself:

```sh
python -B -m scripts.verify_candidate_receipt --bundle "$EVIDENCE_BUNDLE" \
  --commit "$ORCHESTRA_COMMIT" --tree "$ORCHESTRA_TREE"
```

Set `EVIDENCE_BUNDLE` to the ZIP or directory with `receipt.json`,
`candidate.tar`, `package.log`, `portable.log`, and `host.log` at its root.
For ZIP input, the file and the combined uncompressed size of those five
entries must each fit within 64 MiB. Set `ORCHESTRA_COMMIT` and `ORCHESTRA_TREE`
to the full lowercase IDs you intend to review. The command
returns `0` for **match**, `1` for **mismatch**, or `2` for **not verified** when
required evidence is missing or invalid. It checks the receipt's candidate IDs,
the commit recorded in the tar header, and the four file digests. For schema 2,
it also checks that the receipt records a clean privacy scan of the same digest;
it does not rerun the scan. Historical schema-1 receipts remain readable and
are explicitly reported as having no privacy preflight. Verification does not
extract or execute bundle contents, authenticate the receipt, validate the
separate source and Desktop copies, or attest that the recorded tests ran. Use
[the supervised trial checklist](supervised-trial.md) to verify the loaded files
and runtime behavior separately.

### Run the pinned host lane by itself

From a verified, clean Orchestra candidate export, run the complete pinned
host gate with the pre-provisioned Hermes-compatible interpreter and locked React
fixture (set `ORCHESTRA_REACT_ROOT` if the fixture is outside the export):

```sh
"$HERMES_PYTHON" -B -m scripts.verify_pinned_host --hermes-repo "$HERMES_REPO" \
  --admission-overlay "$HOST_OVERLAY" --scratch "$SCRATCH_DIR" \
  --provider-guard --session-routing --worker-runtime
```

This checks the pins, prepares a new host source, prints the preparation receipt,
and runs the full host lane below. Both the source and the child home and temp
directories are under the disposable scratch directory; it is removed on exit.
Pass the Hermes checkout root, not a subdirectory. The resolved scratch path
must be outside both checkouts. A bad pin or unavailable
preparation input reports **not verified** and does not run the host suite. The
required transport suite must run without skips, and cleanup cannot turn a test
failure into a pass or an incomplete result.
Keep the complete log and the exact candidate ID together. This command is an
offline release gate; the GitHub workflow still runs only portable checks.
It neither validates an installation nor approves one.

Add `--basalt` to the pinned lane to include the child-outcome and Basalt
overlays. The Basalt tests use a synthetic loopback service in both plugin
isolation modes. They check exact-model readiness before admission, refusal
without a request or debit, and recovery after the worker exits. They also
hold an active worker across sibling and nested attempts to switch models and
check that an explicit refusal never uses an otherwise eligible fallback.
The gate then prepares a separate pinned admission host without the Basalt
overlay and requires zero HTTP requests, receipts, and debit with the fixture
online in both isolation modes. This is not a stock Hermes, real provider,
or native Desktop test.

Use `--parallel-slots` to isolate the session-slot layer. It includes the Basalt lane
and additionally checks the session-slot overlay. The local HTTP fixture holds
real Hermes workers open, checks refusal without a receipt for alias and
session limits, then closes the workers and checks that the slots are reusable.
It exercises both plugin isolation modes; it does not use your normal profile.

Use `--provider-guard` for the combined candidate. It adds the
[provider guard](patches/orchestra-provider-guard.patch), then the
[resident identity overlay](patches/orchestra-resident-identity.patch). The
candidate receipt binds both overlay digests. In both isolation modes, the
loopback checks exercise the optional cap and readiness gates, then prove that
a renamed registered engine keeps its residency protection while a separate
endpoint named `custom:basalt` remains generic. The gate also tests the legacy
refusal against a distinct pre-guard fixture. These checks do not replace the
native Desktop and retained-profile verification.

The provider cap counts distinct active exact model IDs. **Parallel** still
limits workers for an alias. A provider cap of one allows four Qwen workers
with **Parallel** set to four, but no different model on that provider until
the last Qwen worker exits. Basalt residency remains an independent limit.

Add `--session-routing` to `--provider-guard` for per-chat admission. The
[full host overlay](patches/orchestra-session-routing.patch) follows the provider
and resident-identity overlays; the separate
[outcome-only overlay](patches/orchestra-session-routing-outcome.patch) runs on
the pre-guard fixture. Do not apply both to the same source. The candidate gate
requires both exact patch digests, the host routing tests, and real admission
checks in both plugin isolation modes. They verify that one chat can request
an otherwise eligible route while another cannot, that a model cannot supply a
session ID, and that reset returns the chat to off. They make no requests to
configured providers. The full overlay makes the native scheduler consult the
owning chat's policy before it creates a stand-in or resumes a worker.

Add `--worker-runtime` to verify worker access and supervision on that stack.
The preparation receipt records all three runtime overlay digests. The guarded
check constructs a real Hermes child from an ordinary Orchestra assignment and
requires an empty tool surface and no skills, even when the parent has tools.
It also checks the 15-minute supervision interval, exact owner, and stale
check-in refusal. The parent-only Judge test uses a local HTTP fixture in both
plugin isolation modes. It checks that disclosure consent and exact-version
plan approval remain separate, turning gates off skips the Judge without
skipping owner approval, and that the native scheduler refuses to resume a
worker while the owning chat is pending approval or has routing off. The
pre-guard negative fixture does not include the runtime overlays. A pass is
isolated evidence, not a live-provider test.

When repinning a host patch on Windows, normalize the patch to LF before
recording its digest. Confirm it with `git apply --check --whitespace=error`
in the freshly prepared fixture, not in a directory where Git can discover
the plugin's checkout and skip host-only paths.

On Windows, pass a short scratch path. An extraction failure reported as
`Fixture operation failed: FileNotFoundError` before `PREPARED pinned-host` can
come from the length of a nested archive member, even when the repository and
overlay exist. Retry with a shorter fresh scratch directory; don't skip the
host lane.

For diagnosis, keep a prepared fixture and select checks individually:

```sh
"$HERMES_PYTHON" -B scripts/prepare_host_fixture.py --hermes-repo "$HERMES_REPO" \
  --admission-overlay "$HOST_OVERLAY" --scratch "$SCRATCH_DIR"
```

A successful run prints one JSON receipt: the fresh `host_source` path, the
pinned Hermes commit and tree, and SHA-256 digests for the archive and each
applied patch. The helper checks patch bytes, exports the commit rather than the
working tree, and applies the consolidated admission patch followed by the
[refusal](patches/bound-start-refusal.patch), [deadline](patches/bound-start-deadline.patch),
and [ordered assignment steps](patches/ordered-assignment-steps.patch) follow-ups.
Waiting for a single transport attempt continues until its monotonic
deadline or a completed result; a premature wait timeout does not cancel or
retry the request. The helper does not fetch missing
objects, install anything, start Hermes, or run any tests. If preparation
fails, don't use that run's output as a host source.

Set `HERMES_SOURCE` to the receipt's `host_source` path and run the gate:

```sh
"$HERMES_PYTHON" -B scripts/verify.py --host-source "$HERMES_SOURCE" \
  --classified-admission --bound-start-ipc --bound-start-loopback \
  --timeline-render --rollback-rehearsal --workflow-lifecycle --context-budget
```

Use the locked React fixtures for `--timeline-render` and `--workflow-lifecycle`.
The host renderer runs the same dependency preflight as the portable React gate.
If React cannot run, every affected host check reports **not verified** (exit `2`).
Host checks that don't need React still run. A failed assertion, including a
renderer assertion after successful preflight, still makes the aggregate fail (exit `1`).
Record the preparation
receipt, gate output, and exact Orchestra candidate separately. A preparation
receipt isn't a test verdict and doesn't attest later changes to the output
directory. Gate results from a dirty Orchestra checkout are development
evidence only. Remove the disposable fixture after you have saved the evidence.

## Acceptance checks

- A missing host checkout, unavailable executable, elapsed timeout, or Python suite with zero passing tests and no failures is **not verified**, not green. A test failure is **failed**. Result codes: 0 for all selected commands passing, 1 for failure, 2 for an incomplete run with no failed commands.
- Both Python and Desktop suites run in portable mode, regardless of the caller's inherited host smoke toggle. The host mode points subprocesses at the explicit checkout and disposable home.
- Run both modes with real binaries, then record observed skips and unsupported surfaces. This is command evidence for the checkout at execution time, not an attestation for a Git commit or an immutable snapshot.
- The portable verifier advises above 5,000 bytes for `AGENTS.md` without failing the run. The shipped workflow `SKILL.md` has a separate 1,536-byte source gate. Neither threshold measures runtime tokens; see [Request-context measurement](#request-context-measurement).

## Request-context measurement

Run `python -B scripts/context_request_smoke.py --host-source HERMES_SOURCE` with the host interpreter and a disposable patched checkout. This captures requests at a fake Chat Completions client after Hermes assembles the real messages and tools. Each concurrent run owns its scratch directory and gives each scenario an empty home. There is no provider inference.

For the pinned fixture, `verify.py --host-source HERMES_SOURCE --context-budget` (or the standalone script's `--require-budget`) turns measurement into a gate: initial messages plus tools may grow by at most **2,048 bytes**, top-level tool schemas by at most **768 bytes**, and the catalog response may occupy at most **896 bytes**. The initial tool names must stay unchanged, and the model must reach the workflow tool through the deferred bridge. Reference measurements on candidate `677d879` were 2,024, 743, and 680 UTF-8 bytes respectively. This is a canonical JSON fixture, not a production token count or cost estimate. The disabled fixture has no installed skills; enabling the first skill also introduces Hermes's shared skill index instructions. If the pinned host changes, inspect the new diff before changing these ceilings.

In that enabled-versus-disabled fixture, the first request rose from **41,153 to 43,177 bytes** of messages plus tools: **1,281** for the system-message change (including Hermes's skill-index wrapper) and **743** across two changed tool schemas. The number of top-level tools stayed at **19**; the catalog was listed through tool search, not embedded in the initial request. Calling the catalog appended a tool exchange, with **680 bytes** of catalog response content. These measurements depend on the fixture's configured toolsets and available skills. They are not a comparison with Orchestrames or a quota for the user's sessions.
