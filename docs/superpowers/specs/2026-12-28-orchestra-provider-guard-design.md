# Configurable Orchestra provider guard

**Status:** Proposed. This document does not describe shipped behavior.

## Operator behavior

Settings adds a **Provider guard** section. Enter the Hermes provider name and choose **Check availability**, **Limit distinct models**, or both. The numeric field starts at `1` and accepts only positive integers. With the limit unchecked there is no provider cap. Across aliases and sessions in one Hermes runtime, all workers on the same exact model use one model slot. The cap does not count independent applications or separate Hermes runtimes. It is independent of the alias worker limit, Hermes session concurrency, and rolling admission quotas.

The cap follows the selected canonical Hermes provider identity. Two distinct provider configurations at one URL do not share the optional cap just because they share a URL; different spellings that resolve to the same provider identity do. The single-resident guard separately uses engine identity because any request to that engine may switch the resident model.

A checked provider that is confirmed offline shows **Offline** in gray on its alias rows. This status cannot be toggled. It does not write to policy and does not replace a missing observation, bad credentials, an unsupported probe, model contention, or an exhausted cap. Recovery restores each alias's underlying status without a save or restart. Alias autosave neither saves unrelated provider edits nor clears them when health refreshes. Old policies lacking these settings load without a revision bump or alias rewrite.

An inconclusive prelaunch check refuses that launch with a retryable status, not an Offline label. A recent successful display check is not permission to bypass a failed prelaunch check. With **Check availability** off, generic reachability does not gate a launch; a configured cap and the single-resident safeguard still apply.

## Approach

- **Selected: one Hermes launch guard and one read-only health feed.** Settings choose a canonical configured provider. Hermes, not the browser or the plugin's admission ledger, resolves the endpoint and owns worker leases. Health stays separate from policy and is bound to the checked provider and committed settings revision.
- **Not selected: a UI-only gate.** It would miss native, nested, and simultaneous launches and could allow workers through while the table says otherwise.
- **Not selected: reuse the alias quota or session cap.** Neither records when a provider worker actually exits, and neither shares capacity at the required scope.

## Routing and health

- Validate the provider against the host's named provider configuration. Do not accept a URL, API key, headers, or probe path from Desktop. Where applicable, use the host's OpenAI-compatible model-listing adapter; report unsupported semantics explicitly rather than treating them as online. Keep probes read-only, bounded in time and size, with no redirects and no secrets in responses.
- Keep provider readiness and single-resident safety distinct. Determine single-resident behavior from a trusted host capability tied to the bound endpoint, never from the selector string. Use the same endpoint identity for parent, sibling, and nested-child checks. A renamed single-resident provider still needs protection; an unrelated service with the old name does not inherit it. Preserve the resident adapter's exact model, paused/swap, and external activity checks even if optional availability monitoring is off. The upgrade must establish the existing provider's resident capability before switching the retained profile; do not rewrite its alias roster or sign-in state to do that.
- At Hermes bound start, before admission commit, check readiness when enabled and atomically lease the exact model. Keep a worker reference per lease. Track these references even while the cap is unchecked, so enabling or lowering the cap starts from actual occupancy without interrupting current work. Release the worker reference on failed launch or when the child actually exits; the model occupies a slot until its last reference is released. A timeout of the caller alone does not release it. Refusals do not debit admission or issue a completion request, and an explicitly selected alias does not reroute. If the host cannot enforce a configured guard, refuse rather than silently admitting via an unbound route.

## Acceptance evidence

- Policy and real React tests cover all checkbox combinations, the default and validation for the cap, saved-state recovery at the same revision, and alias autosave during an unrelated Settings edit.
- A synchronized loopback fixture proves that cap `1` admits workers on one exact model up to the separate worker limits, rejects a different model before request or debit, and releases the model slot only after the last same-model worker exits. With cap `2`, a generic provider admits two exact models but not a third. Basalt's separate residency guard can still reject a second model. Repeat with both plugin isolation modes and keep the alias and session cap tests.
- Verify confirmed offline and recovery, no debit or generation when refused, and protected exact-model routing through a renamed resident provider. Compare the retained alias roster before and after an isolated upgrade; then verify native Settings save/readback, Offline/recovery, and a child launch for the exact candidate.
