# Four-stack workflow integration

Use this checklist to plan and verify changes in the checkout harness and operator views. Do not bulk-import upstream packs or add model-visible tools. Installation, native host acceptance, live model calls, and release actions remain separate operator decisions.

| Task | Deliverable and local acceptance |
|---|---|
| O128 | Preserve the inline alias editor, explicit pins, queue-local detail, and file picker. Verify the source and exact local candidate separately from supervised native use. |
| O129 | Use the trusted check-suite manifest for a behavior-to-proof map. Show expected behavior, reported observation, surface and gaps in the existing read-only receipt preview. Confirm native Desktop stays not exercised by checkout commands. |
| O130 | Validate declared delegation lanes for overlap and check returned committed diffs against allowed files, including both rename endpoints. This is not a sandbox. |
| O131 | Select a clean ancestor for delta review, carry unresolved findings and measure review growth from a fixed checkpoint. No approval or QA result transfers. |
| O132 | Read advisory verification floors from an explicitly trusted ancestor. Missing or invalid trusted data cannot produce a weaker verified plan. |
| O133 | Surface blockers in the existing paged workflow queue and separate configured from observed and unavailable signals in fixture-first host diagnostics. No poller or writes. |
| O134 | Compare previously collected matching evaluation cases offline, report critical regressions and uncertainty, exercise grader controls, and show advisory budgets with unknown kept distinct from zero. No provider call. |
| O135 | Pin a visual baseline and renderer identity for selected UI states. A changed render or missing baseline must be apparent; browser output cannot attest native Electron. |
| O136 | Attribute already-red named checks against a matching base; characterize flaky tests with bounded repetitions. Neither diagnostic changes a verdict. |
| O137 | Compare explicit local performance workloads, with alternating order and a work-count check before reporting paired differences. The fixed single-command probe remains available. |
| O138 | Plan dependencies, proof predicates and file boundaries without scheduling; retain local decision rationale separately from permissions. |
| O139 | Draft release notes from new committed candidate fragments, excluding working-tree changes. No tags or publishing. |
| O140 | Review actual diff, run integrated and exact-candidate checks, align handoff and atlas, and keep any remaining operator gates visible. |
| O148 | Price a caller-supplied evaluation budget plan offline: per-purpose calls, elapsed time and cost; keep estimated, metered and unknown separate; show caps without claiming enforcement. No provider calls. |
| O149 | Render append-only evidence-ledger TSV rows from a bounded offline plan: monotonic ids after any existing ledger, formula-prefix neutralization, advisory and never edits the ledger. |
| O150 | Compare whitespace-preserving Git patch IDs for a reviewed and a current commit to report `reusable` or `rerun`; path-scoped, offline, never proves a run passed. |
| O151 | Check a mode plan's read-set files and worker-card word counts against caller-supplied limits offline; advisory, no host mode or provider call. |

## O129 interface

The existing check-suite manifest can optionally contain behavior coverage rows (`id`, `behavior`, `surface`, `expected`, `check`). `check` is a 1-based index into the same manifest or `null` for a deliberately unexercised row. A native Desktop row must be manual (`null`): standard checkout commands are not a supervised native trial. A named behavior and a linked command are a declared mapping, not centrally validated assertions about what the command tests. The preview keeps the checked command and its checkout comparison separate from the stated expectation. It shows only structured command outcomes, not arbitrary terminal output or credentials. The manifest may also set a top-level `deadline_seconds` (1–3600); once the suite deadline expires, the running check times out and later checks are blocked. Legacy receipts and previews remain accepted. A preview creates no check record and grants no approval.

## O130 interface

```sh
python -B -m scripts.lane_check --repo REPO --plan PLAN.json
python -B -m scripts.lane_check --repo REPO --plan PLAN.json --lane ID --head COMMIT
```

`PLAN.json` has `{base, lanes: [{id, paths}]}` with a full base commit ID. Without `--lane` the tool checks that declared lanes are pairwise disjoint at that base. With `--lane` and `--head`, it compares the returned commit's net tree against the base and reports files outside the nominated lane, including both endpoints of a rename. Exit `0` is a pass, `1` a scope violation, and `2` not verified (including unavailable or truncated Git scope). The checker resolves the repository and nominated commits before it treats overlapping claims as a scope failure. This is a net-difference check, not a sandbox, an intermediate write monitor, or a worktree inspector.

## O131 interface

```sh
python -B -m scripts.review_continuity --repo REPO --base BASE --checkpoints CHECKPOINTS.json
```

The checkpoint fixture uses schema `orchestra.review-checkpoints.v1` with `base`, `first_reviewed` (fixed first reviewed commit or `null`), oldest-to-newest `checkpoints` (`{revision, clean}`), and `unresolved_findings` (`{id, summary}`). Git verifies lineage; the authored `clean` claims are not authenticated. A clean reviewed ancestor narrows the delta scope, unresolved findings carry forward, and `growth` reports text and binary changes from `first_reviewed` to the current head. A missing or unusable checkpoint falls back to full review. The report is advisory and never transfers a prior pass, judge verdict, or approval.

## O132 interface

Add a trusted `.orchestra/proof-floor.json` file to a base commit:

```json
{"schema": "orchestra.proof-floor.v1", "required_lanes": ["host.context-budget"]}
```

Run `python -B -m scripts.verification_plan --trusted-base TRUSTED_COMMIT` (or add `--base` for a separate scope range). The candidate may recommend additional lanes but cannot remove a trusted floor lane. A missing, malformed, non-ancestor, or oversized floor yields **not verified** rather than a weaker plan; the JSON report records `trusted_base` and the resolved lanes. This is advisory planning, not proof that the checks ran.

## O133 interface

Workflow queue rows include `needs_operator`: a read-only list chosen from `stale_policy`, `pending_checks`, `judge_verdict`, `approval`, and `blocked`. The queue shows these as **Evidence flags**, not prompts to approve work. It returns summaries only, starts no polling or workers, and writes nothing. Select **Refresh** to reread an open queue after an external change; a confirmed check, judge verdict, approval, archive, or policy save rereads the same filters and page. Refresh does not start a queue search you haven't requested.

`scripts/host_diagnostics.py --fixture FIXTURE.json` reports explicit `orchestra.host-diagnostics-fixture.v1` signals with schema `orchestra.host-diagnostics.v1`. Each signal keeps `configured`, `observed`, and `unavailable` separate; status is `healthy` only when configured, observed, and available. A valid configured policy with an absent registration is `unobserved`, and a timed-out read is `unavailable`; neither is healthy. The command initializes no live store, starts no daemon, and writes no configuration.

## O134 interface

```sh
python -B -m scripts.eval_regression --protocol PROTOCOL.json --cases CASES.json --arm solo|delegated PLAN.json BASELINE.json CANDIDATE.json
```

The case manifest uses `orchestra.eval-regression-cases.v1` with `plan_sha256`, `min_repeats` (at least 2), and cases that partition the plan's trials with matching planned checks. Reports use `orchestra.eval-regression-report.v1`; exit `0` writes a report and `2` refuses invalid or incompatible input. Paired true-to-false critical checks are listed even when coverage is incomplete; aggregate means are not proof of equivalence. `scripts.eval_regression.check_grader_controls` probes a pure local grader against known-good and known-broken fixtures in both orders (an always-pass grader fails). Comparison uses supplied offline captures; it calls no provider.

## O135 interface

```sh
python -B -m scripts.visual_baseline record --manifest BASELINE.json --renderer RENDERER.json --state-dir DIR --state id=file.png
python -B -m scripts.visual_baseline compare --baseline BASELINE.json --candidate-dir DIR --renderer RENDERER.json
```

The baseline uses schema `orchestra.visual-baseline.v1` with a full renderer identity (name, version, platform, viewport, fonts, theme, device scale factor) and selected PNG states with SHA-256 and dimensions. Comparison requires the same renderer identity, verifies the recorded baseline files, and reports `match`, `differs`, or `missing` per state (exit `0`/`1`; invalid input or renderer mismatch exits `2`). It captures no screenshots and launches no renderer; browser parity cannot attest native Electron.

## O136 interface

`scripts.base_red.py --base BASE --head HEAD --check CHECK --base-observation BASE.json --head-observation HEAD.json` compares two complete `orchestra.failure-observation.v1` records and committed history. It distinguishes a matching pre-existing failure from a new or unattributed one; both attribution outcomes exit `1` because a red check remains red. It runs no check and trusts the producer's observations and implicated paths.

`scripts.flaky_triage.py --repeat N --seed SEED --workdir DIR -- COMMAND...` repeats one trusted command 3–50 times with `ORCHESTRA_FLAKE_SEED`, preserves per-iteration exit codes, and reports `not_reproduced`, `reproduced`, or `consistently_failing` (`orchestra.flaky-triage.v1`; exit `0` only when not reproduced, `1` otherwise, `2` when not verified). Passing repetitions do not claim a repair.

## O137 interface

`scripts.requirements_trace.py --spec SPEC.md --test PATH --source PATH [--explicit]` scans explicit roots for R-NNN references and reports missing tests, missing source references, and orphan references (`orchestra.requirement-trace.v1`, exit `0` pass, `1` gaps, `2` invalid/unavailable scope). With `--explicit`, declare `trace-link: R-001 CTRL-name` or `trace-exempt: R-001 | reason` in the spec and one `trace-control: CTRL-name` marker in a test or source file; the report then lists links in both directions and flags dangling, duplicate, or unlinked nodes. Exemption reasons are required and do not hide a link or a deletion. Links are declarations only: the command reads files, does not run checks or inspect Git, and never proves behavior.

`scripts.perf_probe.py --repeat N --workdir DIR [--baseline-ms MS] [--threshold-pct PCT] -- COMMAND...` repeats one trusted local command, requires its expected exit code, suppresses output, and reports median, spread, noise, and a baseline change only when the change exceeds both threshold and observed spread (`orchestra.perf-probe.v1`; exit `0` measured, `1` command failure or above-noise regression, `2` not verified). It is a fixed local probe, not a provider benchmark.

## O138 interface

`scripts.phase_plan.py --plan PLAN.json [--completed ID]...` validates declared slices (`id`, `paths`, `depends_on`, `proof`) for safe file boundaries, known acyclic dependencies, and proof predicates, then reports `ready`, `blocked`, `waiting_on`, and `complete` slices. Completed predicates come only from the caller; it schedules nothing and writes nothing (exit `0` report, `2` invalid).

`scripts.decision_log.py record|report --file FILE ...` keeps project-local rationale with `id`, `decision`, `rationale`, `scope`, `supersedes`, and `links` in `orchestra.decisions.v1`. It validates and writes only on an explicit `record`; supersession is historical and the log grants no permission, install, release, or workflow action.

## O139 interface

To draft release notes from an explicitly nominated local range, run:

```sh
python -B -m scripts.release_notes --repo . --base BASE --candidate CANDIDATE
```

Replace `BASE` and `CANDIDATE` with full commit IDs. `BASE` must be an ancestor of `CANDIDATE`. The command reads added `.orchestra/changes/SLUG.md` fragments only; it does not include edits, deletions, staged changes, or working-tree files. Use one plain-text line per fragment, at most 240 characters and 1,024 bytes. The command prints a Markdown draft on success and exits `2` with `not verified` if the input or local range can't be verified. It neither writes a changelog nor creates a tag or release.

## Verification runbook and feature map

To render a project-local runbook from the example plan, run:

```sh
python -B -m scripts.verification_runbook --plan examples/verification-runbook.json
```

The `orchestra.verification-runbook-plan.v1` plan supplies a `project`, a `runbook` with `launch`, `doctor`, `evidence`, and `cleanup` steps, and `features`. Each step supplies `summary`, `command`, and `expected`. For each feature, supply `id`, `title`, `user_path`, `drive`, `subfeatures`, `gotchas`, `locator`, and `proof`. Use a repository-relative `locator`. To include an existing observation, add `recorded_state` with `status` and a repository-relative `evidence` pointer. Supported status values are `unexercised`, `recorded-pass`, `recorded-fail`, and `recorded-blocked`.

Success prints a JSON map with `verification/README.md`, `verification/features/README.md`, and one page per feature. Review the text before saving the pages in your checkout. Update the plan and rerender when the project changes. Exit `2` refuses invalid input. The renderer starts nothing and doesn't open check or evidence paths; pages and recorded states are planning material, not proof or approval. Exercise the documented feature and read back its evidence separately before recording a pass.

## Check exact committed change coverage

Use the change-proof helper before reviewing a committed candidate. Copy
[`examples/change-proof.json`](../examples/change-proof.json) to `PLAN.json`.
Replace the placeholder `base` and `candidate` with full local commit IDs;
`base` must be an ancestor of `candidate`. List every changed path in `scope`,
including both names for a rename. Supply a risk label and rationale,
requirement IDs, and check outcomes with exact-candidate evidence references.
Run from the repository containing both commits:

```text
python -B -m scripts.change_proof --repo . --plan PLAN.json
```

The `orchestra.change-proof.v1` report exits `0` for `covered`, `1` for
coverage blockers (including missing, failed, unverified, or stale checks),
and `2` for `not_verified` when the plan or Git comparison cannot be verified.
The checker verifies committed scope and compares the supplied commit IDs. It
neither runs checks nor authenticates evidence references. Use the actual
candidate gate for execution evidence; coverage isn't a test verdict or approval.

## Compare two local workloads

Prepare two trusted commands that exercise equivalent work. Each must exit `0`
and print an exact `ITEMS=20000` line once; derive that count from the work each
command actually completed. Run from the checkout:

```sh
python -B -m scripts.paired_probe --pairs 5 --timeout 20 \
  --work-token ITEMS --work-count 20000 --workdir FIXTURE_DIR \
  --rationale "Compare the same workload in the two implementations" \
  --limiter "One local CPU; watch process startup overhead" \
  --tuning "Vary input size and rerun both arms" \
  --arm-a python -B workload.py baseline \
  --arm-b python -B workload.py candidate
```

Replace `FIXTURE_DIR` with the directory containing your trusted `workload.py`,
or replace both arm commands with your own commands. Put all probe flags before
the arms. The probe runs the two argument lists without a shell, alternating
AB and BA over 5–50 pairs. It reports B−A and descriptive per-arm timings
in milliseconds. See the [captured smoke example](../examples/paired-probe.json)
for the output shape. A command's marker is a workload contract, not independent
validation of its outputs. Do not put credentials in command arguments: the
JSON report records both commands.

Exit `0` means measurements completed. A nonzero arm exit, bad marker, or stdout
overflow exits `1`. A launch error, timeout, incomplete output drain, or invalid
invocation exits `2`. Any failed run stops the probe and suppresses the paired
comparison. Results include process startup time and don't establish significance.

## Render a checkout handoff

Copy [`examples/handoff-packet.json`](../examples/handoff-packet.json) to
`PLAN.json` and replace its illustrative statuses and evidence pointers. Use
`pass`, `fail`, `blocked`, or `unverified`. Keep unanswered owner decisions
in `decisions` and state the next concrete action. Run:

```sh
python -B -m scripts.handoff_packet --repo . --plan PLAN.json \
  --base BASE --candidate CANDIDATE
```

Replace `BASE` and `CANDIDATE` with full local commit IDs. The renderer prints a
Markdown report with committed path status and up to 100 displayed paths. Exit
`0` means the packet rendered, not that its checks passed. Exit `2` means the
plan or commit range could not be verified. The renderer doesn't open evidence
pointers, execute checks, or grant approval. Review the packet before sharing it.

## Summarize human and Judge agreement

Collect labels independently and remove prompts, artifact contents, and personal
data. In an `orchestra.judge-calibration.v1` JSON file, provide 1–512 cases with
unique opaque `id` values, `expected` and `observed` labels, and an optional
`category`. Supported labels are `pass`, `rework`, and `stop`. To exercise the
command on [example labels](../examples/judge-calibration.json), run:

```text
python -B -m scripts.judge_calibration --input examples/judge-calibration.json
```

Exit `0` prints an `orchestra.judge-calibration-report.v1` JSON report with
agreement, a confusion table, Cohen's kappa, a descriptive Wilson interval,
and disagreement IDs. The report flags small, rare-label, unbalanced, or
undefined cohorts instead of inventing precision. Exit `2` refuses invalid
input. The command doesn't run the Workflow Judge, authenticate either label,
apply a pass threshold, or authorize any action.

## O148 interface

```sh
python -B -m scripts.eval_budget --plan examples/eval-budget-plan.json
```

The plan uses schema `orchestra.eval-budget-plan.v1` with `gate` (the exact command being priced), `limits` for `calls`, `elapsed_ms`, and `cost_microusd` (nonnegative integer caps or `null` for unbounded), and one to 32 `purposes`. Each purpose has an `id` and a `calls`, `elapsed_ms`, and `cost_microusd` metric of the form `{"value": N|null, "basis": "estimated"|"metered"|"unknown"}`. Unknown metrics must be `null`; estimated and metered metrics must be nonnegative integers (up to `10^12`). The report (`orchestra.eval-budget-report.v1`) keeps per-purpose metrics in plan order, sums `estimated` and `metered` separately, and counts unknown entries rather than treating them as zero. Each cap is `within`, `over`, `unknown` (a limited metric still has unknown entries), or `unbounded`; `over` wins overall. Inputs are caller-supplied and not authenticated; the command calls no provider, reads no billing, stops no process, and does not prove that a host can stop mid-turn or that admission limits are spend. Exit `0` writes a report; exit `2` refuses malformed or unreadable input.

## O149–O151 interfaces

```sh
python -B -m scripts.evidence_ledger --plan examples/evidence-ledger-plan.json
python -B -m scripts.review_reuse --repo . --base BASE --reviewed OLD --current NEW [--path PATH]...
python -B -m scripts.mode_budget --plan examples/mode-budget-plan.json --repo .
```

`evidence_ledger.py` validates an optional existing TSV ledger header and id sequence, then prints only new rows for a plan with schema `orchestra.evidence-ledger-plan.v1` and one to 64 entries. A nonempty existing ledger must end with a newline so append redirection cannot join rows; otherwise it refuses with exit `2` and writes nothing. Entry keys are exactly `id`, `kind`, `summary`, `evidence`, `result`, `actor`; ids must increase strictly after the ledger's highest id; kinds are `claim`, `artifact`, `check`, `decision`, `gap`, `approval`, `stop`; results are `pending`, `pass`, `fail`, `not-run`, `not-verified`, `observed`. Text cells reject tabs, newlines and non-printable input and prefix an apostrophe when the first character is `=`, `+`, `-` or `@` so spreadsheets do not evaluate them. It never edits the ledger, runs checks, calls providers or authenticates evidence.

`review_reuse.py` reads local Git objects only. It uses `git patch-id --verbatim` for both diffs from the same base to preserve whitespace, including spaces inside string literals. It reports `reusable` when the IDs match and `rerun` when they differ. Use the result as an advisory comparison, not a substitute for fresh candidate checks or proof that a previous run passed. The helper makes no changes to Git or workflow state and calls no providers. Exit `0` writes an `orchestra.review-reuse-report.v1` report; exit `2` refuses malformed input, bad scope, unavailable objects, unsupported patch-ID mode, or an empty diff.

`mode_budget.py` counts whitespace-delimited words in up to 32 listed local checkout files (64 KiB each, resolved inside the repo root) and in a supplied worker card, then checks them against caller-supplied `read_set_words` and `worker_card_words` limits (default example 2,000 and 300, schema `orchestra.mode-budget-plan.v1`). Report `orchestra.mode-budget-report.v1` gives each item and `within`/`over` per cap; it never enforces a mode, reads provider state or spends tokens. Exit `0` writes a report; exit `2` refuses malformed, unreadable or escaping input.
