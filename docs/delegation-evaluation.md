# Compare selective delegation against a solo agent

The checkout-only scorecard compares matched trials. It does not run agents,
read session logs, inspect billing, or verify the provenance of observations.
Nothing here installs or enables Orchestra.

## Freeze the experiment before running it

1. Use disposable, independent checkouts from the same starting revision.
   For a pilot, include a bounded task that should stay solo, a change with an
   independent verification lane, and a multi-file change whose independent
   subtasks can actually overlap. Repeat each with a fresh session per arm.
2. Save a protocol with exact task inputs or immutable fixture references,
   the primary model and effort, allowed tools, route policy, task/time budget,
   run order, and grading rules. Use the same primary model and effort in both
   arms; only the delegated arm may use the predefined helper policy. Alternate
   arm order across repetitions and avoid running competing arms concurrently.
   Optionally compare a third reference separately; the scorer has two arms.
3. Assign unique trial and check IDs in the plan. Prefer tests or a fixed,
   arm-blind rubric written before seeing output. Freeze the protocol and plan
   bytes and record their digests before executing any trial.
4. Record every scheduled trial. Measure elapsed wall time from submission
   through delivery and verification, including retry time. Sum actual
   attributable USD charges for the parent, every child, retries, and any
   verification model. Convert to integer millionths of a USD under the same
   accounting convention in both arms. Do not use a posted rate as a charge or
   assume a subscription makes marginal cost zero. Use `null` when attribution
   is unavailable. A known zero needs evidence. Grade failed runs against the
   fixed rubric; mark genuinely unobserved checks `null`, not `false` or `true`.

## Reconcile the billing canary before a paid screen

The canary checker reads two files. It doesn't dispatch a model, fetch charges,
or authorize an experiment. Rehearse using the synthetic examples:

```bash
python -B -m scripts.delegation_canary \
  examples/delegation-canary-capture.json \
  examples/delegation-canary-ledger.json --source synthetic
```

Expect `synthetic_only`. For an actual rehearsal, collect timestamps in one
coordinator process using a monotonic clock, from submission through delivery
and grading. Record every request, including retries, with its provider-scoped
request ID and worker role. The capture must include one parent and at least
one child. Export the separate provider ledger for the same isolated window;
normalize amounts to integer millionths of a USD, with a unique charge ID and
settled amount for every request. A zero charge needs evidence too. Do not use
token estimates, list prices, plan credits, or quota snapshots as USD charges.
Keep source records outside the agent and plugin workspaces.

Use `--source observed` only with observed input files. `reconciled_input`
means that all request IDs matched uniquely, their amounts matched the ledger
total, and the timestamps fit one declared window. It doesn't authenticate
the export, detect an omitted request absent from both files, or prove that
timestamps came from one clock. Verify those with the live capture and source
ledgers before starting the paid screen. A failed check exits 2 and writes no
report.

## Rehearse a six-case pilot

The built-in pilot covers evidence review, routing decisions, and operator
handoff. It requires no Hermes installation. The cases are synthetic, and the
expected answers are in the repository. Treat this as a calibration set, not
as a held-out coding benchmark. Prepare a new output directory:

```bash
python -B -m scripts.delegation_pilot prepare PILOT_DIR
```

For an observed run, add `--execution EXECUTION_JSON` at preparation time.
Supply six nonempty text fields: `candidate` (exact starting build), `parent`
(model and effort), `environment` (tools, fixture and network access), `solo`
and `delegated` (arm rules), and `budget` (ceilings and cutoff). The protocol
includes this record. The grader requires it for the `observed` source tag,
but cannot verify that the real sessions followed it.

Run cases in `protocol.json` order, with the listed `first_arm` first. Give
each session only its corresponding `briefs/TRIAL_ID.md` and arm instructions.
Do not expose the protocol, rubric, or repository containing the answer key.
Record one object per run in a JSON array. Each object has `trial`, `arm`,
`answer`, `elapsed_ms`, and `cost_microusd`. Use the returned JSON object for
`answer`, `{}` for an observed run with no valid deliverable, or `null` if the
outcome is unknown. Wrong types, missing fields, and unrequested fields lose
credit. Keep raw replies and measurement records separate from the scorecard.

Grade the captured answers, then run the scorecard:

```bash
python -B -m scripts.delegation_pilot grade PILOT_DIR RUNS_JSON > OBSERVATIONS_JSON
python -B -m scripts.delegation_eval PILOT_DIR/plan.json OBSERVATIONS_JSON \
  --protocol PILOT_DIR/protocol.json
```

Replace `PILOT_DIR`, `EXECUTION_JSON`, `TRIAL_ID`, `RUNS_JSON`, and
`OBSERVATIONS_JSON` with your local paths or trial ID. For a rehearsal without
agent measurements, pass `--synthetic` to `grade`. It must never be omitted
for a synthetic run, even if an execution record was prepared. A successful
rehearsal reports `synthetic_only`. For a real comparison, choose a held-out
case set before making any claim about quality, latency, or cost.

## Score locally

```bash
python -B -m scripts.delegation_eval plan.json observations.json --protocol protocol.md
```

Supply SHA-256 digests of the exact on-disk bytes (for example, `sha256sum
protocol.md plan.json`). The plan's `protocol_sha256` binds the protocol; the
observations' `plan_sha256` binds the plan. A digest mismatch is exit 2 with no
report. A digest does not prove when the plan was written or who graded or
measured a run.

`plan.json` keys:

| Field | Shape |
| --- | --- |
| `schema` | `orchestra.eval-plan.v1` |
| `protocol_sha256` | Lowercase SHA-256 of the protocol file |
| `trials` | 1–128 objects with unique `id` and a `checks` array of 1–16 unique check IDs; an optional `diagnostic_checks` array may list a duplicate-free subset of those IDs for results that are not comparable between arms |

`observations.json` keys:

| Field | Shape |
| --- | --- |
| `schema` | `orchestra.eval-observations.v1` |
| `plan_sha256` | Lowercase SHA-256 of the plan file |
| `source` | `observed` for recorded runs, `synthetic` for fixture-only input |
| `runs` | Each object has `trial`, `arm` (`solo` or `delegated`), `checks` (the exact planned IDs mapped to booleans or `null`), `elapsed_ms`, and `cost_microusd` (nonnegative integers or `null`) |

Check and trial IDs are lowercase labels, up to 48 characters using letters,
digits, `_` and `-`, starting with a letter. Each file is at most 512 KiB;
metrics are capped at `10^12` in their stated units. Do not put prompts, secrets,
model outputs, or billing records in the observations JSON. Retain supporting
records separately. The report uses plan order and shows per-trial totals so
regressions do not disappear in the aggregate. Duplicate entries are refused.

`diagnostic_checks` must be declared in the plan before grades are collected.
Each arm still records every planned check as `true`, `false`, or `null`;
diagnostic results are listed separately under each trial's `diagnostics`
object and never count toward the comparative quality total. If no comparable
checks remain, `quality` is `null` and an observed report is `not_verified`.
A trial without `diagnostic_checks` retains the original scoring. The separate
same-arm regression reader refuses plans that contain diagnostic-only checks.

**Read the verdict literally.** `observed_win` means the supplied data had
strictly more passing checks, lower total elapsed time, and lower total cost
for the delegated arm on this plan. Each planned comparable check has equal
weight; a trial with more check results has more weight in the quality total.
`observed_no_win` includes ties. Missing pairs prevent aggregate comparison,
while unknown checks, time, or cost suppress that dimension. The observed
verdict is then `not_verified`. `synthetic_only` demonstrates the scorer, never
model quality. Even a complete observed win is descriptive of this sample, not
a general speed, quality, or cost guarantee.
