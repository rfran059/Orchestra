# Operate Orchestra

## Before activation

Use a Hermes build with native delegation providers and the unified Desktop plugin SDK. This project targets the host interfaces present in Hermes Agent `0d1146454c1f`. Keep the first activation supervised. Leave the previous backend available for rollback. A policy save does not change the active backend or the model for an existing child.

## Verify the host contract

From a checkout outside the active plugin directory, validate the checkout with the Hermes CLI without activating it:

```sh
hermes plugins validate . --json
```

With the interpreter used by Hermes and the matching host checkout on `PYTHONPATH` where needed, run `python -B scripts/host_registration_smoke.py`. It copies the runtime files to a temporary home, runs Hermes's package validator, checks the actual registries, and exercises the host route adapter. On that isolated runtime copy the validator reports one informational warning: `dashboard/plugin_api.py` calls Hermes's route-auth helper `hermes_cli.plugin_host_http_auth.admitted_for_sensitive_route` for route-local authentication; no documented public replacement exists for that seam, so the plugin keeps the guard and accepts the warning. Running the validator on the full developer checkout also reports private-import warnings for the test harness `scripts/host_registration_smoke.py` itself (its host callbacks and registry probes), which is not part of the installed runtime. For the authenticated API and workflow-tool smoke, point `HERMES_HOME` at a separate temporary directory, set `ORCHESTRA_HOST_SMOKE=1`, and run `python -B -m unittest discover -s tests -p test_host_smoke.py -v`. Neither smoke contacts a provider or changes the active Hermes profile.

## Activate only after the operator approves

1. Record the current `delegation.backend` and take a profile configuration backup.
2. Install the reviewed commit through the supported Hermes plugin flow for your build; activate the native plugin and its Desktop contribution under **Capabilities → Plugins**. Do not select Orchestra as a backend yet.
3. Open **Orchestra → Settings**. Add only already authorized Hermes provider/model IDs. Save and read back the new revision. Keep routing off while comparing the saved configuration with the intended policy.
4. Switch the Hermes delegation backend to `orchestra`, then open a new session if the current one has pinned delegation schemas. Turn on routing in the panel after the table is correct.
5. Run a short one-child text delegation and confirm the actual model result in the session and its alias/admission in the panel. Then test an intentional ineligible route and confirm refusal. Run an image task only for a route whose vision capability you verified. The panel reports permitted admissions, not provider-side completion or token usage.

To roll back, turn off Orchestra policy, restore the previous backend, and start a new session or use Hermes's supported in-session backend switch. Disable the plugin when you no longer want the panel or workflow tool. Restore nothing from the state database to `config.yaml`.

## Policy

| Field | Meaning |
|---|---|
| `enabled` | Whether the Orchestra backend may admit new tasks. |
| `max_parallel` | Eligibility cap per invocation, 1–12 tasks; not the profile's active-worker limit. |
| `max_brief_bytes` | Combined UTF-8 bytes of task goal and context, 1,024–64,000. |
| `aliases` | Up to 48 named routes. Each pins a Hermes `provider` and `model`. Their identifiers aren't endpoints or credentials. |
| `roles` | Ordered lists of one to four distinct aliases for `scout`, `coder`, `thinker`, `specialist`, or `reviewer`. A missing role has no route. |
| `vision`, `context_tokens` | Operator-declared capabilities; Orchestra doesn't probe or verify what an endpoint serves. `context_tokens` accepts 1,024–10,000,000; admission requires the larger of the caller's `min_context_tokens` and a conservative estimate of UTF-8 brief bytes plus 512 prompt tokens. |
| `enabled`, `availability` (per alias) | A route must be `enabled: true` and `availability: configured`. `manual` holds the route until the operator confirms it. |
| `reasoning_effort` | Optional Hermes effort (`none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, or `ultra`); `null` delegates effort to Hermes's inheritance rules. |
| `request_limit`, `window_seconds` | Rolling admission counter, not provider calls. `0` means no ceiling; a window is 60–2,678,400 seconds. |

Policy lives under `plugin-data/orchestra/state.sqlite3` in the profile that owns the route. It uses compare-and-set revision updates. Back it up through SQLite's backup facility or with Hermes and its dashboard stopped. Do not hand-edit a busy database or share it across hosts.

## Image delegation and plugin isolation

Orchestra's pre-tool compatibility hook automatically adds `vision_required: true` only when it runs **in-process** and can read the active session's pinned backend. Under `plugins.isolation: host`, the hook executes in a child process that has neither the active parent binding nor the pinned backend, so Orchestra does not guess from saved `config.yaml`. In hosted isolation, callers must set `vision_required: true` explicitly on any image task; the delegation schema documents that requirement. The same rule applies whenever no active parent binding exists.

## Workflow proof

The `orchestra_workflow` tool exposes catalog, creation, progression, and lookup. The ordinary path is `create` → `start` → `submit` → operator attests checks → `request_review` → operator approves. Use `block`, `resume`, or `revise` when work changes. `hermes orchestra archive RUN_ID --version VERSION` removes a `ready` or `blocked` run, or any run created under a stale policy revision, and prints its record; a blocked run remains resumable until archived. Use `hermes orchestra run RUN_ID` to see the 64-character lowercase artifact digest, version, and recorded evidence. The `catalog` action lists required checks. Valid check outcomes are `pass`, `fail`, `not_verified`, and `blocked`.

Attest only a check you observed against the stated artifact. Use the operator CLI on a trusted local terminal:

```text
hermes orchestra attest RUN_ID --version VERSION --artifact DIGEST --check CHECK_ID --outcome pass
hermes orchestra approve RUN_ID --version VERSION --artifact DIGEST
```

Replace `RUN_ID`, `VERSION`, `DIGEST`, and `CHECK_ID` with the exact values from that run. The command prints the resulting record. Read the new version before another transition; once the policy or artifact changes, old evidence does not authorize progress. Approval does not deploy or merge. Avoid running an agent with OS privileges that let it impersonate an operator if that distinction matters to your threat model.
