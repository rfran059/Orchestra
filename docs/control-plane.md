# How the control plane fits together

| Source | Receiver | Boundary |
|---|---|---|
| Desktop settings form | `PUT /api/plugins/orchestra/policy` | Hermes-authenticated caller; policy validation and revision compare-and-set |
| Desktop policy reconciliation | `GET /api/plugins/orchestra/policy` | Hermes-authenticated caller; policy and revision only, independent of workflow and audit data |
| Route simulation | `POST /api/plugins/orchestra/route-preview` | Hermes-authenticated read of one policy and usage snapshot; no dispatch, debit, or audit write |
| Batch route rehearsal | `POST /api/plugins/orchestra/route-batch-preview` | Hermes-authenticated ordered projection from one committed policy and usage snapshot; independent current and draft counts |
| Hermes `delegate_task` | Orchestra delegation provider | An optional exact intake pin is a precondition, not a fallback. A stale revision or mismatched binding refuses with `route_pin_stale` or `route_pin_mismatch` without an admission debit. A matching pin still has to pass eligibility checks for the actual brief. |
| Native attachments | Pre-tool compatibility hook | Adds a per-task vision flag only in an in-process session pinned to Orchestra where Hermes passes tool arguments but not attachments to providers; under hosted plugin isolation the caller sets `vision_required: true` explicitly instead of guessing the active backend. Not an enforcement claim outside interception |
| Host runtime | Provider/model resolved by Hermes | Explicit route, no inherited model fallback; Orchestra does not own requests, child cancellation, provider usage or tool permissions |
| Agent workflow tool | Workflow store | Plans and workflow progress for its session only; no policy changes, proof attestation, or human approval |
| Local operator | Workflow store | Checks and specific release-readiness approval on a trusted local terminal; no caller authentication in the store and no remote side effect |
| Workflow store and routing audit | Desktop overview | Bounded recent metadata; no brief, command output, transcript, or chain of thought |
| Desktop Timeline exact-run search | `GET /api/plugins/orchestra/activity` | Hermes-authenticated, profile-scoped read of retained workflow audit metadata; no artifacts or version history |
| Retained route history | `GET /api/plugins/orchestra/route-activity` | Hermes-authenticated pages of retained admissions and refusals; no dispatch or provider check |
| Workflow queue | `GET /api/plugins/orchestra/workflow-runs` | Hermes-authenticated, read-only pages of persisted run summaries |
| Workflow detail | `GET /api/plugins/orchestra/workflow-runs/{run_id}` | Hermes-authenticated read of one run's current artifact, evidence and operator actions |

Hermes can append `profile` to Desktop requests. Route history and the workflow
queue accept one such query field as transport metadata. Only Hermes uses it to
scope the request; Orchestra does not use it as a filter, a storage selector, or
an authorization claim. Unknown or repeated query keys still fail validation.

## Policy save and readback

Both policy routes return `Cache-Control: no-store`. On success, they return `ok: true`, `revision`, and the normalized `policy`. The panel verifies a save against policy readback, not the activity feed. If activity cannot be read, Overview reports it as unavailable while Settings can still read and save policy. If the policy itself cannot be read, `GET /policy` returns `503`; a request not admitted by Hermes returns `401`.

`PUT /policy` sends `code: "orchestra_policy_not_written"` only with a pre-write refusal (`413`, `415`, or `422`) or revision conflict (`409`). Neither an unmarked error nor a lost response proves what was stored. The panel keeps the draft locked and does not retry automatically when the outcome is uncertain.

## Route simulation

Send `{"scenario":{"brief_bytes":128,"agent_role":"scout","vision_required":false}}`
to `/api/plugins/orchestra/route-preview`. The only required scenario field is
`brief_bytes` (the combined UTF-8 byte count of the goal and context). Optional
fields are `agent_role`, `alias`, `index` (zero-based batch position),
`vision_required`, and `min_context_tokens`. Do not send any task text.

The reply includes the committed policy `revision`, observation time `as_of`
(Unix seconds), `admission_mode`, `required_context_tokens`, and `current`
selection, refusal reason, and ordered candidates. Entries after the winner
are checked for eligibility without affecting the selection; entries outside
an explicit alias pin are not requested. Whole-policy refusals leave candidates
unevaluated. A projected selection does not
reserve capacity or verify credentials or availability. It uses the current
request's provider identity authority, if present. An unreadable or missing
store returns `503` without initializing it. The response is not cached.

Add `"draft":{"revision":7,"policy":{…}}` to compare an unsaved policy
with the committed one. The draft uses the same policy field parser as Save;
both decisions use the same usage snapshot and observation time. The response
adds `proposed` beside `current`. A stale draft revision returns `409` with no
comparison. A successful comparison is not an approval or a preflight for all
save-time requirements.

### Tiered model intake

Send `revision`, `scenario`, `scope`, and `prefer_speed` to
`POST /api/plugins/orchestra/route-intake`. Use the single-preview scenario
fields except `index`. The scope sets the declared intelligence floor:
`bounded` → `basic`, `scoped` → `standard`, `cross_system` → `advanced`.
Optional `minimum_intelligence` can raise the floor; optional `exclude_alias`
skips a member of the same role for redo. An explicit alias is a pin, not a
fallback request.

The no-store response includes `revision`, `as_of`, `required_context_tokens`,
`minimum_intelligence`, and `decision` with candidate ratings and the selected
alias/provider/model/effort, if any. The server rejects a stale revision with
`409`. This read doesn't reserve capacity or dispatch work. Desktop confirmation
rechecks the recommendation and provides `route_pin` for use in a later
delegation. `route_pin` is a task parameter, not a preview scenario field.

Alongside an explicit `agent_role` and `alias`, the pin contains `revision` (a
nonnegative safe integer), the exact `provider` and `model` identifiers, and
`reasoning_effort` (the configured value or `null`). Admission checks the pin
against its policy snapshot before provider lookup or usage debit. A stale or
mismatched pin produces `route_pin_stale` or `route_pin_mismatch`, with no
fallback. Omitting the field preserves ordinary routing. This is a routing
precondition, not proof of who confirmed the route, a provider health check, or
an authorization to run. See [Let the main model choose a model alias](route-intake.md).

When bound-start mode is enabled, a policy save can also invalidate a proposal
between route selection and the final commit. The commit records
`bound_start_stale` against the observed revision without granting a start,
debiting usage, or reselection. Preview again. Readback of an already committed
receipt is not a new start and does not emit this refusal.
Active aliases on a bound-start store must use a lowercase `custom:<name>`
provider identity; saving an active built-in or mixed-case provider is refused
before provider lookup. Inactive aliases may remain stored. On schema 2 only,
a verified built-in alias may be admitted by legacy classified admission but
cannot be proposed through the bound-start protocol. The supported operator
preparation path is `storage-preflight` then `storage-cutover` on a disabled
store, with the profile's host setting documented under
[bound-start profile settings](operator.md#bound-start-profile-settings).

### Ordered batch rehearsal

Send `revision` and `scenarios` to `/api/plugins/orchestra/route-batch-preview`.
Include 1–12 scenarios, in assignment order. Use the single-preview fields
except `index`: the server assigns each position from the array. You can
include the same optional `draft` object. Both the top-level revision and any
draft revision must match the committed policy, or the server returns `409`.

The no-store reply has `simulation: "ordered_admissions"`, `revision`, `as_of`,
`admission_mode`, `runtime_availability: "not_checked"`, and `rows` in input
order. Each row includes `required_context_tokens`, `current`, and, if a draft
was supplied, `proposed`. Each policy starts from the same stored counts. A
selected route counts as one hypothetical admission against that policy's
later rows. A refusal adds nothing; its position still counts toward the
policy's batch limit. A draft cannot consume the saved policy's capacity.

The projection does not reserve capacity, write events, launch children, or
probe a provider. Concurrent calls and actual bound starts can behave
differently. Neither preview checks the host's scheduling limits or guarantees
an admission, a provider request, or a successful execution.

## Search retained route decisions

Use `kind` (`route_admitted` or `route_refused`), `role`, or `alias` to filter
the retained audit ring. An alias matches the route selected on an admission
or an alias with a recorded rejection on a refusal. An early refusal can lack
alias detail. The server applies the filters before paging and returns at most
30 events, in descending event-ID order. If `next_before` is not `null`, pass
that value as `before` with the same filters for the next page. Each request
reads the retained ring at that time; earlier events may have aged out.

The response omits raw stored details and attempt IDs. A recorded child
outcome requires a matching retained host record. It does not measure provider
requests, cost, or execution quality.

## Read rolling admission headroom

`GET /api/plugins/orchestra/overview` reports `admissions_as_of` in epoch
seconds. An exhausted alias with a finite limit and trustworthy usage data can
include `reopens_at` in its `active` row. This is the first epoch second at
which enough counted buckets expire to fit one admission, assuming no further
admissions or policy changes. Missing `reopens_at` is not a zero estimate.
The field says nothing about provider availability or other routing constraints.

When retained instrumented bound starts exist, the same snapshot includes an
`outcomes` row for each alias seen in those retained events. Each row carries
`tracked`, `pending`, `completed`, `failed`, `interrupted`, and `never_started`.
`tracked` counts the retained tracked bound admissions, not untracked or
expired admissions; `pending` means no result was recorded. The aggregate omits
attempt IDs and is not a provider success rate. An older schema without outcome
links returns no `outcomes` key.

A `policy_saved` audit event in the same snapshot may include a bounded
`changes` object: `[before, after]` pairs for `enabled`, `max_parallel`, and
`max_brief_bytes`; capped alias name lists and totals with changed field names;
bounded `alias_order` before/after name lists and total for reorder-only or
combined saves; and changed role chains. It never repeats alias descriptions or
other free text, and events saved before this addition legitimately omit
`changes`.

## Search persisted workflow runs

Use `state`, `workflow`, an exact `run_id`, or `needs` to filter summaries
before paging. `needs` accepts one of `stale_policy`, `pending_checks`,
`judge_verdict`, `approval`, or `blocked`, and filtering happens before the
30-run page limit. `judge_verdict` indicates a missing required Workflow Judge
pass for that run's playbook. An optional verdict does not count as a blocker.
Each page contains up to 30 runs in descending ID order, not order of last
activity. If `next_cursor` is not `null`, pass it as `cursor` with the same
filters to read the next page. The cursor is exclusive and can still be used
after its run is archived. The result reflects the current persisted runs at
each request, not a frozen copy of the queue.

Summaries expose run ID, version, workflow, state, bound revision, suspended
state, whether the run's policy revision is stale, and the evidence flags in
the compatibility field `needs_operator`. A flag is not a request to authorize
the work. In particular, `pending_checks` includes unverified checks. The
summaries exclude actor, artifact, check evidence, and
allowed actions. Use exact workflow detail for
evidence and permissions. Archived runs leave the queue; retained audit markers
are not workflow assets.

## Workflow detail

The detail route returns `{ "ok": true, "run": …, "history": …, "operator_writes": … }` with `Cache-Control: no-store`. The run includes its ID, version, playbook, state, artifact digest, policy revision and stale flag, and `evidence` with the required checks, an optional judge verdict, and any operator approval. It omits the owning session ID. `allowed_actions` lists the operator actions available at that snapshot (`record_check`, `record_judge_verdict`, `run_workflow_judge`, `approve`, `archive`); stale runs can only be archived. The list is not a grant. Missing or archived runs return `404`; unavailable workflow state returns `503`.

A run with `state: complete` reflects completion reported by its owning session for the recorded artifact and policy revision. The tool does not change check outcomes or write an approval. The active run can be archived by an authorized operator.

The owning session can use `orchestra_workflow` with `action: judge`, `run_id`, `version`, `artifact`, and `artifact_text`. The active Hermes session must authorize the outbound disclosure through the host; the tool does not accept a `confirm` parameter. A submitted artifact can be judged with checks still `not_verified`, but not with known failed or blocked checks. Only a hosted `pass` satisfies a required review. The returned verdict does not change checks, approve readiness, or record release authorization. The Dashboard endpoint below retains its separate operator-attested evidence rules.

`history` contains up to 20 recent events for the selected run, latest first in audit order, and a `partial` flag indicating that the beginning is outside the available window. New events record a run version and record the artifact digest only on creation or replacement. Old events can have `null` for either field; unavailable history is `null`. History is read-only and uses the existing bounded audit log. Archiving removes the version and artifact fields from the live store in the same transaction as run deletion. Basic audit metadata remains until the log rolls over. The overview and agent workflow tool do not return these extra history fields.

`POST /api/plugins/orchestra/workflow-runs/{run_id}/checks` records one operator check. It takes `version`, `artifact`, `check`, and `outcome`, in JSON. The run must still be in verification under the current policy, with exactly that version and artifact. The server fixes the actor to `operator` and returns the new version and recorded check. Desktop confirms the matching result with a detail GET and never retries a write automatically.

`POST /api/plugins/orchestra/workflow-runs/{run_id}/judge-verdict` accepts `version`, `artifact`, `decision`, and `report_digest` (lowercase SHA-256). It records an operator's attestation for a run in review under the current policy and advances the run version. `pass` leaves the run in review; `rework` requires a replacement artifact and fresh checks; `stop` allows archive only. The receipt returns the stored `judge_verdict`, including the reviewed version. The server doesn't run the judge, authenticate the report, or approve the run.

`POST /api/plugins/orchestra/workflow-runs/{run_id}/workflow-judge` accepts only `version`, `artifact`, `artifact_text`, and `confirm: true`. The run must be in review with all checks passed at that exact version and policy revision. `artifact_text` must be nonempty, valid UTF-8 of at most 24,000 bytes, and hash to `artifact`. The server sends the review rubric, artifact, and check outcomes to the first available configured judge, fallback judge, or Hermes main-model binding. A valid verdict ends routing, including `rework` and `stop`. Invalid output is unverified, not a pass. The server rechecks the version and policy before storing the verdict, report digest, and selected provider/model provenance. It stores neither the raw artifact nor the model response.

The policy's optional `review` sets `mode` (`off`, `on_demand`, or `required`), distinct `primary_alias` and `fallback_alias` values (or `null`), and `required_workflows`. Older policies default to `off`. For `required`, select at least one workflow; others use on-demand review. Either alias may be reserved with the optional alias field `judge_only: true`, which removes that alias from the worker catalog and worker admission, not judge selection. The last model comes from the profile's main model configuration; there is no third setting. Hermes `/goal` judging is independent. The fixed transport and supported-host requirements are listed in [Configure and run the Orchestra Workflow Judge](operator.md#configure-and-run-the-orchestra-workflow-judge).

`POST /api/plugins/orchestra/workflow-runs/{run_id}/approval` accepts only `version` and `artifact`. The run must be in review under the current policy with all checks passed. Workflows selected in `review.required_workflows` under `review.mode: required` also require a passing stored Orchestra Workflow Judge verdict; a manual attestation cannot replace it. The response includes the run ID, its new version, artifact, policy revision, and stored `approval`. Desktop asks for confirmation before sending the write and verifies the stored approval through the detail route. This transition does not publish or deploy anything.

`POST /api/plugins/orchestra/workflow-runs/{run_id}/archive` accepts only `version` and `artifact`. It removes an exact run that is complete, ready, blocked, or under a stale policy and returns a receipt with its ID, version, artifact, prior state, revision, and stale-policy flag at removal. It does not retain the receipt. `GET` on the same path confirms that the run is absent and a matching archive event remains in the bounded audit log. A `404` there means no archive can be confirmed, not that the run never existed.

All workflow writes require Hermes's verified native HTTP owner grant in-process. A dashboard session, bearer admission, or hosted boolean admission alone is not enough. The detail response advertises this separately through `operator_writes`; the write still checks the current request. The actor label identifies the privileged route, not proof of a particular human identity or proof that a test ran.

## Retained workflow activity

Send `run_id` as the full lowercase, 32-character hexadecimal run ID.
The response contains `ok`, `run_id`, `events`, and `next_before`. Each event
has `id`, `at` (Unix seconds), `kind` (`workflow`), and `detail` with the run
ID, workflow name, state, and action. The route reads at most 30 matching
events per page in descending event-ID order. If `next_before` is not `null`,
send it as `before` to read the next page, excluding that event ID.

An empty page means no matching events remain in this part of the retained
log; it does not prove that the run never existed. The route does not write to
the store. All responses use `Cache-Control: no-store`. Hermes admission is
required (`401`); invalid input returns `422`, and unavailable state returns `503`.

## Counters and failures

The route counter measures **admissions**, not provider requests or active children. It is keyed by the provider accounting group and the exact model ID, not by the Orchestra alias label. Known built-in Hermes synonyms, such as `z-ai` and `zai`, share one budget, including usage already recorded under either spelling. A stored policy that assigns the same group and model to two aliases still opens in Settings, but cannot admit work until you remove the duplicate. Saving an ambiguous policy is refused without changing its revision. Orchestra does not change the provider ID it sends to Hermes. Named custom providers, generic local selectors, and dynamically registered synonyms are not collapsed by endpoint; use one configured ID per route for those providers.

A reservation remains counted if Hermes later refuses or never starts a child. Rolling duration changes use retained history up to 31 days. The batch setting caps eligible indices per `delegate_task` invocation. Changing policy affects future admissions; it does not stop running children or revoke a route already returned to Hermes. Set `delegation.max_concurrent_children`, `delegation.max_iterations` and `delegation.max_summary_chars` in Hermes for its actual execution and output limits.

An eligible configured fallback is selected if an earlier entry is disabled, operator-held, missing declared vision/context, or out of admissions. A pinned alias must be in the named role's chain and does not fall back. A provider authentication, availability, or inference failure happens after admission and never causes Orchestra to request an unlisted model. No network health probes run inside policy evaluation.

These admission rules describe fresh spawns. With `bound-start-v1`, a bound child is fresh-only: spawn a new task to obtain a new admission. The loopback check proves that the pinned host refuses `continue` against either the retained or the durable record in both isolation modes. The check removes the retained record to exercise durable lookup; it does not restart the gateway. Legacy routing without bound start does not carry this guarantee.

If concurrent bound starts propose the same route and one uses its last slot, the other is refused at commit. Timeline records `admission_limit` at the checked revision. The refused attempt gets no debit, start receipt, or alternate route; the row contains the role and alias, not the task brief. This records the admission decision, not a provider request.

## Code reloads

The dashboard API resolves its engine modules from a SHA-256 digest of `engine/*.py` on every request, keyed together with the normalized resolved engine directory. Editing engine code without touching a dashboard file is picked up on the next request, and superseded modules in that directory are evicted; identical copies in different directories keep independent module identities. Engine modules are named with the `hermes_dashboard_plugin_orchestra_` prefix as well, though they live outside the dashboard directory and are retired by this loader rather than Hermes's own remount eviction.

## What is not a security boundary

An agent or another program with the same unrestricted OS account can write the files, call the operator CLI, or bypass a plugin. The workflow store deliberately has no operator authentication beyond that OS boundary. Use host approval/sandbox settings and protected Git refs/CI to secure side effects. The dashboard guard delegates authentication to Hermes; use the native owner session or an appropriately gated Hermes deployment, not a generic publicly mounted router. A documented capability or check is only as strong as its provenance. `profile_state()` rejects links, junctions, and reparse points on the data directory, database, and SQLite sidecars before opening state, but a same-account process can still race the check or replace files after open; that remains inside the trusted-OS-account boundary. Archiving removes the run body and leaves only bounded event metadata in the ring; the caller receives the printed record.
