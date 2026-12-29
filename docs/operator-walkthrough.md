# Operator walkthrough

Every feature below names the screen, command, or route that provides it. Open
**Orchestra** in the Desktop sidebar for the Overview, Timeline, and Settings
tabs. Installation and activation stay separate: verify the candidate first,
then follow [the supervised trial](supervised-trial.md). None of these actions
publishes or deploys anything.

For the rules on project instructions, persistent goals, and the session task
list, see [choose the controls for a piece of work](work-setup.md).

## Workflow evidence in the Desktop panel

Keep routine work in the active Hermes chat. If no hosted judge review is
required, the session can record `complete` without any dashboard action.
In **View run**, confirm the artifact, policy revision, and session completion.
The check list shows what was actually verified. Session completion does not
record operator approval. Answer any decision the model asks in chat.

Desktop can read evidence with a dashboard session. The separate operator
actions in this table require a Hermes native HTTP owner grant in in-process
mode. An approval marks readiness only: it doesn't merge, deploy, or prove
a check ran. See the [Desktop API reference](control-plane.md).

| Step | What you see | Where it lives |
|---|---|---|
| Create and progress a run | Catalog, created state, required checks and next tool action | `orchestra_workflow` tool: `catalog`, `create`, `start`, `submit` |
| Inspect runs | State, artifact digest, version, passed checks and stale-policy marker | **Overview → Workflow runs → View run**; `GET /api/plugins/orchestra/workflow-runs/{run_id}`; `hermes orchestra run RUN_ID` |
| Read the checklist | Each required check and whether it is verified, failed, or blocked | **View run → evidence and allowed next actions** |
| Preview local check receipts | Reported results and checkout comparisons beside a verifying artifact; no checks recorded | **View run → Review local check receipts** |
| Record an operator check | Prefixed check result against the exact run version and artifact | **View run → Record check**; `POST …/workflow-runs/{run_id}/checks`; `hermes orchestra attest` |
| Record separate readiness (not routine completion) | Explicit confirmation of the exact artifact, followed by a detail readback | **View run → Approve**; `POST …/workflow-runs/{run_id}/approval`; `hermes orchestra approve` |
| Archive a run | Receipt after deletion plus an audit marker readback | **View run → Archive**; `POST …/workflow-runs/{run_id}/archive`; `hermes orchestra archive` |
| Review history and revisions | Up to 20 ordered run events, artifact replacements and a partial-history flag | **View run → History** |
| Trace a run in the audit log | Opens Timeline filtered to that exact run, clearing prior filters without changing the Settings draft | **View run → View run in Timeline** (also available from an archive receipt) |
| Compare after reload | Which evidence reset when the artifact revision changed | **View run → Reload run** |
| Export a handoff | Compact JSON for the loaded, confirmed snapshot and its next action | **View run → Download handoff** |

To preview a receipt, run `evidence-preview` from the table below with `--json`.
Paste its output, not the raw receipt, into **Evidence preview JSON** and select
**Preview receipts**. The preview stays in the panel and clears when you reload
or change the run. **Matches** describes what the local report observed; it does
not establish that the checkout matches this run's artifact. Assess the evidence
before you use **Record check**.

## Local project workflow (no plugin installation)

| Task | Command or file |
|---|---|
| Choose a playbook | `python -B -m scripts.project_workflow choose --task bugfix` |
| Inventory uncommitted changes | `python -B -m scripts.project_workflow scope --repo . --json` |
| Run and classify one check | `python -B -m scripts.project_workflow evidence --repo . --kind test -- python -B scripts/verify.py` |
| Check whether a receipt still matches Git-visible source | `python -B -m scripts.project_workflow evidence-status --repo . --record RECEIPT.json` |
| Preview one or more reported receipts | `python -B -m scripts.project_workflow evidence-preview --repo . --record RECEIPT.json` |
| Rehearse a real red/green feature or bugfix flow | `python -B examples/local_workflow.py feature` (or `bugfix`) |
| Assemble changes, checks and open decisions | `python -B -m scripts.project_workflow review --repo . --decision "Review this"` |

The report keeps **reported verdict** separate from **checkout comparison**.
Matching endpoints does not prove an immutable or atomic execution. No command
in this table records a workflow check, approves, commits or pushes. Exact
forms and exit codes are in [the local harness](harness.md).

## Routing and policy (Desktop Settings)

| Task | What it does | Where it lives |
|---|---|---|
| Read live policy and counters | Revision, enabled aliases, admitted count and limits | **Overview** |
| Read per-alias allowance | Admitted count, remaining allowance and rolling window, or an unavailable label | **Overview → Aliases and rolling admissions** |
| Read the session total and edit ordinary controls | Read the Hermes **Max parallel** value; edit the routing switch and max brief bytes | **Settings → Everyday controls** |
| Edit model aliases | Add, rename, reorder, rate (IQ/Speed), describe, toggle green/grey Status, clear legacy held state, or remove an alias; each committed edit auto-saves and verifies readback | **Settings → Model aliases** and **Alias descriptions** |
| Edit legacy role chains | Retain compatibility for callers that name roles; no role assignment is needed for main-model alias choice | **Settings → Review and save → Full policy JSON** |
| Review changes before saving | Changed controls, alias fields and role ordering | **Settings → Unsaved policy changes** |
| Save and verify other Settings drafts | Compare-and-set by revision, read back the exact stored policy; alias-table edits already auto-save without this button | **Settings → Save policy** |
| Preview route facts (compatibility API only) | Bounded scenario only; no task text, dispatch, debit or audit event | `POST /api/plugins/orchestra/route-preview` |
| Recover an unreadable legacy policy | Read-only preflight, then explicitly approved reset with backup | `hermes orchestra policy-preflight`, `hermes orchestra policy-reset` |
| Upgrade storage schema | Read current/target/revision, disable routing, publish a new backup, cut over, and verify | `hermes orchestra storage-preflight`, `hermes orchestra storage-cutover` |

The compatibility API reports policy eligibility, not provider health or
credentials. It never admits work. The Desktop Settings page does not mount a
route simulator; see [route preview inputs](control-plane.md#route-simulation).

## Legacy migration and Timeline

Preview a sanitized legacy Orchestrate configuration without touching the
live profile:

```sh
python3 scripts/migrate_orchestrate.py --stdin yaml < path/to/legacy.yaml
```

Review the converter's stderr warnings. Paste only stdout into **Settings →
Review a legacy migration → Open migration review**. Choose **Review
migration** to compare aliases and ordered role chains against the saved
revision. **Use as draft** (or **Replace unsaved draft**) updates only the
local editor. **Save policy** is a separate action. The converter refuses
other backends, unsupported YAML constructs and oversized streams; it does
not carry endpoints, credentials or runtime state into the policy.
Details and compatibility warnings are in the [operator guide](operator.md#inspect-migrate-and-archive).

**Timeline** combines category, event-kind, exact workflow run and recorded
policy revision filters over the loaded snapshot. Open **Event details** to
see recorded identifiers. **Download activity JSON** exports only the visible
rows and applied filters, not the full audit history. Export is unavailable
while refreshing or when activity cannot be read. A confirmed archive reloads
activity automatically. Workflow run ID is an exact link within workflow events.
Use **Refresh** to retry a failed read. A routing admission is not proof that a
child finished. Only instrumented admissions can show an attributed child
outcome; older rows cannot be joined by time, alias, or policy revision. See
[admission and outcome linkage](admission-outcome-linkage.md).

To find an event outside the recent snapshot, enter the full run ID under
**Find workflow activity** and select **Find run by ID**. **View run in
Timeline** fills in the ID without sending a search. Select **Older page** to
read the next page of retained events for that run. **Download loaded run
activity JSON** exports only the page on screen. The same retained history is
available in an in-process terminal as `hermes orchestra history RUN_ID`: pass
the returned `next_before` value as `--before` for the next page, and combine
it with `hermes orchestra archive RUN_ID --version VERSION` to keep a record and
its history under one run ID. The retained search does not restore deleted
workflow evidence or events that have expired from the audit log.

## Verify before activation

| Evidence | Command |
|---|---|
| Portable Python, Desktop, real-React and dashboard checks | `python -B scripts/verify.py --require-react --require-api` in a fresh checkout as described in [the harness](harness.md#start-from-a-fresh-checkout) |
| Exact candidate release summary and receipt | `python -B -m scripts.verify_candidate_release …`, see [candidate evidence](harness.md#verify-an-exact-candidate-and-keep-its-evidence-together) |
| Pinned Hermes host contract and lifecycle | `python -B -m scripts.verify_pinned_host …`, see [pinned host lane](harness.md#run-the-pinned-host-lane-by-itself) |
| Disposable supervised trial | [Supervised trial](supervised-trial.md) |

The pinned-host lifecycle rehearsal exercises authenticated workflow approval
and policy preview, save, and activity readback. It feeds the host's observed
responses through the Desktop readers and React views; it does not exercise
the native Electron bridge. Routing stays off during the policy rehearsal.

The release summary explains the successful local lanes, unverified native
Electron/provider behavior, and operator actions. It grants no approval.
