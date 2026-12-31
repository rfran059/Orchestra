# Operate Orchestra

## Before activation

Use a Hermes build with native delegation providers and the unified Desktop plugin SDK. Run the host checks against the exact build you intend to use. **Stock Hermes at `a6a705983d77` can register Orchestra but cannot admit its per-chat routes.** For that feature use a build with the [session-routing host bridge](harness.md#run-the-pinned-host-lane-by-itself), or a build that exposes the same capability. Keep the first activation supervised and leave the previous backend available. Saving a policy does not change the active backend or an existing child's model.

Use in-process isolation if the trial includes workflow approval, archiving, or policy recovery. The pinned Hermes plugin host does not register `hermes orchestra` operator subcommands in hosted isolation. Do not rely on the hosted panel to recover unreadable policy or use the model tool as a substitute for operator commands.

## Verify the host contract

From a checkout outside the active plugin directory, validate the checkout with the Hermes CLI without activating it:

```sh
hermes plugins validate . --json
```

Using the interpreter that has Hermes's dependencies, run the host suite and both registration modes against its source checkout:

```sh
python -B scripts/verify.py --host-source HERMES_SOURCE
```

Replace `HERMES_SOURCE` with the path to that checkout. The [checkout harness](harness.md) uses disposable homes, disables project plugin discovery, and does not contact a provider or change the active profile. The package validator can report private Hermes imports for route authentication, model metadata, exact child binding, and native disclosure. A warning is not an install-scanner verdict or evidence of compatibility. Review the warning against the exact host and run the checks for the capabilities you intend to use.

## Use Basalt aliases

For a disposable trial of the current provider and residency guards, add `--provider-guard` to `python -B -m scripts.verify_pinned_host` with the inputs in the [checkout harness](harness.md). It does not patch your installed Hermes. Stock Hermes and pre-guard admission hosts refuse the legacy `custom:basalt` route.

On a host with the resident identity overlay, register the engine's confirmed loopback origin in Hermes configuration before enabling that route. Add the entry under the existing `delegation.backends.orchestra` mapping without replacing the provider declarations or alias table. For example, for a Basalt instance on port `8081`, use:

```yaml
delegation:
  backends:
    orchestra:
      admission_protocol: bound-start-v1
      resident_engines:
        'http://127.0.0.1:8081': basalt
```

Confirm the origin against the installed engine before applying an upgrade. All routes bound to that registered origin share the residency guard regardless of their selector names. An unrelated route named `custom:basalt` is treated as a generic provider only when the capable host classifies it as such using its explicit registry. Do not switch a retained profile until its engine registration has been verified in an isolated copy.

Use the exact model ID Basalt serves and a loopback endpoint with a `/v1` or root base URL. Before admitting a worker, the guard checks the authenticated Basalt status endpoint. Offline, paused, missing, or failed models are refused without a generation request or an admission debit. Start Basalt and retry, or choose a separately configured hosted alias. An explicit Basalt alias never falls back automatically.

While a Qwen4 worker is active, another Orchestra worker in the same Hermes process can use that exact Qwen4 model but cannot switch Basalt to Glimmer or Nemo. The guard also checks the delegation chain, including a Basalt parent. If the parent stops waiting, a worker that is still unwinding retains its reservation. Other processes and applications are not covered by this reservation; the status check can detect activity at dispatch but cannot stop an external client from starting work later.

## Configure Local Provider Guard

In **Settings** → **Local Provider Guard**, enter the exact configured Hermes provider ID. An active guard requires a supported named provider using the lowercase `custom:` prefix. Select **Check availability** to verify reachability before launch, or **Limit distinct models** to cap the number of different exact model IDs with active workers on that provider, across aliases and sessions in this Hermes process. The cap starts at `1`. Workers using the same exact model share one model slot until the last of those workers exits. Their worker count is limited separately by the alias's **Parallel** and Hermes **Max parallel**. For example, with Basalt's model limit at `1` and `qwen4` at `Parallel=4`, four Qwen workers can run together if the session has room, but `nemo` cannot start while any Qwen worker is active. The independent Basalt residency guard still applies if the optional model limit is off or greater than `1`. With both provider switches off, you can save the provider identifier without activating the optional guard.

With **Check availability** on, a confirmed outage shows **Offline** in Overview and Settings. If the authenticated inventory check is inconclusive, the dashboard can check the configured loopback catalog without credentials. That observation cannot authorize a worker launch. Recovery restores the saved status without editing the policy. An inconclusive observation, a blocked model swap, or a full cap does not display **Offline**. A refused launch does not debit an admission or switch to a different alias.

## Activate only after the operator approves

1. Record the current `delegation.backend` and take a profile configuration backup.
2. Install the reviewed commit through the supported Hermes plugin flow for your build, leaving the package disabled and the previous backend selected. Open Desktop in the isolated trial so it reconciles its separate copy. [Verify both installed copies](#verify-the-installed-package) against that commit before enabling either contribution.
3. Open Orchestra's installed package details under **Hermes Market → Plugins → Installed**. On builds that label this surface **Capabilities**, open **Capabilities → Plugins → Installed** instead. Enable both contributions: the Agent contribution for the selected trial profile and the separate **Desktop: Orchestra** switch. If the combined list switch leaves the Desktop contribution off, use its switch in package details. Confirm **Orchestra** appears in Desktop navigation and opens the dashboard.
   - If the Agent switch times out, check `hermes plugins list --plain` in the same trial profile before trying again. The underlying activation can finish after Desktop stops waiting. If Agent remains disabled, the supported CLI path is `hermes plugins enable orchestra` in that disposable profile. In in-process isolation, `hermes orchestra status` confirms Agent registration. Return to the Desktop panel, select **Retry** if shown, and confirm the policy loads. If either contribution fails to load, don't select the Orchestra backend.
4. Complete the [compatibility preflight](#compatibility-preflight) while the previous backend is still selected. Open **Orchestra → Settings**, add only already authorized Hermes provider/model IDs, and save and read back the disabled policy. Compare each intended alias in the table and any legacy role chains in the JSON/migration review; do not switch if a route was dropped or rewritten unexpectedly.
5. Switch the Hermes delegation backend to `orchestra` only after the preflight and disabled-policy readback pass. Start a fresh session and run `/orchestra routing off` before sending test work if routing is not authorized for the trial.
6. With explicit operator approval for the test routes, run `/orchestra routing on` in the trial chat. Verify the chat's routing state and eligible alias before dispatching. This requires a Hermes host with Orchestra session-scoped admission; an unmodified pinned host refuses routing.
7. Run a short one-child text delegation. Confirm the model result in the session, then select **Orchestra → Timeline → Routes** to verify its recorded alias and admission. Test one intentionally ineligible route and check the refusal; skipped-alias fallback applies only to legacy role chains. Run an image task only for a route whose vision capability you verified and whose use the operator approved.
8. At the end of the disposable trial, run `/orchestra routing off` and verify `/orchestra routing status` in the same chat before handing the window back.

**Timeline** shows up to 30 recent audit events, newest first. Filter by Routes, Policy, or Workflows; use **Refresh** for a new snapshot. Routing rows show the revision and aliases recorded at the decision, even if the policy has since changed. The Timeline is not a complete history of launch failures, running tasks, provider completions, tokens, or charges. If audit data is unreadable, it is marked unavailable rather than counted as zero.

To search beyond the recent snapshot, select **Search retained route decisions**.
Filter by outcome, role, or exact alias, then select **Find route decisions**.
An alias matches the selected route on an admission or a recorded skipped
alias on a refusal. Use **Older route page** to go back, **Newer route page** to
return one page, or **Newest route page** to restart at the newest matches.
These controls reread the retained log with the same filters; they don't freeze
it. If a page fails to load, Timeline keeps the last loaded page. Changing a
filter starts a new search. **Download loaded route activity JSON** saves only
the displayed page. The audit ring is shared with other events, so older
decisions may no longer be retained.

In **Overview → Workflow queue**, select **Search queue** to find persisted
runs outside the recent sample. Filter by state, workflow, **Queue needs**, or
the exact run ID. The **Queue needs** filter applies on the server
before paging, so **Next page** only advances through matching runs.
The page status counts loaded matching rows with evidence flags.
Use **Next page** to continue in descending run-ID order. Select **View run**
to read current evidence and actions in the **Workflow run details** card inside
the **Workflow queue** section; the queue itself doesn't grant write access.
The **Evidence flags** column can show **Stale policy**, **Checks not all passed**,
**Judge verdict missing**, **Readiness not approved**, or **Blocked**. These flags
do not instruct you to approve a routine session. A dash means no flag applies.
The read-only summary covers only the loaded page,
starts no polling, and changes no run. An open queue page rereads the same
filters and cursor after a confirmed check, judge verdict, approval, archive,
or policy save. Select **Refresh** to reread an open queue after an external
change. Refresh does not start a queue search you haven't requested.

In **Overview → Alias activity**, hover over an **Accepted** count marked
**Full** to see when the rolling limit is estimated to have room for another
task. The estimate assumes no new tasks after the snapshot. It is not a
provider availability check or a reservation.

Each alias has a second line with its IQ, speed and routing description. Hover
over truncated text to see it in full. **Orchestra checks** distinguishes the
committed policy read, simulation of the first 12 enabled worker aliases, host
slot support, observed local-provider reachability, the workflow catalog, an
in-memory workflow smoke test, and historical worker results. Simulation does
not start a worker, spend an admission, authenticate provider credentials, or
run the Judge. Use `/orchestra doctor` for the owning chat's switches.

Workflow Judge, Local Provider Guard and other structured policy controls save
automatically once valid. Finish text/number edits with Enter or blur. Required
Judge mode is staged until at least one workflow is selected. **Save policy** is
only in **Full policy JSON**. Save or discard an open JSON edit before using
structured controls; an autosave never submits it.

In **Overview → Workflow runs**, select **View run** to fetch the exact run. The details show its artifact digest, version, policy revision, checks, and who recorded them. **Next action from the handoff** matches the exported suggestion. If the run is verifying and no check failed or is blocked, continue in the owning Hermes session; unverified evidence doesn't require a dashboard sign-off. A failed or blocked check is shown separately. Operator evidence and readiness forms require native owner access. **Reload run** fetches a new snapshot. An older approval is historical, not a current readiness verdict. Expand **Run history** to see recent steps and artifact changes. Older events may not include a digest or may fall outside the audit window. Reload while the detail is open to compare two reads. When a changed artifact clears a check result, the comparison marks it **Reset**.

### Review local check receipts

In the run details, expand **Review local check receipts**. Select **Choose JSON report** to pick the UTF-8 JSON report (up to 16 KiB) from [previewing check evidence](harness.md#preview-evidence-before-recording-a-workflow-check) with `--json`, not the original receipts. Or paste the report and select **Preview receipts**. The **Reported check receipts** table keeps the report order and shows each receipt's reported outcome and checkout comparison as separate columns. A summary line states how many receipts need review. A row needs review if it didn't report a pass or if the checkout comparison isn't **Matches**. When the report declares behavior coverage, a separate **Behavior coverage** table lists each behavior's **Surface**, **Expected** outcome, and **Observed** outcome from the linked check. A manual row such as **Native Desktop** is **Not exercised** by checkout commands rather than inferred from a passing command. The comparison describes the checkout used by the CLI, not the run's artifact. The report stays in Desktop; previewing doesn't record checks or change workflow state.

### Record checks and approve a run

On a Desktop connection with native owner access and in-process plugin isolation, choose a required check and outcome for a run in verification, then select **Record check**. When the handoff identifies a failed or blocked check, the form preselects it without writing. This records your assessment for the displayed artifact; it does not run the check. A failed or blocked check prevents completion. If Desktop can't confirm the recording, reload the run and inspect the check before trying again. The in-process operator CLI remains available for checks, approval, and archive.

To record an external judge report for a run in review that does not require the Orchestra Workflow Judge, compare the report with the displayed artifact digest, policy revision, and run version. In **Judge verdict**, enter the report's SHA-256 digest and select **Pass**, **Needs rework**, or **Stop this run**, then confirm the scope and select **Record judge verdict**. This form records your attestation only. It doesn't call the judge, store the report, or authenticate it. **Needs rework** requires the workflow owner to replace the artifact and rerun checks. **Stop this run** permits archival but no further work on that run.

To approve a run in review, select **Approve run…**. Check the displayed artifact digest, version, policy revision, required checks, and any recorded judge verdict, then select **Confirm approval**. A judge pass preserves the review state; only operator approval can mark the run **ready**. A checks-only approval remains available unless the selected workflow requires an Orchestra Workflow Judge pass. Approval does not publish the artifact. If confirmation fails, select **Reload run** and inspect its status before trying again.

Use **Download handoff JSON** in the run detail to save the displayed version, artifact digest, policy revision, checks, recorded approval, and a suggested next action. The export records what was read; it does not include check logs, histories, session IDs, or credentials. It does not run checks or authorize any action. For a stale-policy run, the checks and approval are historical and the handoff suggests creating a new run. Reload if Orchestra has noticed a newer version or could not confirm a write.

To archive a complete, ready, blocked, or stale-policy run, select **Archive run…**, then **Confirm archive**. This removes the run and its evidence from Orchestra's active store. Use **Download archive receipt JSON** before closing a confirmed archive if you need the artifact and version. The receipt cannot restore the removed evidence; Timeline retains only limited archive metadata. If the archive can't be confirmed, refresh Timeline or use **Reload run** to check what happened. Orchestra does not retry the write.

Switching between Orchestra tabs keeps unsaved Settings edits in the panel without changing policy. A changed task limit or brief limit shows the saved value and revision below the field. Select **Discard draft** to restore the saved values without sending a write.

Settings also lists up to five of the latest **Saved policy changes** from the retained audit log, newest first, with the same bounded summary used in Timeline. This audit sits below the alias table and **Review and save** near the bottom of Settings, out of the way of everyday controls. Reordering aliases without another edit auto-saves and appears as an order change. Provider guard summaries show switch and limit changes without recording the provider identifier. Older saves may have left the audit ring, events saved without change details show **No change details retained.**, and alias description text is never included.

If Settings can't verify a save, select **Refresh to verify**. The panel checks the saved policy and revision independently of the activity feed. If activity is unreadable, the Overview marks it unavailable rather than reporting no activity. An original-revision readback after an uncertain response doesn't prove the write failed: the request might still be in flight. If readback differs, the panel keeps the draft and locks saving without retrying. Copy the draft before selecting **Discard draft** if you want to reapply changes against the latest server policy.

### Configure and run the Orchestra Workflow Judge

Open **Settings → Orchestra Workflow Judge**. This is independent of the Hermes `/goal` judge and never chooses subagents.

1. Choose the judge and fallback from the model aliases. Either choice can be a regular alias or an alias marked **Judge Only**. That checkbox keeps the alias out of Orchestra subagent routing without disabling it as a judge.
2. Choose **Off**, **On demand**, or **Required**. **Off** prevents model reviews for workflow runs. **On demand** runs a review only when requested; a passing verdict is not needed to proceed. **Required** blocks approval and completion until the selected workflows have a passing Judge verdict for the exact artifact. Unselected workflows remain on demand. A Judge pass does not replace owner approval or required checks. This setting is separate from `/orchestra gates`, which also controls whether major-project plans in that chat require a Judge before owner approval. The structured controls save automatically; check the policy readback.
3. On a native owner connection, open the run after all required checks pass and the workflow owner requests review. Choose the exact UTF-8 file in **Orchestra Workflow Judge**. Its bytes must match the stored SHA-256 digest and total no more than 24,000 bytes. The judge receives that text and check outcomes, not the session transcript. Do not send secrets.
4. Confirm the transfer and select **Run Workflow Judge**. It tries the primary, then the fallback when unavailable, then the workflow's owning chat model if it can verify that route. It never uses the Hermes profile's default as a substitute. A negative or invalid verdict does not trigger a fallback.
5. Verify the returned verdict and model binding in the run details. This is review evidence, not approval. If the result is unavailable or unconfirmed, reload the run before trying again.

Model execution requires a Hermes host with exact, named Chat Completions bindings. Use a keyed provider declaration the host can bind without guessing an endpoint, changing credentials, or running its own fallback. On the unmodified pinned host, the settings and external attestation still work, but the host has no exact judge binding. Keep required judge mode off there. The session fallback uses the owning chat's saved primary route, API mode, and reasoning override, if any. It supports direct Chat Completions and API-key Responses routes with a matching provider endpoint. If the session route is missing, the provider endpoint changed, or the binding or effort is unsupported, Orchestra does not select a substitute.

### Verify the installed package

Record the full reviewed commit ID. Identify the installed package directory for the selected profile and the separate plugin directory used by the trial Desktop instance. Before activation, run this from the development checkout with the paths set explicitly:

```sh
python -B scripts/verify_candidate_package.py --repo "$ORCHESTRA_REPO" \
  --commit "$REVIEWED_COMMIT" --installed-package "$INSTALLED_PACKAGE" \
  --desktop-copy "$DESKTOP_COPY"
```

The verifier reads Git blobs directly, not the checkout's current files. It checks the agent entrypoints and the `engine`, `dashboard`, `desktop`, and `skills` trees, then checks the separate Desktop directory against the commit's `desktop/` tree. Hermes-generated `.hermes-package.json` in the Desktop directory is not candidate code. A mismatch, link, unexpected runtime file (including cached bytecode), or unresolved copy is a stop; use a clean disposable install, not an exception for stale files. The comparison checks bytes on disk, not what a resident renderer has already loaded or which directory it chose. Confirm the directory independently and start the trial with a fresh load. `plugin.yaml`'s version and the Settings policy revision are not release identifiers.

### Check supervised loader readback

After the operator approves activation in the disposable trial, keep the previous delegation backend selected and Orchestra routing off. Capture observations from the trial processes before editing or replacing any files. Do not use an inventory listing as proof of a load.

- **Agent:** Read the trial process's in-process `LoadedPlugin` entry for `orchestra`. Record `manifest.path`, `module.__file__`, and `enabled`. Set `load_error` to `null` only if `error` is absent and `load_failed` is false; otherwise use a short marker such as `"load_failed"`, not an error dump. Check for `orchestra_workflow` and `pre_tool_call` in that entry's `tools_registered` and `hooks_registered`. The hosted parent doesn't expose the child's imported file, so a hosted acknowledgment isn't enough for this check.
- **Desktop:** Read `file` and `status` from the Orchestra runtime loader record. **Capabilities → Plugins → Reveal** uses this record's file path. `loaded` means registration ran; `disabled` only means registration didn't run. Don't call `desktopPluginsRoot()` as a read-only probe; it can reconcile and change files.

Save these fields as UTF-8 JSON outside the installed directories. This is the shape of the record, not evidence to copy into one:

```json
{
  "schema": 1,
  "agent": {
    "isolation": "in_process",
    "manifest_root": "ABSOLUTE_MANIFEST_DIRECTORY",
    "module_file": "ABSOLUTE_IMPORTED_FILE",
    "enabled": true,
    "load_error": null,
    "tool_registered": true,
    "hook_registered": true
  },
  "desktop": {"file": "ABSOLUTE_DESKTOP_ENTRY_FILE", "status": "loaded"}
}
```

Run the package verifier again with `--loader-readback "$LOADER_READBACK"`, pointing `LOADER_READBACK` to the captured file. It requires the same reviewed bytes, the nominated paths, and a Desktop marker naming the installed package and its `desktop/` source. A contradiction is a failure (`1`); missing or unusable evidence is not verified (`2`). This checks consistency with the supplied observations. It does not capture or authenticate them, prove which bytes were previously in memory, verify the provider, or grant approval.

## Roll back

1. In the trial chat, run `/orchestra routing off` and confirm it with `/orchestra routing status`. If the chat is unavailable, skip to restoring the backend.
2. Restore the previous `delegation.backend` using the recorded setting. Start a new session and verify that it uses the previous backend; changing the setting does not cancel children or change routes already admitted.
3. Disable the plugin and its Desktop contribution if you no longer want either surface. Check that the previous backend can accept a small authorized task.
4. Keep the Orchestra state and the pre-change profile backup until you finish the rollback check. Do not copy data from the SQLite database into `config.yaml`.

## Policy

At narrow widths, focus an **Alias**, **Provider**, or **Model** field to see its complete value above the input. Hover also shows the full value. The preview does not resize the table or intercept clicks; the input still edits on one line and saves on Enter or blur.

In **Settings → Model aliases**, edit aliases in place in one fixed-width table that never scrolls sideways and never wraps cell values, including at half-width portrait sizes. Its columns are **Alias**, **Provider**, **Model**, **Context**, **IQ**, **Speed**, **Parallel**, **Effort**, **Vision**, **Judge Only**, **Status**, and **Actions**; the Model box is wider than Provider, which is wider than Alias, each box fills the same width as the other boxes in its column with no per-row save buttons, and numeric value boxes hold at most three digits. Alias, Provider and Model are left-aligned; Context, IQ, Speed, Vision, Effort, Parallel and Status are centered; **Actions** is right-justified. Type the alias name, provider or model and press **Enter** or leave the field (blur) to commit it; there is no **Rename** or **Set model** save button. **Context** is read-only. It shows the window known to Hermes from the registered provider, model catalog, or an exact Hermes model setting, abbreviated to at most three significant figures with the full count on hover. `—` means Hermes has no confirmed value. The alias routing floor is not the model’s context window. **Vision** is checked and locked when Hermes reports vision support, unchecked and locked when Hermes reports no support, and editable only when the exact provider/model capability is unknown. The grey **Effort** button cycles only the exact model’s advertised or explicitly configured levels. New bindings default to an advertised thinking level when available, not `Auto`. A legacy unset effort displays `Set` when choices are known; `—` means no selection and no available choices. **IQ** and **Speed** accept plain whole numbers from 0 to 999, not percentages; **Parallel** sets the number of simultaneous workers for this alias in one Hermes session (`parallel`; `0` adds no alias-specific limit). **Status** is a compact fit-content button that toggles between green `enabled` and dark `disabled`: legacy `availability: manual` aliases display disabled and are cleared to configured when toggled. The square **↑**, **↓**, and red **×** actions reorder or remove a row; the empty **Add alias** row at the bottom creates a disabled route. In **Alias descriptions**, each alias sits beside an equal-width editor that explains when the main model should use it.

You do not assign aliases to roles. When routing is enabled, the main model receives the enabled, configured aliases with their descriptions and IQ/speed numbers in the `alias` task parameter and chooses one per task, like choosing a skill. If you turn routing on before switching **Status** to enabled for at least one alias, Settings warns that the policy has no usable alias. These settings don't prove provider credentials or runtime availability. No fallback is tried for a model-chosen alias. Alias table edits auto-save and verify readback without a separate table save button or a banner shifting the table. Save status occupies a fixed line in **Review and save**. Open **Review draft changes** or **Open saved revisions** to inspect the separate summaries without the page reflowing during a save. **Save policy** explicitly submits raw edits in **Full policy JSON** against the displayed revision and confirms readback. The JSON can still edit legacy `roles` chains and compatibility fields for automation. The older policy routing field is preserved for compatibility; use `/orchestra routing off` in the owning chat to pause new worker routing there.

When a model's context is missing from the Hermes catalog, verify the limit for that exact route with the provider before adding a Hermes `model_overrides.<provider>.<model>.context_window` entry. Use the exact provider selector (including `custom:` if that is what the alias uses). Refresh Orchestra Settings and check the full token count on hover. A catalog refresh does not save or reorder the policy.

Renaming an alias also updates its saved Workflow Judge selections. Other
unsaved judge settings stay in the draft. If you want to remove a selected
alias, choose a replacement or clear its selection and select **Save policy**
before removing the row.

| Field | Meaning |
|---|---|
| `enabled` | Legacy profile field retained for compatibility, offline simulations, and storage cutover. It does not enable live routing. |
| `delegation.max_concurrent_children` (Hermes) | **Max parallel** displays the total simultaneous delegation workers allowed in one session, across aliases. Change this in Hermes configuration, not Orchestra policy. The legacy `max_parallel` policy field is ignored for live slot policies. |
| `max_brief_bytes` | Combined UTF-8 bytes of task goal and context, 1,024–64,000. |
| `aliases` | Up to 48 named routes. Each pins a Hermes `provider` and `model`. Their identifiers aren't endpoints or credentials. |
| `description` (per alias) | Optional trimmed text, at most 400 characters, shown below the alias table and in the main model's `alias` choice list. |
| `intelligence`, `speed` (per alias) | Optional operator-supplied whole numbers from 0 to 999, shown in the alias table as **IQ** and **Speed** (the main-model prompt still labels the field `intelligence`). They are plain values, not percentages or scores out of 100. Legacy text tiers (`basic`/`standard`/`advanced` and `slow`/`balanced`/`fast`) remain accepted and display their mapped number in the table. These are operator values, not benchmark results. |
| `roles` | Optional legacy ordered lists of one to four distinct aliases for `scout`, `coder`, `thinker`, `specialist`, or `reviewer`, kept for compatibility automation. The Settings table no longer edits them; the main model chooses a direct `alias` without a role. |
| `vision`, `context_tokens` | Capabilities shown from the upstream model catalog when it publishes them; the table makes Context read-only and fixes Vision to available/unavailable, leaving Vision editable only while unknown. A save normalizes known values into the stored policy. With no upstream fact the alias keeps its declared fallback; `context_tokens` accepts 1,024–10,000,000. Admission requires the larger of the caller's `min_context_tokens` and this estimate: one token per UTF-8 byte of the brief, plus 512 tokens, plus a fixed 16,384-token reserve if `vision_required` is true. This estimate excludes the host's system and tool prompts. |
| `enabled`, `availability` (per alias) | **Status** is a green `enabled` / dark `disabled` button, not a checkbox. A route must be `enabled: true` and `availability: configured`. Legacy `availability: manual` rows display as disabled and a Status click clears them to configured; `availability` remains in policy JSON only for backward compatibility. |
| `reasoning_effort` | **Effort** cycles only the exact provider/model's advertised levels. A new binding with a known list keeps a compatible selection, otherwise starts at the first advertised thinking level (`none` only if it is the sole choice). Existing saved settings are not rewritten by catalog refresh, reordering, or unrelated edits. A legacy unset row shows **Set** when choices are known; a dash means no effort is saved and no choices are known. |
| `parallel` (per alias) | Maximum simultaneous workers on this alias in a session. `0` uses only the Hermes session total. The Settings table converts old column values to `parallel`; it does not reuse them as `request_limit`. If configured explicitly alongside `parallel`, `request_limit` and `window_seconds` are separate legacy/advanced admission rules, not concurrency. |

For a named custom provider, the alias table can read the registered provider’s model catalog or a `reasoning_efforts` list declared under `providers.<name>.models.<exact model ID>` in Hermes config. Use only levels the upstream model advertises, in the order it publishes them. In an isolated lab without the provider plugin, verified vision declarations can be staged through Hermes `model_overrides.<exact provider selector>.<exact model ID>.supports_vision`. Set the boolean to `true` for vision-capable models or `false` for text-only models; leave it absent if unknown. Neither declaration verifies or enables a route. Refresh the panel to read current capabilities without writing policy.

Policy lives under `plugin-data/orchestra/state.sqlite3` in the profile that owns the route. It uses compare-and-set revision updates. Back it up through SQLite's backup facility or with Hermes and its dashboard stopped. Do not hand-edit a busy database or share it across hosts.

Provider and model identifiers are labels, not endpoints. Namespaced model IDs such as `data:tag`, `file:x`, or `org/model:tag` stay valid. Aliases, providers, and models reject recognized credential shapes at the start or after a non-alphanumeric separator, including later model path segments. This includes known Stripe, GitHub, GitLab, Slack, AWS and `sk-` formats. Screening is not a general secret detector: never enter credentials in identifiers. See [route label screening](#route-label-screening) for the endpoint forms rejected by the panel and server. Providers and models must also not be `auto`, `inherit`, or `default`.

Legacy tier ratings map to numbers for display and comparison: intelligence `basic` is 25, `standard` is 60, and `advanced` is 90; speed `slow` is 25, `balanced` is 50, and `fast` is 90. The saved string remains a legacy tier; new values should be whole numbers from 0 to 999.

On classified admission storage (schemas 2–4), enabling routing requires a positive, credential-free provider-identity proof for every active, configured alias. Named proofs use the exact lowercase provider selector (`custom:<name>`); built-in proofs use a colon-free lowercase selector and are accepted for schema 2 legacy admission. On a bound-start store (schemas 3–4), **Save policy** refuses active aliases whose provider is not lowercase `custom:<name>`, with `Active aliases on a bound-start store require lowercase custom: provider identities.` Disabled built-in or non-custom aliases may still be stored, but they cannot be proposed or committed through the bound-start protocol. In particular, an uppercase `custom:` provider can pass schema validation in Settings yet be refused when enabling on classified storage; use the exact lowercase selector verified by the host.

### Verify worker concurrency

Use a Hermes host with the [session-slot overlay](patches/orchestra-parallel.patch)
and `bound-start-v1` enabled for Orchestra. A host without that overlay cannot
run aliases with explicit worker slots. The patched bound path reads older
table values as slots, preserves previous admissions and alias order, and writes
the converted values only on a revision-checked policy save. It refuses a
worker before recording an admission when the alias or session has no slot.
Overlapping and nested calls share the same session total; an independent
session has its own slots. A worker releases its slot when it exits, not on a
clock or when the caller stops waiting. No automatic fallback is attempted.

### Ordered steps per subagent

On a host built with the [ordered assignment steps overlay](patches/ordered-assignment-steps.patch),
set `delegation.max_steps_per_task` in the Hermes profile to an integer from 1 to 12.
The default, `0`, disables host-owned checklists and leaves backend-defined fields alone.
When enabled, the host owns `steps`; don't enable the setting on a backend that uses that
field for a different purpose. Start a new session after changing the setting so the
tool schema reflects it. All steps on one assignment take one worker slot. The
stock plugin cannot enable the host feature from Desktop Settings.

To send three dependent steps to one worker, put them on the same `tasks` entry:

```json
{
  "tasks": [{
    "goal": "Correct the monthly report totals",
    "steps": ["Find the discrepancy", "Fix the calculation", "Verify the totals"]
  }]
}
```

Hermes rejects the entire batch before routing if a checklist is empty, exceeds the configured
count, or contains a blank, non-string, or over-1,024-byte UTF-8 entry. For a valid checklist,
Hermes adds the numbered steps to the goal before route selection. All steps share one worker,
one route, and the existing assignment budget. The host does not make each step a separate
tool-action gate or certify that the worker executed it in order.

### Route simulation

**Overview → Alias activity** counts tasks Orchestra allowed for each alias in
its rolling window. **Accepted** shows the count alone when there is no limit,
or the count and limit (for example, `2 / 5`). Hover for the window and
remaining allowance. These counts are not provider usage or successful runs.
A dash means the count is unavailable, not zero. **Outcomes** summarizes the
tracked worker results retained in the local audit log.

Settings lists unsaved control, alias-field, and role-order changes above the
form. Reviewing that list does not save or validate every possible policy.
Under **Full policy JSON**, **Download disabled policy JSON** copies the
confirmed saved policy with only the top-level routing switch turned off.
The caption names the saved routing state separately from the download copy
so an enabled saved policy is not misreported as off. It excludes unsaved edits and audit history. Paste it into **Review a legacy
migration** to inspect it before staging. It is not a database backup.

The route-preview and batch-preview HTTP endpoints remain for compatibility
automation, but Settings no longer mounts the simulator, tiered-intake, or batch
rehearsal panels; the Desktop flow is the alias table plus main-model alias
choice. For `/api/plugins/orchestra/route-preview`, send a measured scenario
(role or direct `alias`, optional alias pin, `brief_bytes`, `min_context_tokens`
and position) with the optional revision-matched draft. It returns the committed
and draft decisions on one usage snapshot without saving, dispatching, or
checking provider availability. A direct alias has no fallback; a legacy role
chain can skip ineligible aliases and requires pin confirmation when its chain
changed. A changed revision returns `409` rather than comparing mismatched
state.

`/api/plugins/orchestra/route-batch-preview` accepts `revision` and up to 12
ordered scenarios and simulates admission counts independently for the saved
policy and any valid unsaved draft. Each listed assignment consumes a simulated
slot only when admitted; a refusal consumes none but keeps its position. The
minimum context floor is separate from the required context (brief bytes,
prompt overhead, and vision reserve). Nothing is saved, dispatched, or reserved,
and provider availability is not checked.

### Compatibility preflight

Strict runtime screening is intentional. It can reject a legitimate legacy label such as `sk-local`, including in later model path segments. Before switching, rename affected aliases and update every role that references them. For a rejected provider or model ID, use an authorized replacement registered with Hermes that passes policy validation; do not invent a label for a provider/model that cannot serve it. Review the disabled migration draft against your intended routes; a successful conversion can still omit refused IDs.

For existing Orchestra state, run `hermes orchestra policy-preflight` in the selected **in-process** profile before switching. If it reports an invalid policy, stop and recover while the previous backend remains selected. This read-only check does not certify an unsaved draft. Hosted isolation lacks the operator CLI on the pinned host; complete any existing-state preflight and recovery in-process before a hosted trial. Never edit SQLite by hand:

```sh
hermes orchestra policy-preflight
hermes orchestra policy-reset --revision REVISION --backup path/to/new-backup.sqlite3
```

`policy-preflight` opens existing state read-only and prints `present`, `revision`, and `valid` (never raw policy values). It does not initialize a missing database. For an existing database in write-ahead logging (WAL) mode, SQLite can create `-wal` and `-shm` sidecars even during a read-only check. The destination checks that run before SQLite opens apply to `policy-reset`, not to standalone `policy-preflight`.

With explicit operator approval, `policy-reset` requires a matching revision, refuses valid policies, and writes a backup to a new private path. Do not use the database itself or its `-journal`, `-wal`, or `-shm` files as the backup path. On Windows, reset requires ordinary filesystem paths for both the state database and the backup; use offline recovery if the profile itself uses an extended-length or device path. The command replaces the unreadable policy with disabled defaults at the next revision. Reapply the corrected policy through the panel, verify the disabled policy readback, and repeat preflight before switching. If preflight reports a `null` revision or state has reached the maximum safe revision (`9007199254740991`), the command cannot reset it. Keep a backup and recover the profile offline rather than reusing an old revision.

The backup contains the full database, including the rejected policy and audit history. Use an established, private directory distinct from the one holding `state.sqlite3`, on the same local filesystem and through the same mount view. For example, create a sibling of the live database directory ahead of time. An alias of the live directory does not count. Other users must not be able to read staging files or modify either directory or its ancestors. Windows requires a writable local NTFS directory and protects the backup with an ACL for the creating account. POSIX requires hard links and directory synchronization. Keep the backup out of shared or synchronized folders and do not attach it to support requests.

Reset stages a standalone database in a temporary sibling directory and publishes it without overwriting the requested file. It flushes the backup data and the final directory entry before opening a live write transaction. If either flush fails, reset refuses the write and leaves any published file in place. Before opening SQLite, reset validates the destination and reserves an empty private file in staging. It refuses any occupied destination or `-journal`, `-wal`, or `-shm` name. Don't run a second program against the destination during recovery.

If `policy-reset` reports that the database is busy, stop the other writers and rerun `policy-preflight`. The command limits backup lock retries rather than waiting indefinitely. If a completed backup exists after an error, keep it: the reset might already have committed. If preflight confirms that recovery is still needed, use the reported revision and a new backup path.

### Upgrade existing storage

Existing Orchestra state can be on schema 1, 2, or 3. Bound-start routing, start receipts, and bound child outcomes require schema 4. Never edit `PRAGMA user_version` or the tables by hand. In an in-process profile, inspect the store and then cut over explicitly:

```sh
hermes orchestra status
hermes orchestra storage-preflight
hermes orchestra storage-cutover --from-schema CURRENT --target-schema 4 --revision REV --backup path/to/new-backup.sqlite3
```

`storage-preflight` opens existing state read-only, initializes no missing database, and returns `current_schema`, `target_schema` (4), `revision`, `routing_enabled`, and `ready`. A fresh profile reports `current_schema: 0`; run `hermes orchestra status` to initialize it (schema 1), then run preflight again. `ready` is true only when the current schema is between 1 and 3 and routing is disabled. Turn off Orchestra routing and quiesce other profile writers before cutover. Pass the exact current and target schemas and policy revision from preflight, plus a new private backup path in a separate trusted directory under the [backup path rules](#compatibility-preflight). The command refuses a matching-schema no-op without creating a backup, a changed schema or revision, an enabled policy, an incompatible schema, or an occupied backup name.

With those preconditions met, `storage-cutover` snapshots the pre-cutover state, publishes a verified standalone backup, applies every missing migration in one write transaction, and verifies the committed schema, revision, and disabled routing on a fresh connection. Existing policy, usage, events, and runs are retained; the receipt and outcome ledgers are created empty rather than backfilled. A backup or migration failure rolls back the schema change and retains any published backup. If post-commit readback fails, keep the backup and run preflight; do not assume cutover succeeded or restore over live state without inspection. This command upgrades storage only. It does not install a host that implements bound-start or observed-outcome protocols, prove provider identity or credentials, or enable routing. Ordinary admissions remain available at schema 4.

### Bound-start profile settings

Bound-start is a host option in the selected profile's `config.yaml`, not an
Orchestra policy field or Desktop control. On a verified Hermes build that
implements the bound-start protocol, enable it under the selected backend:

```yaml
delegation:
  backend: orchestra
  backends:
    orchestra:
      admission_protocol: bound-start-v1
```

Omit `admission_protocol` for ordinary admission. Any other value is refused
with no child started. After storage is cut over to schema 4, setting
`observe_bound_child_outcomes: true` under the same backend records bound-child
outcomes only on a host that implements the optional outcome protocol; the
pinned stock checkout does not. That setting and `bound-start-v1` are
profile-scoped host configuration, not provider credentials or policy aliases.
Use an approved Hermes config change, verify the saved value, and start a fresh
session. With bound-start selected on a schema 1–3 store, a delegation proposal
refuses with `Bound-start routing requires explicit storage cutover.` Run
[storage cutover](#upgrade-existing-storage) before retrying. Routing must
still be enabled and the selected alias must pass the normal provider-identity
and admission checks.

The server defaults routing to off, the brief limit to 12,000 bytes, and aliases and roles to empty. An alias requires an exact provider and model. Save an explicit `parallel` value to distinguish worker slots from legacy table settings. A minimal disabled policy looks like:

```json
{
  "enabled": false,
  "max_brief_bytes": 12000,
  "aliases": {
    "local-text": {
      "provider": "custom:local", "model": "qwen-local", "vision": false,
      "context_tokens": 32768, "reasoning_effort": null, "enabled": true,
      "availability": "configured", "parallel": 2
    }
  },
  "roles": {"scout": ["local-text"]}
}
```

## Inspect, migrate and archive

### Chat commands

Use `/orchestra` for the controls in this chat:

| Command | What it changes |
| --- | --- |
| `/orchestra` or `/orchestra status` | Shows this chat's orchestration, routing and Judge switches, plus policy revision and alias count. |
| `/orchestra on`, `/orchestra off`, `/orchestra reset` | Enables or pauses the structured workflow in this chat without changing routing. Reset returns to off. |
| `/orchestra routing on`, `/orchestra routing off`, `/orchestra routing reset`, `/orchestra routing status` | Enables or pauses new Orchestra routing for this chat only. Reset returns to on. |
| `/orchestra gates on`, `/orchestra gates off`, `/orchestra gates reset`, `/orchestra gates status` | Controls this chat's Workflow Judge reviews independently of routing. |
| `/orchestra doctor` | Read chat controls and policy; exercise the local workflow engine without starting a worker or Judge or writing state. |
| `/orchestra catalog` | List supported workflows and their saved Judge modes. A chat's gate can override those modes. |
| `/orchestra afk`, `/orchestra afk status`, `/orchestra afk off` | Starts away mode, reports the deferred count, or ends away mode and returns the queue in this chat. |
| `/orchestra plan` | Shows the exact active major-project plan, version, Judge result if applicable, and next step. |
| `/orchestra plan review VERSION` | Runs the plan Judge using in-chat disclosure consent when the tool cannot present it (for example, hosted plugin isolation). This is not plan approval. |
| `/orchestra plan approve VERSION` | Approves the exact plan version in this chat. Only available after a Judge pass, or directly when Judge gates are off. |
| `/orchestra help` | Lists the commands and their limits. |

New chats start with the structured workflow **off** and routing **on**. In a chat that uses the Orchestra delegation backend, the parent can pick from the same alias table and follows the same routing limits. There is no new plan, scaffold, or Judge step for a routing-only task. An existing plan approval or scaffold hold still applies; switching the workflow off does not waive it. Upgraded chats require explicit workflow opt-in; older builds that defaulted routing to off did not store an explicit off override. Use `/orchestra routing off` in any chat where you want to keep routing paused.

For the structured workflow without subagents, run `/orchestra routing off`, then `/orchestra on`. Judge gates default to on for workflow reviews. The three settings persist independently for the same Hermes session ID in the same profile, in `plugin-data/orchestra/session-controls.sqlite3`, without changing the profile policy or its revision. Neither switch selects a backend. To avoid alias conflicts, don't enable legacy Orchestrames and Orchestra together in one profile. These are chat tool controls, not a process sandbox.

Routing off blocks new `delegate_task` starts and manual continuations, including with Hermes' default backend. It also refuses new Orchestra route admissions without switching backends, stopping active workers, or changing other chats. Routing on does not select a backend, approve a plan, or bypass limits. On a compatible host, Orchestra requires the host's trusted session ID at admission; absent that scope, it refuses instead of falling back to the saved profile setting. Stock Hermes at the pinned revision lacks that bridge. The control does not follow a session ID rotated by context compression, extend to a nested worker's own session ID, or recall work already admitted. Host paths that resume already-bound work without new admission are not gated here. Messaging command access follows the host's policy; the plugin doesn't enforce a second owner-only check. Policy backups cover `state.sqlite3`, not these local session overrides.

Gates off skips all Workflow Judge reviews for runs owned by this session, even when profile policy normally requires a Judge. A skipped review never records a pass. Required checks, consent for actions that still need it, and separate operator approvals are unchanged. The CLI and panel use the run owner's setting for Judge actions; they cannot start a review or record a Judge verdict for a session with gates off. Turning gates back on restores the saved review policy for subsequent actions. A review already sent is not recalled, and existing findings stay with their artifacts.

Start `/orchestra afk` in an idle chat, then give the parent its task. The command does not change an already-running turn. While away mode is active, Orchestra saves native clarification questions and the model can log other unresolved decisions. It keeps working on authorized tasks that don't depend on those decisions. The model ends away mode and reports the queue when it reaches completion or has no authorized work left. Use `/orchestra afk off` to retrieve the queue yourself. Away mode never gives consent, answers a question, or overrides any approval; it does not start or resume a turn on its own.

On a Hermes host with worker authority, an assignment without `work_mode` is text-only: the worker uses the context you provide and has no tools or skills. Use `web_scout` for public web research or `repo_scout` for read-only access to the approved and scaffolded project tied to this chat. These modes don't grant shell, SSH, file writes, or credentialed connectors. If Hermes can't enforce a requested scope, Orchestra refuses the assignment rather than giving the worker the parent's tools. Older hosts without worker authority don't offer these modes or enforce the text-only default.

### Approve a major project in chat

Major intake holds new `delegate_task` calls for the session. The assistant drafts the task list, asks material questions, and freezes and presents a versioned plan. With Judge gates on, the configured Workflow Judge (or the eligible main-model fallback) reviews the exact text with the usual disclosure consent. A pass does not authorize work. With Judge gates off, there is no Judge call, consent prompt for that call, or Judge verdict. In both cases approve the displayed version using `/orchestra plan approve VERSION` in the owning session. A materially revised draft invalidates the old approvals; withholding approval keeps delegation on hold. Minor local work does not open this hold.

After approval the workflow continues to verification and completion without routine human approvals. When Hermes allows Orchestra to inject a follow-up turn in the owning chat (`plugins.entries.orchestra.allow_gateway_injection: true` for Desktop or messaging), approval queues that turn once. If the host declines, say “continue”; this resumes work without another approval. Separate authorization, where applicable, is unchanged. The hold applies at the Hermes direct-tool boundary for the exact session ID; it is not a shell/write sandbox or a guarantee against host paths outside that tool. The workflow skill tells the assistant to wait before local implementation as well. Judge-on plan review requires Hermes' exact named binding capability; the unmodified pinned host does not expose it. On that host, `/orchestra gates off` leaves chat approval available without a Judge. Plan drafts and verdicts are kept in the profile-local session-controls database until the plan is finished or replaced; do not put secrets in the plan.

In an in-process profile, `hermes orchestra status` prints the JSON overview: policy and revision, admission counters, recent events, and recent workflow runs. `hermes orchestra run RUN_ID` prints one exact run record.

If neither Desktop read can confirm the current policy, Settings keeps the last confirmed snapshot and any unsaved draft but pauses saving until a policy read succeeds. When only activity is unavailable, policy editing still works. For persistent policy-read failures, start with [compatibility preflight](#compatibility-preflight) in the same in-process profile. A read failure alone does not justify a reset; Desktop never performs recovery writes.

Preview a trusted, sanitized copy of an old Orchestrate config. In Git Bash on Windows, or in a POSIX shell on Linux, WSL or macOS, redirect it into standard input. Use `python` if that is your Python 3 command, and `json` instead of `yaml` for JSON:

```sh
python3 scripts/migrate_orchestrate.py --stdin yaml < path/to/legacy.yaml
```

The converter accepts no filename arguments on any platform. Your shell or caller opens the stream; use a trusted source on local storage and a blocking stream. A draft requires complete input through end-of-file. The converter does not establish the stream's origin.

For a nested configuration, omit `delegation.backend` or set it to `orchestrate`. If you set it explicitly and supply `delegation.backends`, that registry must contain `orchestrate`; otherwise the converter refuses the input rather than using outer routes. The converter refuses every other explicit selector and never reads another backend's route block. If present, each of `delegation`, `delegation.backends`, and `delegation.backends.orchestrate` must be a mapping. A malformed block produces no draft. If the snapshot selects a different backend, pass the standalone Orchestrate backend mapping instead. Do not change the live selector to produce a draft.

The converter accepts up to 2,000,000 bytes of UTF-8, prints a disabled draft to stdout and warnings to stderr, and writes no files. The converter rejects duplicate keys, repeated YAML anchor definitions, and recursive YAML aliases. Both safe YAML loaders (`PyYAML` and `ruamel.yaml`) accept ordinary mappings and sequences instead of tagged sets or ordered pairs. They reject non-scalar mapping keys, merge directives, and invalid boolean tags. JSON and YAML reject integer literals longer than 64 digits and numbers that convert to non-finite floats. Untagged YAML `.inf` and `.nan` are ordinary strings. A quoted integer longer than 64 digits in a numeric policy field uses the field default with a warning. Out-of-range policy values clamp or default with warnings.

The nested Orchestrate block overrides the settings it supplies. The most specific layer that supplies `max_parallel` or `max_parallel_subagents` controls the limit. Within that layer, a non-null `max_parallel` wins; otherwise the legacy spelling applies if supplied. If the effective value is null, the converter uses the Orchestra default, not a less-specific setting. The most specific layer that contains `aliases` or `tiers` supplies the route table. Within that layer, nonempty `aliases` takes precedence over `tiers`; a null or empty table with no alternative at that layer does not revive an outer table.

After applying layer overrides, every supplied role table must be a mapping: `roles`, `role_chain`, `role_default_aliases`, `role_default_tiers`, `offline_role_aliases`, or `offline_role_tiers`. A malformed table produces no draft. For each role, an explicit `roles` entry wins. Otherwise, a missing role or `[]` in `role_chain` uses the available legacy default and offline entries in order. Invalid entries in an explicit `roles` or nonempty `role_chain` do not trigger fallback.

Review the warnings and routes before saving. The converter does not copy endpoint fields, headers, telemetry, legacy caps, auxiliary routing, or runtime state. It screens the route labels it does copy.

In **Settings → Review a legacy migration**, paste the converter's JSON output and select **Review migration**. This shows changes against the saved policy, not the original configuration. Review omissions in the converter warnings separately. **Use as draft** replaces the local editor only; any unsaved edits are explicitly labeled for replacement. The usual revision-bound **Save policy** is still required. For synthetic disabled starting points, see [Single route](../examples/policy-single-route.json) and [Ordered fallback](../examples/policy-ordered-fallback.json); replace the placeholder provider and model IDs before enabling any route.

Add `--report` to the converter command to include diagnostic categories in
the JSON you paste. Desktop shows those categories beside the saved-policy
comparison. The report carries no raw warning text or omitted fields; the
detailed warnings still go to stderr. Without `--report`, stdout remains a
plain disabled policy and Desktop still accepts it.

For changed roles, **Role chain changes** shows the **Saved chain** and
**Proposed chain** in separate columns, both in routing order. **Not routed**
means that side has no chain for the role. Unchanged roles are omitted.
The same comparison appears in the policy editor when you change a chain.

If the preview warns that a v1 store refuses the draft, review aliases that use different spellings for the same legacy provider and exact model. A v1 store refuses this pair even with routing disabled. The preview keeps both aliases and their role-chain order; choose which route to keep and update the affected role chains before saving. This warning is a v1 compatibility check, not proof of provider ownership.

At the selected route-table layer, both `aliases` and `tiers` must be absent, null, a mapping, or a list. A malformed value produces no draft, even if the other table is valid. Absent, null, and empty `aliases` can still use valid `tiers` from that same layer.

### Route label screening

Route labels reject absolute paths (including absolute `file:` forms), `://`, the `http:`, `https:`, `ws:`, `wss:`, `ftp:` and `mailto:` prefixes, and dotted-host or `localhost` labels followed by a numeric port, with or without a path. The same checks apply in the panel and server. Namespaced IDs such as `file:x`, `custom:local`, `llama:7` and `org/model:tag` remain accepted. This screening is not a URL parser or a general secret detector. Remove endpoints and credentials from the input copy, including any placed in routing fields. Inspect stdout and stderr before using or sharing the draft.

## State and operator access

The server rejects link, junction, or reparse-point database, sidecar, and data-directory paths before opening state; run the profile under an OS account that agents cannot write to if they must not tamper with it. The operator CLI is trusted-local-terminal surface, not an authentication system: `engine/workflow_store.py` has no caller identity check, so an agent or program running as the same unrestricted OS account can call the same methods or impersonate the operator. Use OS account separation, Hermes sandboxing and repository protections when that matters. Archiving deletes the run body and prints the record to the caller; only bounded event metadata (`id`, `workflow`, `state`, `action`) remains in the event ring. Save any audit copy you need before archiving.

## Image delegation and plugin isolation

Orchestra's pre-tool compatibility hook automatically adds `vision_required: true` only when it runs **in-process** and can read the active session's pinned backend. Under `plugins.isolation: host`, the hook executes in a child process that has neither the active parent binding nor the pinned backend, so Orchestra does not guess from saved `config.yaml`. In hosted isolation, callers must set `vision_required: true` explicitly on any image task; the delegation schema documents that requirement. The same rule applies whenever no active parent binding exists.

## Workflow proof

For routine work that does not require hosted judge review, the owning Hermes session uses `orchestra_workflow`: `create` → `start` → `submit` → `complete`. Read the run back to confirm `state: complete`. This records the session's result for the exact artifact and policy revision. Unverified checks stay unverified, and the run does not gain approval. Known failed or blocked checks prevent completion. If the model needs a decision, answer it in the active session; there is no routine approval step.

If policy requires the Workflow Judge, the session requests `judge` for the exact submitted text and digest before `complete`. Hermes asks in the active chat before sending the artifact and recorded check statuses to the named judge routes. Confirm only if you want that artifact sent. A refusal, missing decision surface, or unverifiable result leaves the required review open. A valid `rework` needs a replacement artifact; `stop` ends the run. A judge pass does not attest checks, approve readiness, or authorize an external action.

Use `block`, `resume`, or `revise` when work changes. `hermes orchestra archive RUN_ID --version VERSION` removes a `complete`, `ready`, or `blocked` run, or any run under a stale policy revision. Use `hermes orchestra run RUN_ID` to read the exact run and `hermes orchestra history RUN_ID` to read retained history, even after archive. `catalog` lists the check IDs. Valid check outcomes are `pass`, `fail`, `not_verified`, and `blocked`.

### Operator-attested evidence and readiness

This separate path does not replace a decision in chat. On the pinned Hermes host, the operator CLI requires in-process isolation. The model cannot record trusted check outcomes or grant readiness approval. A workflow that requires the hosted judge cannot report completion until the exact artifact receives a passing hosted verdict.

Attest only a check you observed against the stated artifact. Use the operator CLI on a trusted local terminal:

```text
hermes orchestra attest RUN_ID --version VERSION --artifact DIGEST --check CHECK_ID --outcome pass
hermes orchestra approve RUN_ID --version VERSION --artifact DIGEST
```

Replace `RUN_ID`, `VERSION`, `DIGEST`, and `CHECK_ID` with the exact values from that run. The command prints the resulting record. Read the new version before another transition; once the policy or artifact changes, old evidence does not authorize progress. Approval does not deploy or merge. Avoid running an agent with OS privileges that let it impersonate an operator if that distinction matters to your threat model.

### Export and read back an archived run

Keep the archive record and the retained event history together under the same run ID:

```text
hermes orchestra archive RUN_ID --version VERSION
hermes orchestra history RUN_ID
hermes orchestra history RUN_ID --before BEFORE_ID
```

Redirect the outputs to files if you need an audit copy, for example `orchestra-archive-RUN_ID.json` and `orchestra-history-RUN_ID.json`. `archive` removes the stored run body, clears version and artifact fields from that run's older workflow events, and prints the removed record with its run ID, artifact digest, version, and `policy_stale`. Retained workflow events remain available through the bounded audit log. `history` is a read-only read of those events: it works for live and archived runs and prints `{ "ok": true, "run_id": …, "events": …, "next_before": … }`, newest first, matching `GET /api/plugins/orchestra/activity?run_id=…`. An unknown or expired run ID returns an empty `events` list and `next_before: null` rather than restoring anything. When `next_before` is not `null`, pass it as `--before` for the next page and stop when it is `null`. Archiving does not restore deleted workflow evidence, and retained events still expire with the audit ring.

To read the same retained history in Desktop, select **Timeline**, enter the run ID under **Find workflow activity**, and select **Find run by ID**. Check that the newest event is that run's `archive` action, that the retained rows belong to the same run ID, and that no other run's events appear. Use **Older page** until it is unavailable and **Download loaded run activity JSON** to save only the displayed page. The archive receipt's **View run in Timeline** shortcut performs the same exact-run lookup.
