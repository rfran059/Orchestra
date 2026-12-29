# Checkout acceptance and final native walkthrough

Use checkout acceptance to test an Orchestra working tree against a disposable,
fully patched Hermes fixture. Use the separate native walkthrough only when an
operator approves a final trial of a reviewed commit. Checkout acceptance is
not package attestation, installation approval, or evidence of native behavior.

## Run checkout acceptance

From the Orchestra checkout root, use a Python environment with the portable
[test requirements](../tests/requirements-ci.txt). Put the Node runtime that
can run the locked React fixture on `PATH`. Supply an existing scratch directory
outside both checkouts, a trusted local Hermes Git repository containing the
pinned objects, and the reviewed consolidated admission patch described in
[the pinned host instructions](harness.md#run-the-pinned-host-lane-by-itself).
The command exports a disposable copy of the pinned host and applies the
reviewed overlays. Do not patch the input checkout yourself. This lane does
not install dependencies or pause for operator input. To test an unmodified
host build separately, use the [ordinary host checks](operator.md#verify-the-host-contract).

Run the following command:

```sh
python -B -E -s -m scripts.verify_acceptance \
  --hermes-repo "$HERMES_REPO" --admission-overlay "$HOST_OVERLAY" \
  --react-root "$REACT_NODE_MODULES" --scratch "$SCRATCH_DIR" \
  --host-python "$HERMES_PYTHON"
```

Set `HERMES_REPO` to the Hermes Git checkout root, `HOST_OVERLAY` to the reviewed
patch file, and `SCRATCH_DIR` to the scratch directory. Set `REACT_NODE_MODULES`
to the trusted dependency directory matching `tests/react/package-lock.json`;
you can omit `--react-root` if that directory is `tests/react/node_modules`.
Set `HERMES_PYTHON` to the pre-provisioned Hermes-compatible Python executable;
you can omit `--host-python` if the invoking interpreter can run both lanes.
Use a trusted working tree and trusted dependencies: the checks execute local
code and are not a sandbox.

The command streams the per-check output, including skips and the pinned-host
preparation receipt, then prints one JSON verdict on its last line:

| Lane | Required coverage |
| --- | --- |
| `portable_api_react` | Portable Python, Desktop syntax and tests, authenticated dashboard API, and real React rendering |
| `pinned_host` | Pinned Hermes commit and tree with seven reviewed overlays for this lane (admission, refusal, deadline, ordered steps, bound child outcomes, Basalt, and session slots); registration and classified admission, bound-start and deadline transport, synthetic loopback child execution and outcome reporting in both isolation modes, Timeline rendering, rollback rehearsal, workflow lifecycle, context budget, and ordered assignment steps. The separate candidate release receipt lists nine overlays, adding provider guard and resident identity. |

`pass` (exit `0`) means both lanes passed their required checks; read the log
for allowed skips. `fail` (exit `1`) means at least one lane failed.
`not_verified` (exit `2`) means required evidence is missing and no lane failed,
or invocation was invalid. Invalid CLI syntax prints usage instead of JSON.
Both lanes run when an individual lane fails or cannot finish. Preserve the
full output; the JSON is a local verdict, not an exact-commit receipt. For that,
use [candidate release verification](harness.md#verify-an-exact-candidate-and-keep-its-evidence-together).
The runner does not exercise the native Electron bridge or real providers.
Its [worker outcome checks](admission-outcome-linkage.md) use a synthetic
loopback endpoint, not a production provider.

## Complete the final native walkthrough (operator only)

Do this only with separate operator approval. Do not start the live gateway,
reuse live credentials, or use the active Desktop profile. Follow the
[supervised trial isolation, verification, and stop conditions](supervised-trial.md)
for the exact reviewed build. Record native evidence separately from the
checkout verdict; mark any step you cannot perform `not exercised`.

1. Verify the exact candidate bytes for the installed runtime and loaded Desktop
   bundle. Record the Orchestra commit, Hermes revision and overlays, Desktop
   build, and the disposable home, private loopback listener, and Electron
   user-data locations. Check that unauthenticated policy and overview reads
   return `401` and the live gateway identity is unchanged.
2. In **Capabilities → Plugins → Installed**, turn on the Orchestra Desktop
   contribution for this disposable instance. Open **Orchestra → Settings**
   with routing off. Compare the read-only **Max parallel** value with
   `hermes config get delegation.max_concurrent_children` in the disposable home.
   Edit a disabled alias’s **Parallel** value and verify its saved revision and
   value in the panel and `hermes orchestra status`.
   Verify the Policy event in **Timeline** and confirm the draft survives tab
   changes. Cover the native stale and ambiguous readback cases in the
   supervised trial before declaring this step passed.
   With routing still off, choose the primary and fallback aliases in
   **Workflow Judge**, save the policy, and reload Settings. Confirm both
   choices against policy readback. Turn on **Judge Only** for one alias in
   the table. Check that its autosave leaves the judge choices intact and
   that the alias disappears from the worker catalog, not the judge dropdowns.
3. With preseeded usage that fills a rolling window, open **Overview → Aliases
   and rolling admissions**. Verify **Headroom reopens** against the fixture's
   local admission window; it does not report provider readiness. Settings has
   no Batch route rehearsal panel. Test ordered projections separately through
   the [legacy batch-preview HTTP endpoint](operator.md#route-simulation), not
   as part of the native walkthrough.
4. In **Overview → Workflow queue**, search by the exact ID of a seeded run
   outside the recent sample. Open **View run** and match the artifact and
   version to the fixture. In **Timeline → Search retained route decisions**,
   filter by exact alias and outcome. Compare the downloaded page to that
   filter; unrelated seeded decisions must not appear.
5. In the in-process trial, confirm the operator commands are available. Follow
   the [workflow walkthrough](operator-walkthrough.md#workflow-evidence-in-the-desktop-panel)
   on a disposable run: open its evidence and paste the output from
   `python -B examples/local_workflow.py feature --preview-json` into **Review
   local check receipts**. Confirm that the failed/stale and passed/matches rows
   appear without changing the checklist. Record the exact artifact check.
   When configured review is separately authorized, use the [Workflow Judge
   procedure](operator.md#configure-and-run-the-orchestra-workflow-judge) to
   review the exact artifact file. Match the recorded judge source and
   verdict to the workflow event and confirm approval remains empty. On a
   host without exact judge bindings, record model execution as not exercised;
   verify manual attestation only where the saved mode allows it. Approve
   separately, then read back approval and archive. From the archive receipt,
   select **View run in Timeline** and wait for the automatic activity refresh.
   Verify that the archive event appears under the exact run filter and the JSON
   download includes no other runs. Under **Find workflow activity**, search for
   the same ID and verify the retained export includes the archive event. Neither
   an operator check nor approval deploys anything.
6. Only with separate authorization for the specific provider targets, exercise
   the text route, intentional refusal, and any approved vision route from a
   fresh session. Record admission or refusal separately from the observed
   child result. If real providers are not authorized, mark those cases
   `not exercised`; do not substitute the synthetic loopback verdict.
7. [Roll back the trial](operator.md#roll-back). Restore the previous backend,
   verify it in a fresh trial session, and confirm both trial contributions are
   disabled, the saved state is retained, and the live gateway and backend
   are unchanged. Record the result without publishing or pushing anything.