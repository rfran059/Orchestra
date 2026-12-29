# O27B: Link bound admissions to observed child outcomes

**Decision:** Link only future, instrumented `bound-start-v1` admissions. Use the exact Hermes-issued `attempt_id` to join Orchestra's committed admission to evidence from the host that ran (or definitively did not run) the child. This is an audit design for Hermes and Orchestra maintainers, not a change to admission policy, execution, or activation.

**Implementation boundary:** The optional [worker observation overlay](patches/bound-child-outcomes.patch) instruments the pinned Hermes fixture. It requires `delegation.backends.orchestra.observe_bound_child_outcomes: true`, `bound-start-v1`, and explicit Orchestra storage cutover from version 3 to version 4. The fixture does the cutover on a disposable store; operators use `hermes orchestra storage-preflight` and `hermes orchestra storage-cutover` with explicit approval. Older hosts, opt-out configurations, and stores not cut over keep ordinary unlinked admissions. No production activation is included.

## Why generic lifecycle hooks cannot supply evidence

- `_bound_task_route` mints the attempt ID and verifies the matching fresh receipt before granting a start. `TaskRoute.report()` exposes neither the ID nor credentials.
- `State.commit_bound_start()` writes the receipt, usage debit, and admission event in one transaction. The public audit detail has no attempt ID or receipt reference. Identical details or timestamps do not prove a join.
- In `spawn.py`, `subagent_start` fires at construction, before the worker's gate. In `results.py`, `subagent_stop` uses finalized result entries. `_ChildRun.await_child()` can return a timeout before its conversation future settles, so neither hook proves execution or terminality.

## Alternatives

- **Reuse the host's `attempt_id`.** It is minted before the admission debit and already supports read-only receipt lookup. Preserve it in the exact child lifecycle; scope it to the same backend registration and profile store.
- **Use a new ID after launch.** It cannot identify a committed admission whose grant was lost or whose child never entered. Adding a second pre-launch ID would duplicate the existing key without improving the evidence.
- **Join hook or log records by session, alias, or time.** This cannot distinguish identical siblings, stale generations, or parent timeout versus child settlement. Do not use it for historical records either.

## Ownership and compatibility

Hermes must carry the opaque attempt ID in host-private per-child state, bound before commit to one concrete child, the originating profile, and the backend registration. Record entry at the worker's `child.run_conversation` boundary and capture the actual return or unwind there, including late settlement independent of the parent join. The first return is not terminal if the output-schema retry can still run (`spawn.py:508–513`, `child_run.py:639–670`). Emit one terminal disposition only when all started work settles and the host closes further execution under that attempt. Capture confirmed no-entry on branches that irrevocably close that launch. Keep linkage out of task parameters, `TaskRoute.report()`, model-visible results, and generic lifecycle hooks. Send only the ID and a versioned, allowlisted disposition/reason; do not send prompts, summaries, traces, endpoints, or credentials.

Orchestra owns durable linkage. Atomically tag the **new** instrumented `route_admitted` event alongside its receipt and debit. Accept outcome evidence only from the originating host context for an exact committed, instrumented receipt in the same profile/backend store. Confirm the exact terminal value inside the write transaction before reporting that delivery succeeded. Identical retries are no-ops; conflicting or mismatched evidence cannot overwrite a recorded fact or create an admission. Never backfill historical events or receipts, including old bound admissions. Do not infer links from sessions, aliases, indexes, timestamps, or logs.

The host selects the observation extension from the registered provider's methods, without a readiness call on the admission path. A single commit transaction decides whether to link the event based on its schema version, preserving the v1 receipt and fresh-grant rule. It does not retry or fall back after dispatch. In hosted mode, the extension pins the process generation, object, and plugin load; the receiver checks the load before dispatch. In-process calls check the originating profile and registered provider object before invocation and before accepting the reply. In either mode, an instrumented commit can settle on its original attempt after reload, but its stale reply cannot grant launch. Separate bounded evidence capacity protects healthy admission channels from a blocked evidence writer. A broken channel itself is still unavailable. Delivery sends only the attempt ID and disposition and can leave a retained admission unknown. No outcome operation can authorize launch or refund capacity.

## Evidence and retention

| Disposition | Required evidence |
| --- | --- |
| Observed terminal | The host entered this exact child, observed actual settlement, and closed further work under the attempt. Record coarse completion, failure, or interruption. A veto or iteration-budget fallback is not normal completion. A parent timeout or first return before a retry is not terminal. |
| Never started | The host can prove this launch was irrevocably closed before conversation entry **and** Orchestra has the matching committed receipt. For a lost or late grant, use bounded read-only recovery while retaining the no-entry observation; do not resubmit admission. No receipt means no admitted outcome. |
| Unknown | An instrumented admission has no conclusive evidence: for example, crash, unsettled worker, or lost delivery. Absence of a hook or API calls proves nothing. Later conclusive evidence can resolve unknown while retained; historical/uninstrumented admissions remain unlinked, not classified. |

Keep outcome evidence only as long as the admission event it annotates. Preserve `State._event`'s `MAX_EVENTS = 1_000` audit cap; prune the linkage with the event and reject late writes to expired links. Do not prune or change `bound_start_receipts` for this feature: audit expiry must not defeat replay protection or read-only recovery. A retained receipt alone must not resurrect an expired link.

## Offline acceptance tests

Prepare the fixture with `scripts/prepare_host_fixture.py --bound-outcomes` in addition to the usual pinned-source inputs. Run `scripts/verify.py --host-source CHECKOUT --bound-outcomes`, replacing `CHECKOUT` with the prepared source path. The gate checks:

- Worker settlement after coordinator closure, retry unwind, late commit prevention, a pre-LLM veto, and an iteration-budget fallback.
- Same-process reload through Hermes PluginManager. A request still decoding when its load is retired cannot dispatch. A callback that crossed the dispatch boundary before retirement may settle on its original attempt; reload does not wait for it, its stale reply is rejected, and no new work can start through the old registration. A blocked evidence pipe does not starve admission on a healthy channel.
- In-process replacement during an observed commit: a matching fresh receipt from the retired provider is rejected without retry or fallback.
- Exact tracked versus legacy linkage, replay, conflict rejection, and eviction without removal of the original receipt.
- Both plugin isolation modes, using the real worker against a synthetic HTTP endpoint. The authenticated audit feed distinguishes a completed child from a committed admission closed before entry. One provider request and two admission debits are expected; outcome delivery does not dispatch or debit.

Real-provider execution, native Desktop interaction, and production migration are outside this verification lane. An observer's `completed` disposition means the last conversation settled normally; it does not certify the answer or its schema.
