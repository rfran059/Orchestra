# How the control plane fits together

| Source | Receiver | Boundary |
|---|---|---|
| Desktop settings form | Scoped `/api/plugins/orchestra/policy` | Hermes-authenticated caller; full policy validation and revision compare-and-set |
| Hermes `delegate_task` | Orchestra delegation provider | Stable schema; SQLite transaction chooses and records one eligible role-chain entry |
| Native attachments | Pre-tool compatibility hook | Adds a per-task vision flag only in an in-process session pinned to Orchestra where Hermes passes tool arguments but not attachments to providers; under hosted plugin isolation the caller sets `vision_required: true` explicitly instead of guessing the active backend. Not an enforcement claim outside interception |
| Host runtime | Provider/model resolved by Hermes | Explicit route, no inherited model fallback; Orchestra does not own requests, child cancellation, provider usage or tool permissions |
| Agent workflow tool | Workflow store | Plans and workflow progress for its session only; no policy changes, proof attestation, or human approval |
| Local operator | Workflow store | Checks and specific release-readiness approval; no remote side effect |
| Workflow store and routing audit | Desktop overview | Bounded recent metadata; no brief, command output, transcript, or chain of thought |

## Counters and failures

The route counter measures **admissions**, not provider requests or active children. It is keyed by effective provider identifier and model name, not alias spelling. A reservation remains counted if Hermes later refuses or never starts a child. Rolling duration changes use retained history up to 31 days. The batch setting caps eligible indices per `delegate_task` invocation. Changing policy affects future admissions; it does not stop running children or revoke a route already returned to Hermes. Set `delegation.max_concurrent_children`, `delegation.max_iterations` and `delegation.max_summary_chars` in Hermes for its actual execution and output limits.

An eligible configured fallback is selected if an earlier entry is disabled, operator-held, missing declared vision/context, or out of admissions. A pinned alias must be in the named role's chain and does not fall back. A provider authentication, availability, or inference failure happens after admission and never causes Orchestra to request an unlisted model. No network health probes run inside policy evaluation.

## Code reloads

The dashboard API resolves its engine modules from a SHA-256 digest of `engine/*.py` on every request. Editing engine code without touching a dashboard file is picked up on the next request, and the superseded engine modules are evicted. Engine modules are named with the `hermes_dashboard_plugin_orchestra_` prefix as well, though they live outside the dashboard directory and are retired by this loader rather than Hermes's own remount eviction.

## What is not a security boundary

An agent or another program with the same unrestricted OS account can write the files, call the CLI, or bypass a plugin. Use host approval/sandbox settings and protected Git refs/CI to secure side effects. The dashboard guard delegates authentication to Hermes; use the native owner session or an appropriately gated Hermes deployment, not a generic publicly mounted router. A documented capability or check is only as strong as its provenance.
