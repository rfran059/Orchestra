# Upstream capability gap matrix

The skill inventory comes from the pinned source trees. Duplicate astack client bundles count once and test fixtures are excluded. The separate non-skill table records substantive mechanisms such as operator commands, verification and evaluation tooling, and host integration. Each disposition has a local anchor or a reason.

To compare the rows against a recursive tree at each pin (not just the matrix totals), remove `/SKILL.md` from the selected blob paths. Strip `pstack/` for pstack. Map mstack `packs/<pack>/skills/<name>` to `<pack>/<name>` and `directory/mstack-finder/skills/mstack` to `directory/mstack`. Keep gstack paths relative to the repository, excluding test fixtures, and call the root `SKILL.md` `gstack`. For astack, select only `dist/agentskills/skills/astack-<name>/SKILL.md` and use `<name>`.

| Repo | Pin | Inventory | Source path basis |
|---|---|---|---|
| pstack | `37a77f767cd0a409a746e00bff005f6a9166d218` | 63 SKILL.md entries (60 skills + 3 benny automations) | `pstack/` tree in `cursor/plugins` |
| mstack | `f1a6903eb63b893ad739ad0e06b2a267e293368e` | 228 skills across 46 packs (test fixtures excluded) | `packs/*/skills` plus finder |
| gstack | `919b0d549f12725ac7c5fcc0931e1345308a1f46` | 75 unique SKILL.md entries (fixtures excluded) | root and nested skills |
| astack | `0e29809e22b41a9c72ff2aeda561a5b6a20a7208` | 43 canonical skills (four client builds and upstream copies deduplicated) | `dist/agentskills/skills` |

## Mechanisms beyond skill files

| Repo and mechanism | Disposition | Anchor or reason |
|---|---|---|
| pstack `pstack/agents/comment-sicko.md`, `pstack/skills/no-comments/SKILL.md` | **out-of-scope** | An upstream review agent's comment-style policy isn't a release gate. No additional host agent is mounted. |
| pstack `pstack/skills/poteto-mode/playbooks/shipping.md` independent-verifier rule | **out-of-scope** | Review continuity records caller-supplied evidence, not proof that a separate author ran a check. The local candidate gate requires fresh checks, not independent-person attestation. |
| pstack `pstack/skills/poteto-mode/playbooks/shipping.md` review reuse after rebase via `git patch-id` | **implemented** | `scripts/review_reuse.py`; `tests/test_review_reuse.py`; `docs/four-stack-workflow.md` O150. Preserves whitespace and never imports a test pass or an approval. |
| pstack `pstack/skills/poteto-mode/playbooks/visual-parity.md` baseline comparison | **implemented** | `scripts/visual_baseline.py`; `tests/test_visual_baseline.py`. Compares supplied PNG bytes; does not capture screens or prove native parity. |
| pstack `pstack/README.md` static playbook catalog and model slug table | **rejected** | static catalog and vendor-specific slugs exceed Orchestra scope; policy ratings live in operator policy |
| pstack `pstack/skills/poteto-mode/scripts/watch-pr/` | **out-of-scope** | Remote PR polling, stack/merge gate state, and GitHub account integration are outside the local harness. |
| pstack `pstack/skills/poteto-mode/scripts/worktree-audit.sh`, `worktree-cleanup.md` | **out-of-scope** | No host-wide worktree inventory, Cursor transcript lookup, or cleanup of operator worktrees. |
| pstack `pstack/skills/poteto-mode/scripts/bootstrap.ts` | **rejected** | Helpers do not install or auto-bootstrap Bun packages. |
| pstack `pstack/skills/poteto-mode/playbooks/eval.md` | **implemented** | `scripts/delegation_eval.py`; `scripts/eval_regression.py`; `tests/test_eval_regression.py`. Checks supplied paired outcomes and controls; protocol conduct, judge-label blinding, sanitizing runs, and contamination audits stay with the study operator. |
| pstack `pstack/skills/poteto-mode/playbooks/` shipping, babysit, autopilot and Bugbot workflows | **out-of-scope** | Upstream PR stack retargeting, CI watching and comment triage require a separate authenticated PR workflow. Neither local evidence nor a worker result grants remote write authority. |
| pstack `pstack/skills/poteto-mode/playbooks/` autonomous-run, phase, pause, forensics and coding playbooks | **out-of-scope** | Agent reasoning, wake/scheduling, and transcript pickup are host responsibilities. The local harness consumes explicit plans, test lanes, and handoff evidence without running these playbooks. |
| pstack `pstack/skills/statechart/scripts/` | **rejected** | Formal TLA+/TLC and Lean verifier/render toolchains aren't the required local proof or editable workflow atlas. |
| pstack `pstack/plugin.json`, `pstack/.cursor-plugin/plugin.json`, `pstack/automations/benny/` | **out-of-scope** | Cursor and Slack/tracker agent manifests, fixtures and config templates aren't Hermes packaging. |
| pstack `pstack/skills/show-me-your-work/scripts/log.sh` | **implemented** | `scripts/evidence_ledger.py`; `tests/test_evidence_ledger.py`. Emits append-safe TSV rows from explicit input with formula neutralization. No transcript audit, wall clock, or reviewer dispatch. |
| pstack `pstack/skills/create-verification-skill/references/feature-map-example/` | **implemented** | `scripts/verification_runbook.py`; `tests/test_verification_runbook.py`; `docs/four-stack-workflow.md`. Renders the runbook and per-feature pages from an explicit plan. The operator drives the real app and collects proof; no Cursor skill install. |
| mstack `packs/core` guard.py host hook | **rejected** | fail-open Claude Code hook with disable switch; not a security boundary and not shipped |
| mstack `mstack-level` explanation mode | **out-of-scope** | explanation-only host skill; does not change checks |
| mstack `packs/dev/skills/parallel/scripts/lanes.py` parallel lane check | **implemented** | `scripts/lane_check.py`; `tests/test_lane_check.py`. Advisory disjoint-scope and returned-path checks; no worktree creation, dispatch, or merge. |
| mstack `packs/lean/hooks/session_notice.py` and `packs/lean/hooks/agent_budget.py` | **out-of-scope** | Host session hook and agent counters are not the offline read-set budget; Orchestra does not apply these hooks to outside agent activity. |
| mstack `tools/release_check.py` publication privacy preflight | **implemented** | `scripts/candidate_privacy.py`; `tests/test_candidate_privacy.py`; `scripts/verify_candidate_release.py`. Scans the exact export before extraction with bounded redaction rules; binds to its digest. No worktree publish set, personal-email/private-word checks, or history scan. |
| mstack `packs/dev/skills/commit/scripts/gate.py` | **out-of-scope** | Required external mstack dependency, not copied or emulated in Orchestra. The operator uses the installed gate to check explicit staged paths, then verify the exact commit. See `docs/harness.md` and the candidate evidence. |
| mstack `tools/validate.py`, `standard/RULES.md`, `standard/DESCRIPTIONS.md`, `standard/TESTS.md` | **out-of-scope** | Authoring and catalog-wide skill validation, templates, and trigger/silence/benefit standards are pack-maintainer tooling. Not the Orchestra tool-schema validator. |
| mstack `tools/build_evals.py`, `tools/run_case_tests.py`, `tools/run_smoke.sh`, `tools/run_lane.sh`, `tools/run_triggers.sh`, `tools/run_all_triggers.sh` | **out-of-scope** | Claude-specific eval case generation, credentialed provider runners and upstream per-pack case suites. The local harness only validates supplied evaluation records. |
| mstack `tools/install_skills.py` | **rejected** | No agent-skill installation or host-config manipulation by shipped checkout helpers. |
| mstack `tools/build_map.py`, `tools/build_site.py`, `tools/build_directory_plugin.py`, `tools/hooks/pre-commit`, `packs/*/.claude-plugin/plugin.json` | **out-of-scope** | Upstream pack distribution, marketplace and site generation, plus pre-commit auto-staging, are not the Hermes packaging contract. |
| mstack `packs/core/agents/task-worker.md`, `packs/dev/agents/task-builder.md`, `packs/lean/skills/fanout-budget/scripts/budget.py` | **out-of-scope** | No alternate Claude agents, reading Claude transcripts or installing session-token gates. Hermes owns agent execution and host budgets. |
| mstack `packs/dev/skills/land/scripts/preflight.py` | **out-of-scope** | A branch merge/recheck and merged-result suite are not a local source candidate. Neither local verification nor a review authorizes a land. |
| mstack `code_map.py`, `case.py`, `ledger.py` in the dev pack | **out-of-scope** | Source navigation, structured debug cases, and a second per-task build ledger aren't needed to run Orchestra's scoped lane checks and record exact evidence. |
| mstack `scan.py`, `envnames.py`, `workflow.py`, `triage.py`, `pii_scan.py` in dev, ops and test packs | **out-of-scope** | General-purpose defensive code, environment-name, workflow, saved-log and fixture PII audits. Commit and candidate checks remain targeted, not a general repository scanner. |
| mstack `cases.py`, `bugrep.py`, `budgets.py` in test and product packs | **out-of-scope** | Product-specific Markdown case, bug-report and nonfunctional-budget authoring/validation. The harness validates explicit proof references and budget reports, not arbitrary project formats. |
| mstack `packs/ai/skills/tool-lint/SKILL.md` structural lint of exported tool definitions | **implemented** | `scripts/lint_tool_schema.py`; `tests/test_lint_tool_schema.py`; `docs/harness.md`. Checks Orchestra's own registration and both empty and configured delegation fragments. No host-wide overlap analysis or automatic renames. |
| gstack `docs/eval-calls.md` pre-run evaluation budget arithmetic | **implemented** | `scripts/eval_budget.py`; `tests/test_eval_budget.py`. Prices caller-supplied estimates or observations; no price catalog, gate/HEAD binding, paid runs, or approval receipt. |
| gstack `lib/eval-gate-integrity.ts` grader controls | **implemented** | `scripts/eval_regression.py`; `tests/test_eval_regression.py`. Checks supplied controls in both orders and compares recorded paired outcomes; no upstream grader lock or A/A experiment. |
| gstack `lib/eval-aa-noise.ts`, `lib/eval-grader-lock.ts`, `bin/gstack-eval-plan` | **out-of-scope** | Running A/A trials, calibrating a gstack-specific minimum detectable difference, locking an external grader, and authorizing paid trials belong to the experiment runner. Orchestra analyzes supplied observations without starting experiments. |
| gstack `docs/ship-budget.md` host token cap and per-purpose wire budget | **out-of-scope** | requires host token metering/stop authority; O148 only prices caller-supplied plans |
| gstack `docs/model-policy.md` automatic model escalation and cost cap | **rejected** | upstream runtime caps contradicted its docs; Orchestra uses operator policy and never auto-escalates |
| gstack `docs/ship-budget.md` candidate receipt identity | **implemented** | `scripts/verify_candidate_receipt.py`; `tests/test_candidate_receipt.py`. Binds local archive and lane log digests to nominated commit and tree; it does not authenticate the origin of imported bytes. |
| gstack `lib/evidence-bundle.ts`, `lib/tree-receipt.ts`, `docs/pr-receipt.md` remote receipts and imported-proof reuse | **rejected** | No PR footer writes or importing old candidate passes. Required lanes run fresh. The advisory patch comparison is not a gate or approval. |
| gstack `docs/ship-policy.md` base-branch load, trust, and policy gates | **out-of-scope** | No PR ship-policy loader. Local commands require explicitly trusted inputs; a file in a checkout doesn't authorize its own execution. |
| gstack `lib/approval-classes.ts` exact-effect permission binding | **implemented** | `engine/workflow.py`; `tests/test_workflow.py`. Approval is exact-artifact and policy-revision scoped. No added-line approval classes, PR citations, or remote grants. |
| gstack `lib/base-red.ts` failure attribution | **implemented** | `scripts/base_red.py`; `tests/test_base_red.py`. Classifies captured failures against nominated local commits; it runs no reproduction or ship workflow. |
| gstack `lib/flaky-run.ts` flaky repetition | **implemented** | `scripts/flaky_triage.py`; `tests/test_flaky_triage.py`. Repeats an explicit workload; no automatic retry, quarantine, or overriding a failed required check. |
| gstack `docs/test-value-bar.md` regression proof | **implemented** | `scripts/prove_test.py`; `tests/test_prove_test.py`. Runs the bounded Python proof sequence, not a repo-wide test-value sweep or retirement recommendation. |
| gstack `docs/context-bill.md`, `lib/context-bill.ts` context accounting | **implemented** | `scripts/context_request_smoke.py`; `tests/test_context_budget.py`. Measures and checks Orchestra's own request and one bundled skill; no catalog-wide token accounting or token-count egress. |
| gstack `lib/skill-contract.ts`, `lib/skill-gates.ts`, `hosts/claude/hooks/` | **rejected** | Do not install host stop hooks, harvest transcripts, or claim a hook is a security boundary. Orchestra tracks explicit workflow state. |
| gstack `lib/qa-evidence.ts`, `lib/e2e-receipt.ts` | **out-of-scope** | General browser QA and digital-twin orchestration are separate products. Orchestra tests its own UI and compares supplied visual baselines. |
| gstack install, telemetry, first-run egress and private state-root controls | **out-of-scope** | Upstream client setup, telemetry storage and state roots are not Hermes plugin packaging. Orchestra uses trusted Hermes storage and verifies its local candidate privacy boundary. |
| gstack `docs/review-policy.md` specialist convergence and release workflows | **out-of-scope** | Reviewers and the owner decide response and review convergence; no remote PR review/merge automation, deployment, or release state owned by this helper. |
| astack `src/astack/change-proof` committed scope and proof references | **implemented** | `scripts/change_proof.py`; `tests/test_change_proof.py`. Checks that the plan covers the exact nominated commit diff and reports all structural blockers. Supplied outcomes and references are not authenticated; no execution planner, host proof ladder, or approval. |
| astack `src/astack/grant` natural-language full-send/merge grants | **rejected** | prose grant parsing is fragile privilege escalation; Orchestra uses explicit operator commands |
| astack `src/astack/hook/`, `src/astack/pr/`, merge grant store and full-stop latch | **rejected** | No cross-client hook installer, PR agent, git-write interceptor, natural-language or base-branch grant store. Explicit Hermes/operator authorization stays separate from evidence. |
| astack `src/astack/review-record.ts`, `review-store.ts`, `review-growth.ts`, `pr-review-profile.ts` | **out-of-scope** | No persisted PR reviewer launches, separate profile DSL, or decision log used to trigger a provider/merge. The local continuity report computes an exact reviewed range from explicit checkpoint and open findings. |
| astack `src/astack/plan/`, `cli/commands/{plan,session,board,plan-ticket}.ts` | **out-of-scope** | No astack plan DSL, second session/board store, or tracker-backed PR waves. Local dependency planning and the existing native workflow are independently checked. |
| astack `docs/reference/adr-lifecycle.md`, `src/astack/adr.ts`, `scripts/check-adr.ts` | **out-of-scope** | The checkout harness records rationale and supersession, not a separate dated Markdown ADR indexing, amendment or immutability policy. |
| astack `check ci-pins`, `check pr-head`, `watch-pr`, `check migrations`, `check stack-config` | **out-of-scope** | CI/remote PR and Supabase stack operations belong to their owners. Local source and package checks don't validate GitHub branch protection or operate a stack. |
| astack `scripts/secrets.ts`, `scripts/neutral.ts`, `scripts/validate.ts`, `scripts/drift.ts`, `scripts/apply.ts`, `scripts/release.ts` | **out-of-scope** | General secret scanning, cross-client packaging, managed writes and public-tree tooling. Orchestra's staged-file commit gate and exact archive/install checks are bounded; no pinned scanner download or client install. |
| astack `check comments`, `check types`, `check ste`, `check pr`, `check ticket`, `doctor`, `init`, `gates` | **out-of-scope** | Upstream style/ticket policy and client installation/trust inspection. The Orchestra doctor describes its own checkout without installing hooks or setting host privileges. |
| astack `formal/`, `tests/property/` | **rejected** | No TLA+/domain-effect checker or imported proof system. The plugin checks its own policy and workflow invariants with ordinary tests; tests are not formal proofs. |
| astack docs ADR 0013 zero-use skill cut and word-budget ratchet | **out-of-scope** | skill-catalog maintenance policy; Orchestra pins one small skill entry and context budgets |
| astack `dist/*` four duplicated client builds and formal TLA proof | **rejected** | generated client duplication and formal proofs are outside plugin scope |
| mstack `tools/record_results.py`, `tools/rescore_benefit.py`: comparable versus treatment-only graders | **implemented** | `scripts/delegation_eval.py`; `tests/test_delegation_eval.py`. Explicit matched arms and declared diagnostic-only checks; doesn't ingest Claude eval JSON or compute per-skill trigger/silence/benefit totals. |
| astack `src/astack/spec-drift.ts`: bidirectional explicit spec/control drift | **implemented** | `scripts/requirements_trace.py`; `docs/four-stack-workflow.md`; `tests/test_requirements_trace.py` |
| gstack `docs/test-impact.md`, `lib/test-impact/key.ts`, `.gstack/always-run.json`: test-input reuse eligibility | **rejected** | Do not skip a required check or import a previous pass: the exact candidate contract requires fresh lanes. O150 compares patch identity for advisory review only; it is not equivalent to gstack's input keys. |

## Missing-fit queue (C2)

The reopened capabilities now have implementations and focused tests. Bind the
privacy preflight, portable schema lint, and O150 whitespace regression to the
exact successor candidate before closing C2.

### pstack — pinned `cursor/plugins` `37a77f767cd0a409a746e00bff005f6a9166d218`

### pstack skills and automations

| Capability | Disposition | Anchor or reason |
|---|---|---|
| `automations/benny/skills/reproduce-and-fix-issues` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `automations/benny/skills/setup-benny` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `automations/benny/skills/triage-issue-reports` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/architect` | **out-of-scope** | interactive design playbook; Orchestra records decisions and workflow state instead |
| `skills/arena` | **out-of-scope** | multi-candidate model tournament; no provider calls in Orchestra helpers |
| `skills/automate-me` | **out-of-scope** | agent style-authoring skill; not a plugin or harness capability |
| `skills/benchmark-checklist` | **implemented** | scripts/paired_probe.py; tests/test_paired_probe.py. Alternating pairs and explicit work checks; the operator supplies the workload rationale, limiter, and tuning plan. No automatic profiler or statistical verdict. |
| `skills/blast-radius` | **out-of-scope** | An investigator traces semantic callers, flags, dependencies and runtime effects. File-scope checks and lane suggestions do not perform that investigation. |
| `skills/bro` | **out-of-scope** | plain-language restatement; not a plugin capability |
| `skills/correct` | **out-of-scope** | agent lesson-encoding workflow; not a plugin capability |
| `skills/create-formal-verification-skill` | **rejected** | formal TLA+/Lean proofs excluded; ordinary tests and exact proof floors are the verifier |
| `skills/create-verification-skill` | **implemented** | scripts/verification_runbook.py; tests/test_verification_runbook.py. Generates a reviewable checkout runbook and feature map from explicit input; no interview agent, mounted skill, or automatic drive. |
| `skills/figure-it-out` | **out-of-scope** | Human/agent workflow design and hypothesis iteration. A preview of declared phases is not a workflow designer. |
| `skills/how` | **out-of-scope** | code walkthrough mode; not a plugin capability |
| `skills/in-your-own-words` | **out-of-scope** | conversation confirmation skill; not a plugin capability |
| `skills/interrogate` | **out-of-scope** | multi-model adversarial review; provider-specific and outside offline scope |
| `skills/ketchup` | **out-of-scope** | chat catch-up skill; not a plugin capability |
| `skills/ketchup-video` | **out-of-scope** | chat catch-up video; not a plugin capability |
| `skills/maintain-formal-verification-skill` | **rejected** | formal TLA+/Lean proofs excluded; ordinary tests and exact proof floors are the verifier |
| `skills/maintain-verification-skill` | **implemented** | scripts/verification_runbook.py; tests/test_verification_runbook.py. Rerender reviewed source facts; record check states separately. No source-reader wave, live automation, merged PR, or assumed pass. |
| `skills/make-bot-ui` | **out-of-scope** | bot UI authoring workflow; not an Orchestra surface |
| `skills/no-comments` | **out-of-scope** | repo style/comment policy; not a plugin or harness capability |
| `skills/no-prose` | **out-of-scope** | documentation ablation policy; not a plugin or harness capability |
| `skills/poteto-help` | **out-of-scope** | skill selection help for pstack; not an Orchestra surface |
| `skills/poteto-mode` | **out-of-scope** | agent interaction mode; not a plugin or harness capability |
| `skills/principle-attack-the-premise` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-boundary-discipline` | **implemented** | validated API/policy boundaries in engine/policy.py and dashboard/plugin_api.py |
| `skills/principle-build-the-lever` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-encode-lessons-in-structure` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-exhaust-the-design-space` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-experience-first` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-explain-the-number` | **implemented** | docs/delegation-evaluation.md; scripts/eval_budget.py |
| `skills/principle-fix-root-causes` | **out-of-scope** | Required engineering practice, not a tool that finds a causal defect or installs a sensor. |
| `skills/principle-foundational-thinking` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-guard-the-context-window` | **out-of-scope** | Upstream agent summarization and delegation practice, not the plugin's measured tool/skill size budgets. |
| `skills/principle-laziness-protocol` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-make-operations-idempotent` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-migrate-callers-then-delete-legacy-apis` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-minimize-reader-load` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-model-the-domain` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-never-block-on-the-human` | **implemented** | docs/goal-contract.md working cadence; operator approval gates |
| `skills/principle-outcome-oriented-execution` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-prove-it-works` | **implemented** | scripts/verify.py; scripts/project_workflow.py; docs/harness.md |
| `skills/principle-redesign-from-first-principles` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-separate-before-serializing-shared-state` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-sequence-verifiable-units` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-subtract-before-you-add` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/principle-test-behavior-not-implementation` | **implemented** | scripts/project_workflow.py behavior coverage; tests |
| `skills/principle-type-system-discipline` | **out-of-scope** | agent workflow/automation playbook; not an Orchestra plugin capability |
| `skills/recall` | **out-of-scope** | chat-history reconstruction skill; Hermes session history covers this |
| `skills/reflect` | **out-of-scope** | agent skill-editing reflection; not a plugin capability |
| `skills/reframe` | **out-of-scope** | conversation framing; not a plugin capability |
| `skills/setup-pstack` | **rejected** | No always-applied Cursor role/model budget rule. The main Hermes model chooses a configured alias; per-alias effort and ratings remain operator policy. |
| `skills/sharpen` | **out-of-scope** | prompt-rewriting skill; not a plugin capability |
| `skills/show-me-your-work` | **implemented** | scripts/evidence_ledger.py; examples/evidence-ledger-plan.json; docs/four-stack-workflow.md O149 |
| `skills/statechart` | **rejected** | TLA+/Lean statechart generation excluded as a default proof system |
| `skills/swarm` | **out-of-scope** | general fan-out agent playbook; Orchestra exposes bounded max_parallel and delegate_task |
| `skills/tdd` | **implemented** | tests/ suite; scripts/prove_test.py; docs/harness.md |
| `skills/teach` | **out-of-scope** | teaching mode; not a plugin capability |
| `skills/technical-writing` | **out-of-scope** | writing-style skill; not a plugin or harness capability |
| `skills/typescript-best-practices` | **out-of-scope** | TypeScript-only style guidance; Orchestra ships Python/React |
| `skills/unslop` | **out-of-scope** | writing-style skill; not a plugin or harness capability |
| `skills/why` | **out-of-scope** | design-rationale walkthrough; not a plugin capability |

### mstack — pinned `manjunani/mstack` `f1a6903eb63b893ad739ad0e06b2a267e293368e`

### mstack skills by pack

| Capability | Disposition | Anchor or reason |
|---|---|---|
| `directory/mstack` | **rejected** | skill catalog/finder; Orchestra ships one small workflow skill entry |
| `3d/blender-task` | **out-of-scope** | domain-specific verification pack (3d); outside Orchestra plugin scope |
| `3d/gltf-gate` | **out-of-scope** | domain-specific verification pack (3d); outside Orchestra plugin scope |
| `3d/rig-motion-check` | **out-of-scope** | domain-specific verification pack (3d); outside Orchestra plugin scope |
| `3d/text-to-3d` | **out-of-scope** | domain-specific verification pack (3d); outside Orchestra plugin scope |
| `3d/three-verify` | **out-of-scope** | domain-specific verification pack (3d); outside Orchestra plugin scope |
| `adtech/ad-spend-reconcile` | **out-of-scope** | domain-specific verification pack (adtech); outside Orchestra plugin scope |
| `adtech/consent-tracking-check` | **out-of-scope** | domain-specific verification pack (adtech); outside Orchestra plugin scope |
| `adtech/utm-check` | **out-of-scope** | domain-specific verification pack (adtech); outside Orchestra plugin scope |
| `ai/eval-gate` | **implemented** | scripts/eval_regression.py; tests/test_eval_regression.py. Paired comparison of supplied captures with critical-check and uncertainty reporting, not the mstack baseline store or Student-t protocol. |
| `ai/injection-test` | **out-of-scope** | prompt-injection corpus testing is an external evaluation concern |
| `ai/judge-check` | **implemented** | scripts/judge_calibration.py; tests/test_judge_calibration.py. Reports raw agreement, confusion table, Cohen's kappa, descriptive uncertainty, and disagreement IDs from separately supplied labels. No live grading, threshold, or runtime Judge verdict. |
| `ai/mcp-check` | **out-of-scope** | stdio MCP server smoke is a Hermes integration concern, not an Orchestra helper |
| `ai/rag-check` | **out-of-scope** | retrieval evaluation is outside Orchestra plugin scope |
| `ai/spend-check` | **implemented** | scripts/eval_budget.py; scripts/delegation_canary.py. Caller-supplied budget arithmetic and request accounting, not a raw usage/cost log analyzer. |
| `ai/tool-lint` | **rejected** | the host-wide linter and naming suggestions are not shipped as a skill; track the narrower structural checks in the mechanism table |
| `ai/trace-triage` | **out-of-scope** | Raw agent trace parsing and behavior triage belong to host diagnostics. The checkout harness doesn't ingest sessions or prompts. |
| `apps/app-release-notes` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/app-size` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/crash-read` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/ios-a11y-check` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/ios-submit-check` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/mac-release-verify` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/sim-flow` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/sim-proof` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `apps/tauri-preflight` | **out-of-scope** | domain-specific verification pack (apps); outside Orchestra plugin scope |
| `auto/parts-fitment-check` | **out-of-scope** | domain-specific verification pack (auto); outside Orchestra plugin scope |
| `auto/vin-check` | **out-of-scope** | domain-specific verification pack (auto); outside Orchestra plugin scope |
| `commerce/catalog-check` | **out-of-scope** | domain-specific verification pack (commerce); outside Orchestra plugin scope |
| `commerce/feed-check` | **out-of-scope** | domain-specific verification pack (commerce); outside Orchestra plugin scope |
| `commerce/order-flow-test` | **out-of-scope** | domain-specific verification pack (commerce); outside Orchestra plugin scope |
| `commerce/price-tax-check` | **out-of-scope** | domain-specific verification pack (commerce); outside Orchestra plugin scope |
| `company/meeting-actions` | **out-of-scope** | domain-specific verification pack (company); outside Orchestra plugin scope |
| `company/okr-check` | **out-of-scope** | domain-specific verification pack (company); outside Orchestra plugin scope |
| `company/vendor-check` | **out-of-scope** | domain-specific verification pack (company); outside Orchestra plugin scope |
| `company/weekly-report` | **out-of-scope** | domain-specific verification pack (company); outside Orchestra plugin scope |
| `compliance/access-review` | **out-of-scope** | domain-specific verification pack (compliance); outside Orchestra plugin scope |
| `compliance/control-evidence` | **out-of-scope** | domain-specific verification pack (compliance); outside Orchestra plugin scope |
| `compliance/policy-coverage` | **out-of-scope** | domain-specific verification pack (compliance); outside Orchestra plugin scope |
| `core/debrief` | **implemented** | scripts/handoff_packet.py; tests/test_handoff_packet.py. Reports commit scope and known check gaps without reading transcripts or writing memory. |
| `core/handoff` | **implemented** | scripts/handoff_packet.py; tests/test_handoff_packet.py. Renders reported evidence, unresolved owner decisions, and a next action for an exact commit range. Evidence remains caller-reported. |
| `core/mstack` | **rejected** | 223-skill catalog and install map exceed Orchestra context scope |
| `core/remember` | **implemented** | scripts/decision_log.py; tests/test_decision_log.py. JSON rationale, links, and supersession. No Markdown lesson log, host memory search, or general content scanner. |
| `core/safe-delete` | **out-of-scope** | destructive deletion is an operator/Hermes skill, not plugin or workflow state |
| `core/scope-lock` | **rejected** | Claude-Code guard hook; Orchestra does not install edit interceptors |
| `core/skill-check` | **out-of-scope** | Hermes skill-vetting skill, not an Orchestra plugin capability |
| `core/verify` | **implemented** | scripts/verify.py; scripts/project_workflow.py; tests/test_project_workflow.py. Explicit trusted suite and checkout evidence; no discovered commands, exported output tails, or pass reuse. |
| `cpg/forecast-backtest` | **out-of-scope** | domain-specific verification pack (cpg); outside Orchestra plugin scope |
| `cpg/nutrition-label-check` | **out-of-scope** | domain-specific verification pack (cpg); outside Orchestra plugin scope |
| `cpg/planogram-check` | **out-of-scope** | domain-specific verification pack (cpg); outside Orchestra plugin scope |
| `cpg/price-pack-check` | **out-of-scope** | domain-specific verification pack (cpg); outside Orchestra plugin scope |
| `cpg/product-data-check` | **out-of-scope** | domain-specific verification pack (cpg); outside Orchestra plugin scope |
| `cpg/retail-claim-check` | **out-of-scope** | domain-specific verification pack (cpg); outside Orchestra plugin scope |
| `cpg/trade-spend-reconcile` | **out-of-scope** | domain-specific verification pack (cpg); outside Orchestra plugin scope |
| `data/chart-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/data-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/data-clean` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/data-diff` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/data-profile` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/notebook-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/number-trace` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/query-review` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/sheet-audit` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/sql-run` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `data/stat-compare` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/a11y-audit` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/brand-kit` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/design-review` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/diagram-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/token-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/ui-build` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/ui-copy` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `design/ui-match` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `dev/build` | **out-of-scope** | coding-agent build playbook; project check suite records outputs instead |
| `dev/code-map` | **out-of-scope** | coding-agent navigation playbook; not a plugin or harness capability |
| `dev/commit` | **out-of-scope** | Use the existing external mstack gate as required by the goal contract. No bundled duplicate or automatic commit in Orchestra. |
| `dev/debug` | **out-of-scope** | coding-agent debugging playbook; not a plugin capability |
| `dev/land` | **rejected** | merge/push automation is operator-gated; no push or publication authority |
| `dev/parallel` | **out-of-scope** | worktree creation, dispatch, and merge are outside this skill's Orchestra scope; advisory lane checks are dispositioned separately |
| `dev/plan` | **implemented** | scripts/phase_plan.py; tests/test_phase_plan.py. Explicit dependency and evidence planning, no Markdown plan-lint dialect, brief rewriting, or worker launch. |
| `dev/prove-test` | **implemented** | scripts/prove_test.py; tests/test_prove_test.py. Python `unittest`, one implementation file and expected assertion in isolated copies; no arbitrary runner or worktree mutation/restore. |
| `dev/release` | **implemented** | scripts/release_notes.py; tests/test_release_notes.py; scripts/verify_candidate_release.py. Local notes and candidate seal only, not a release authority or rollback-readiness checker. |
| `dev/review` | **implemented** | scripts/review_continuity.py; tests/test_review_continuity.py; scripts/verification_plan.py. Exact scope and trusted proof-floor checks are advisory, not a semantic weak-test detector or reviewer. |
| `dev/secure` | **out-of-scope** | coding-agent security review playbook; not a plugin capability |
| `edu/course-a11y-check` | **out-of-scope** | domain-specific verification pack (edu); outside Orchestra plugin scope |
| `edu/gradebook-check` | **out-of-scope** | domain-specific verification pack (edu); outside Orchestra plugin scope |
| `edu/rubric-check` | **out-of-scope** | domain-specific verification pack (edu); outside Orchestra plugin scope |
| `energy/meter-data-check` | **out-of-scope** | domain-specific verification pack (energy); outside Orchestra plugin scope |
| `energy/tariff-test` | **out-of-scope** | domain-specific verification pack (energy); outside Orchestra plugin scope |
| `esg/emissions-calc` | **out-of-scope** | domain-specific verification pack (esg); outside Orchestra plugin scope |
| `esg/esg-data-completeness` | **out-of-scope** | domain-specific verification pack (esg); outside Orchestra plugin scope |
| `evolve/goal-loop` | **out-of-scope** | Hermes `/goal` owns goal execution and stop conditions. No second sealed round ledger or check-execution loop. |
| `evolve/lesson-log` | **out-of-scope** | Skill lessons and failure-kind logging belong to the agent's skill store, not the local decision register. |
| `evolve/skill-evolve` | **out-of-scope** | skill authoring workflow; not a plugin capability |
| `evolve/skill-forge` | **out-of-scope** | skill authoring workflow; not a plugin capability |
| `finance/fx-check` | **out-of-scope** | domain-specific verification pack (finance); outside Orchestra plugin scope |
| `finance/ledger-balance` | **out-of-scope** | domain-specific verification pack (finance); outside Orchestra plugin scope |
| `finance/reconcile` | **out-of-scope** | domain-specific verification pack (finance); outside Orchestra plugin scope |
| `finance/report-tie-out` | **out-of-scope** | domain-specific verification pack (finance); outside Orchestra plugin scope |
| `finance/sanctions-screen-test` | **out-of-scope** | domain-specific verification pack (finance); outside Orchestra plugin scope |
| `food/cold-chain-check` | **out-of-scope** | domain-specific verification pack (food); outside Orchestra plugin scope |
| `food/haccp-log-check` | **out-of-scope** | domain-specific verification pack (food); outside Orchestra plugin scope |
| `growth/claim-check` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/first-screen` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/launch-site-check` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/mail-domain-check` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/page-compare` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/post-check` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/site-audit` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/store-listing-check` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/structured-data-check` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `growth/tracking-check` | **out-of-scope** | domain-specific verification pack (growth); outside Orchestra plugin scope |
| `health/code-set-check` | **out-of-scope** | domain-specific verification pack (health); outside Orchestra plugin scope |
| `health/fhir-validate` | **out-of-scope** | domain-specific verification pack (health); outside Orchestra plugin scope |
| `health/hl7-check` | **out-of-scope** | domain-specific verification pack (health); outside Orchestra plugin scope |
| `health/phi-scan` | **out-of-scope** | domain-specific verification pack (health); outside Orchestra plugin scope |
| `insurance/claim-completeness` | **out-of-scope** | domain-specific verification pack (insurance); outside Orchestra plugin scope |
| `insurance/policy-rule-check` | **out-of-scope** | domain-specific verification pack (insurance); outside Orchestra plugin scope |
| `insurance/rating-test` | **out-of-scope** | domain-specific verification pack (insurance); outside Orchestra plugin scope |
| `lean/context-audit` | **out-of-scope** | host context auditing belongs to Hermes, not the plugin helper surface |
| `lean/fanout-budget` | **out-of-scope** | generic fan-out worker budgeting; Orchestra bounds plugin admissions instead |
| `lean/mcp-trim` | **out-of-scope** | host MCP catalog trimming; not an Orchestra plugin capability |
| `lean/session-check` | **out-of-scope** | Hermes session diagnostics; not a plugin capability |
| `lean/usage-report` | **out-of-scope** | host token usage reporting; not a plugin capability |
| `legal/company-calendar` | **out-of-scope** | domain-specific verification pack (legal); outside Orchestra plugin scope |
| `legal/contract-check` | **out-of-scope** | domain-specific verification pack (legal); outside Orchestra plugin scope |
| `legal/privacy-match` | **out-of-scope** | domain-specific verification pack (legal); outside Orchestra plugin scope |
| `legal/terms-check` | **out-of-scope** | domain-specific verification pack (legal); outside Orchestra plugin scope |
| `media/captions` | **out-of-scope** | domain-specific verification pack (media); outside Orchestra plugin scope |
| `media/export-check` | **out-of-scope** | domain-specific verification pack (media); outside Orchestra plugin scope |
| `media/image-batch` | **out-of-scope** | domain-specific verification pack (media); outside Orchestra plugin scope |
| `media/podcast-edit` | **out-of-scope** | domain-specific verification pack (media); outside Orchestra plugin scope |
| `media/show-notes` | **out-of-scope** | domain-specific verification pack (media); outside Orchestra plugin scope |
| `media/transcribe` | **out-of-scope** | domain-specific verification pack (media); outside Orchestra plugin scope |
| `media/video-edit` | **out-of-scope** | domain-specific verification pack (media); outside Orchestra plugin scope |
| `mfg/bom-check` | **out-of-scope** | domain-specific verification pack (mfg); outside Orchestra plugin scope |
| `mfg/oee-report` | **out-of-scope** | domain-specific verification pack (mfg); outside Orchestra plugin scope |
| `mfg/spc-check` | **out-of-scope** | domain-specific verification pack (mfg); outside Orchestra plugin scope |
| `money/cap-table-check` | **out-of-scope** | domain-specific verification pack (money); outside Orchestra plugin scope |
| `money/investor-update-check` | **out-of-scope** | domain-specific verification pack (money); outside Orchestra plugin scope |
| `money/invoice-check` | **out-of-scope** | domain-specific verification pack (money); outside Orchestra plugin scope |
| `money/pricing-check` | **out-of-scope** | domain-specific verification pack (money); outside Orchestra plugin scope |
| `money/runway` | **out-of-scope** | domain-specific verification pack (money); outside Orchestra plugin scope |
| `money/unit-economics` | **out-of-scope** | domain-specific verification pack (money); outside Orchestra plugin scope |
| `nonprofit/donation-reconcile` | **out-of-scope** | domain-specific verification pack (nonprofit); outside Orchestra plugin scope |
| `nonprofit/grant-budget-check` | **out-of-scope** | domain-specific verification pack (nonprofit); outside Orchestra plugin scope |
| `ops/ci-check` | **out-of-scope** | repository GitHub Actions lint; not a plugin capability |
| `ops/ci-fix` | **out-of-scope** | CI log repair playbook; not a plugin capability |
| `ops/cost-watch` | **out-of-scope** | provider billing export analysis; O148 prices caller-supplied plans only |
| `ops/dep-upgrade` | **out-of-scope** | dependency upgrade workflow; not a plugin capability |
| `ops/deploy-check` | **out-of-scope** | deployment verification requires a running service |
| `ops/env-check` | **out-of-scope** | repository environment variable audit; not a plugin capability |
| `ops/log-triage` | **out-of-scope** | saved-log triage is a coding-agent workflow; Orchestra reports structured audit events |
| `ops/migration-check` | **out-of-scope** | database migration review; not a plugin capability |
| `ops/perf-check` | **implemented** | scripts/perf_probe.py; tests/test_perf_probe.py. Fixed local command timing; no named baseline store or warmup scheduler. |
| `ops/restore-test` | **out-of-scope** | backup restore test; not a plugin capability |
| `ops/rollback` | **rejected** | rollback rehearsal O82 remains a separate operator gate; no autonomous service rollback |
| `payments/card-data-scan` | **out-of-scope** | domain-specific verification pack (payments); outside Orchestra plugin scope |
| `payments/idempotency-check` | **out-of-scope** | domain-specific verification pack (payments); outside Orchestra plugin scope |
| `payments/settlement-reconcile` | **out-of-scope** | domain-specific verification pack (payments); outside Orchestra plugin scope |
| `payments/webhook-replay` | **out-of-scope** | domain-specific verification pack (payments); outside Orchestra plugin scope |
| `payroll/headcount-reconcile` | **out-of-scope** | domain-specific verification pack (payroll); outside Orchestra plugin scope |
| `payroll/leave-balance-check` | **out-of-scope** | domain-specific verification pack (payroll); outside Orchestra plugin scope |
| `payroll/payroll-check` | **out-of-scope** | domain-specific verification pack (payroll); outside Orchestra plugin scope |
| `people/interview-kit-check` | **out-of-scope** | domain-specific verification pack (people); outside Orchestra plugin scope |
| `people/job-post-check` | **out-of-scope** | domain-specific verification pack (people); outside Orchestra plugin scope |
| `people/offer-check` | **out-of-scope** | domain-specific verification pack (people); outside Orchestra plugin scope |
| `people/onboarding-check` | **out-of-scope** | domain-specific verification pack (people); outside Orchestra plugin scope |
| `pharma/audit-trail-check` | **out-of-scope** | domain-specific verification pack (pharma); outside Orchestra plugin scope |
| `pharma/batch-record-check` | **out-of-scope** | domain-specific verification pack (pharma); outside Orchestra plugin scope |
| `pharma/cdisc-check` | **out-of-scope** | domain-specific verification pack (pharma); outside Orchestra plugin scope |
| `pharma/label-claim-check` | **out-of-scope** | domain-specific verification pack (pharma); outside Orchestra plugin scope |
| `pharma/pv-case-check` | **out-of-scope** | domain-specific verification pack (pharma); outside Orchestra plugin scope |
| `pharma/stability-trend` | **out-of-scope** | domain-specific verification pack (pharma); outside Orchestra plugin scope |
| `pharma/validation-pack` | **out-of-scope** | domain-specific verification pack (pharma); outside Orchestra plugin scope |
| `product/clarify` | **out-of-scope** | product clarification interview; Hermes conversation fills this role |
| `product/compare-options` | **out-of-scope** | product option ranking; not an Orchestra plugin capability |
| `product/ideate` | **out-of-scope** | product ideation; not an Orchestra plugin capability |
| `product/nfr-budgets` | **out-of-scope** | product non-functional budget authoring; not an Orchestra plugin capability |
| `product/premortem` | **out-of-scope** | product premortem; not an Orchestra plugin capability |
| `product/research-synthesis` | **out-of-scope** | research synthesis; not an Orchestra plugin capability |
| `product/spec` | **out-of-scope** | Author project specs in the project format. The reference tracer doesn't generate, survey, or lint a general Markdown spec template. |
| `product/trace` | **implemented** | scripts/requirements_trace.py; tests/test_requirements_trace.py. File-based explicit links and reasoned exemptions; no commit scan, saved matrix, or branch waiver lifecycle. |
| `public/acr-check` | **out-of-scope** | domain-specific verification pack (public); outside Orchestra plugin scope |
| `public/reading-level` | **out-of-scope** | domain-specific verification pack (public); outside Orchestra plugin scope |
| `public/retention-check` | **out-of-scope** | domain-specific verification pack (public); outside Orchestra plugin scope |
| `publishing/metadata-id-check` | **out-of-scope** | domain-specific verification pack (publishing); outside Orchestra plugin scope |
| `publishing/rights-expiry-check` | **out-of-scope** | domain-specific verification pack (publishing); outside Orchestra plugin scope |
| `realestate/listing-check` | **out-of-scope** | domain-specific verification pack (realestate); outside Orchestra plugin scope |
| `realestate/rent-roll-check` | **out-of-scope** | domain-specific verification pack (realestate); outside Orchestra plugin scope |
| `sales/lead-list-check` | **out-of-scope** | domain-specific verification pack (sales); outside Orchestra plugin scope |
| `sales/outreach-check` | **out-of-scope** | domain-specific verification pack (sales); outside Orchestra plugin scope |
| `sales/pipeline-check` | **out-of-scope** | domain-specific verification pack (sales); outside Orchestra plugin scope |
| `sales/proposal-check` | **out-of-scope** | domain-specific verification pack (sales); outside Orchestra plugin scope |
| `supply/inventory-reconcile` | **out-of-scope** | domain-specific verification pack (supply); outside Orchestra plugin scope |
| `supply/lead-time-report` | **out-of-scope** | domain-specific verification pack (supply); outside Orchestra plugin scope |
| `supply/lot-trace` | **out-of-scope** | domain-specific verification pack (supply); outside Orchestra plugin scope |
| `supply/shipment-data-check` | **out-of-scope** | domain-specific verification pack (supply); outside Orchestra plugin scope |
| `support/feedback-themes` | **out-of-scope** | domain-specific verification pack (support); outside Orchestra plugin scope |
| `support/help-docs-check` | **out-of-scope** | domain-specific verification pack (support); outside Orchestra plugin scope |
| `support/reply-check` | **out-of-scope** | domain-specific verification pack (support); outside Orchestra plugin scope |
| `support/ticket-triage` | **out-of-scope** | domain-specific verification pack (support); outside Orchestra plugin scope |
| `telecom/cdr-reconcile` | **out-of-scope** | domain-specific verification pack (telecom); outside Orchestra plugin scope |
| `telecom/number-format-check` | **out-of-scope** | domain-specific verification pack (telecom); outside Orchestra plugin scope |
| `test/api-check` | **out-of-scope** | live API contract probe requires running service; not an offline helper |
| `test/bug-report` | **out-of-scope** | coding-agent bug report playbook; not an Orchestra surface |
| `test/flaky-triage` | **implemented** | scripts/flaky_triage.py; tests/test_flaky_triage.py. Bounded characterization; no bisection, recovery claim, or automatic retry of a required lane. |
| `test/qa-run` | **out-of-scope** | browser QA flow runner; requires external app/provider |
| `test/test-cases` | **out-of-scope** | test authoring playbook; Orchestra harness records results instead |
| `test/test-data` | **out-of-scope** | fixture-data generation; not a plugin capability |
| `test/test-gaps` | **implemented** | scripts/project_workflow.py; tests/test_project_workflow.py. Validates declared behavior-to-check coverage, not source import or test-value discovery. |
| `travel/booking-data-check` | **out-of-scope** | domain-specific verification pack (travel); outside Orchestra plugin scope |
| `travel/fare-tax-check` | **out-of-scope** | domain-specific verification pack (travel); outside Orchestra plugin scope |
| `web/cite-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/fetch-plan` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/link-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/modern-web-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/page-extract` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/page-speed` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/page-watch` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/site-check` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `web/web-research` | **out-of-scope** | coding-agent workflow/verification recipe; not an Orchestra plugin capability |
| `writing/copyedit` | **out-of-scope** | domain-specific verification pack (writing); outside Orchestra plugin scope |
| `writing/translate-check` | **out-of-scope** | domain-specific verification pack (writing); outside Orchestra plugin scope |
| `xr/webar-preview` | **out-of-scope** | domain-specific verification pack (xr); outside Orchestra plugin scope |
| `xr/webxr-verify` | **out-of-scope** | domain-specific verification pack (xr); outside Orchestra plugin scope |
| `xr/xr-comfort-review` | **out-of-scope** | domain-specific verification pack (xr); outside Orchestra plugin scope |
| `xr/xr-target` | **out-of-scope** | domain-specific verification pack (xr); outside Orchestra plugin scope |

### gstack — pinned `garrytan/gstack` `919b0d549f12725ac7c5fcc0931e1345308a1f46`

### gstack skills

| Capability | Disposition | Anchor or reason |
|---|---|---|
| `autoplan` | **out-of-scope** | multi-reviewer plan pipeline; Orchestra records workflow plans and states instead |
| `benchmark` | **out-of-scope** | Aside browser performance entries, Core Web Vitals, and served-page trends are not local command timing. |
| `benchmark-models` | **out-of-scope** | cross-model benchmarking requires provider calls |
| `browse` | **out-of-scope** | real-browser product; Orchestra ships no browser daemon |
| `browser-skills/hackernews-frontpage` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `build-check` | **implemented** | scripts/verify.py; scripts/project_workflow.py; tests/test_project_workflow.py. Explicit trusted manifests and checkout-bound evidence only; no discovered commands, automatic fixes, or ship authorization. |
| `canary` | **out-of-scope** | post-deploy monitoring requires a live service |
| `captain` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `capy/skill/gstack` | **out-of-scope** | Capy/Claude Code installation bootstrap |
| `careful` | **rejected** | destructive-command guard is a host hook; Orchestra does not install shell guards and does not claim sandboxing |
| `ci-audit` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `codex` | **out-of-scope** | external Codex CLI wrapper; no provider calls from helpers |
| `complexity-killer` | **out-of-scope** | code-simplification playbook |
| `context-restore` | **out-of-scope** | Hermes owns session resumption. No separate checkpoint selection, cross-branch restore, or transcript reconstruction. |
| `context-save` | **out-of-scope** | Hermes owns live session persistence. No second checkpoint store and no automatic capture of chat contents. |
| `design-consultation` | **out-of-scope** | design system authoring |
| `design-html` | **out-of-scope** | HTML design build |
| `design-motion` | **out-of-scope** | motion design |
| `design-review` | **out-of-scope** | visual design QA for product UIs; not an Orchestra plugin feature |
| `design-shotgun` | **out-of-scope** | design variant generation |
| `design-taste` | **out-of-scope** | visual taste skill |
| `deslop-shared-libs` | **out-of-scope** | duplicate-utility report |
| `devex-review` | **out-of-scope** | live developer-experience audit |
| `diagram` | **implemented** | Atlas requirements in `docs/goal-contract.md` and entry point in `docs/handoff.md`; the editable scene (`../evidence/Orchestra-system-map.excalidraw`) and generator (`../evidence/system-map-source/routing-atlas.py`) are sibling development artifacts, not packaged files. |
| `digital-twin` | **out-of-scope** | mock external service test harness |
| `document-generate` | **out-of-scope** | documentation generator; Orchestra documents are hand-maintained |
| `document-release` | **out-of-scope** | Integrated docs audit, changelog edits and version bumps aren't the fragment-only release-note draft. |
| `eval-plan` | **out-of-scope** | Provider experiments and paid-pilot approvals belong to a separately authorized runner. The harness consumes recorded observations. |
| `freeze` | **rejected** | session edit-scope hook is host-specific; Orchestra uses explicit paths in the commit gate |
| `gstack-upgrade` | **out-of-scope** | gstack self-upgrade command |
| `guard` | **rejected** | full host safety hook; not shipped as plugin code and would not be a security boundary |
| `health` | **out-of-scope** | weighted code-health dashboard; Orchestra runs gates instead |
| `ios-clean` | **out-of-scope** | iOS project cleanup |
| `ios-design-review` | **out-of-scope** | iOS visual review |
| `ios-fix` | **out-of-scope** | iOS bug fixing |
| `ios-qa` | **out-of-scope** | iOS device QA |
| `ios-sync` | **out-of-scope** | iOS bridge generation |
| `land-and-deploy` | **rejected** | deployment and merge authority are outside the approved boundary |
| `landing-report` | **out-of-scope** | Report about release and version slots, not the Orchestra workflow queue. |
| `learn` | **out-of-scope** | Agent memory owns persistent learnings and search. A rationale record isn't a second learnings or taste store. |
| `make-pdf` | **out-of-scope** | PDF rendering utility |
| `merge-queue` | **out-of-scope** | GitHub queue ranking; Orchestra queue is workflow-run triage |
| `modernize` | **out-of-scope** | PR rebase/modernization playbook |
| `office-hours` | **out-of-scope** | startup ideation workshop |
| `open-gstack-browser` | **out-of-scope** | bundled gstack browser launcher |
| `openclaw/skills/gstack-openclaw-ceo-review` | **out-of-scope** | OpenClaw packaging of CEO review |
| `openclaw/skills/gstack-openclaw-office-hours` | **out-of-scope** | OpenClaw packaging of office hours |
| `openclaw/skills/gstack-openclaw-retro` | **out-of-scope** | OpenClaw packaging of retro |
| `pair-agent` | **out-of-scope** | remote browser pairing |
| `plan-ceo-review` | **out-of-scope** | strategy plan review playbook |
| `plan-design-review` | **out-of-scope** | design plan review playbook |
| `plan-devex-review` | **out-of-scope** | developer-experience plan review playbook |
| `plan-eng-review` | **out-of-scope** | Interactive engineering judgment and plan-mode exit aren't dependency ordering. |
| `plan-tune` | **out-of-scope** | questionnaire tuning |
| `port` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `qa` | **out-of-scope** | live browser/app QA skill; requires host systems |
| `qa-only` | **out-of-scope** | live browser/app QA skill; requires host systems |
| `qm/sandbox/skills/gstack-plan` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `qm/sandbox/skills/gstack-review` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `retro` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `review` | **out-of-scope** | A review-scoping helper isn't a PR reviewer dispatcher, specialist checklist, or external triage service. |
| `runaway-stopper` | **out-of-scope** | Capy thread spend monitor |
| `scrape` | **out-of-scope** | browser scraping product |
| `setup-browser-cookies` | **out-of-scope** | browser cookie import |
| `setup-deploy` | **rejected** | deployment setup is outside the approved boundary |
| `setup-gbrain` | **out-of-scope** | external gbrain setup |
| `ship` | **rejected** | merge, push and PR automation are operator-gated; candidate release stays local |
| `gstack` | **out-of-scope** | gstack skill router; Orchestra has its own small skill entry |
| `skillify` | **out-of-scope** | browser scrape skill codifier |
| `spec` | **rejected** | No GitHub issue search/write workflow or model dispatch from the checkout harness. Offline reference tracing is a separate mechanism. |
| `sync-gbrain` | **out-of-scope** | external gbrain sync |
| `test-audit` | **out-of-scope** | A semantic test-value sweep and retirement plan are reviewer work, not proof of executed behavior. Local helpers validate check evidence and targeted Python regression proofs. |
| `ubicloud` | **out-of-scope** | host agent workflow/skill; not an Orchestra plugin or harness capability |
| `unfreeze` | **rejected** | paired with the host edit-scope hook; not an Orchestra capability |
| `write-skill` | **out-of-scope** | skill authoring tool |

### astack — pinned `vahaah/astack` `0e29809e22b41a9c72ff2aeda561a5b6a20a7208`

### astack skills

| Capability | Disposition | Anchor or reason |
|---|---|---|
| `architect` | **out-of-scope** | design-first coding playbook |
| `arena` | **out-of-scope** | multi-candidate provider tournament |
| `babysit-pr` | **rejected** | PR CI/review-bot fixing and merge-ready authority is operator-gated |
| `benchmark-checklist` | **implemented** | scripts/paired_probe.py; tests/test_paired_probe.py. Alternates arms and rejects a bad work marker even on exit 0. Caller supplies bottleneck and tuning notes; no profiler or tuning advice inferred from timings. |
| `code-review` | **out-of-scope** | Two-axis code review is reviewer work. Carrying exact ranges and unresolved findings isn't a standards/spec verdict. |
| `codebase-design` | **out-of-scope** | interactive module-design vocabulary; not an Orchestra plugin surface |
| `coding-guide` | **out-of-scope** | daily coding workflow playbook |
| `coding-rules` | **out-of-scope** | repo coding style rules |
| `control-cli` | **out-of-scope** | interactive CLI driver; not an Orchestra surface |
| `control-ui` | **out-of-scope** | web/Electron UI driver; not an Orchestra surface |
| `council` | **out-of-scope** | multi-model review loop until agreement |
| `deslop` | **out-of-scope** | code style cleanup playbook |
| `diagnosing-bugs` | **implemented** | scripts/base_red.py; scripts/flaky_triage.py. Bounded reproduction and attribution support only; no automatic root-cause or repair judgment. |
| `domain-modeling` | **out-of-scope** | project domain-model authoring; not an Orchestra plugin surface |
| `figure-it-out` | **out-of-scope** | Semantic workflow design and hypothesis iteration can't be replaced by an offline dependency preview. |
| `file-pr` | **rejected** | PR creation/publication requires separate operator approval |
| `full-send` | **rejected** | autonomous merge authority; outside the approved boundary |
| `full-stop` | **rejected** | merge blocking comes from brittle natural-language grants; Orchestra uses structured operator commands |
| `grilling` | **out-of-scope** | user interview skill |
| `how` | **out-of-scope** | code walkthrough skill |
| `in-your-own-words` | **out-of-scope** | conversation confirmation skill |
| `interrogate` | **out-of-scope** | multi-model adversarial review |
| `leaving-pr-comments` | **rejected** | posting GitHub comments requires publication authority |
| `mode` | **implemented** | scripts/mode_budget.py; tests/test_mode_budget.py. Read-set and worker-card words only, not a router, model grant, or enforced execution mode. |
| `modernize` | **out-of-scope** | PR modernization playbook |
| `no-comments` | **out-of-scope** | code comment policy |
| `plan` | **implemented** | scripts/phase_plan.py; tests/test_phase_plan.py. Bounded dependency graph and proof predicates. No astack Markdown parser or independent plan/session/tracker lifecycle. |
| `pr-review-hardening` | **out-of-scope** | PR reviewer launch profile, record/store, reviewer budgets and convergence rules are separate from checkout proof and native Workflow Judge consent. |
| `principles` | **out-of-scope** | engineering principle library |
| `recall` | **out-of-scope** | chat-history reconstruction; Hermes session search covers this |
| `reflect` | **out-of-scope** | skill-editing reflection |
| `setup` | **out-of-scope** | configures GitHub/Linear tracker metadata, not Orchestra policy |
| `setup-models` | **rejected** | No host-wide auto-detected role/model rules or generated setup file. Orchestra exposes direct aliases with exact provider/model/effort settings. |
| `sharpen` | **out-of-scope** | prompt/task sharpening skill |
| `show-me-your-work` | **implemented** | scripts/evidence_ledger.py; tests/test_evidence_ledger.py. Append-safe supplied ledger rows; no run-boundary transcript audit or independent reviewer. |
| `sol-loop` | **out-of-scope** | multi-round external reviewer loop with provider calls |
| `swarm` | **out-of-scope** | parallel coding-agent fan-out playbook |
| `takeover` | **rejected** | taking over another PR/thread and merging is outside boundary |
| `tdd` | **implemented** | scripts/prove_test.py; tests/test_prove_test.py. Python failure-first proof against exact baseline bytes; no automated seam detection or refactor. |
| `types` | **out-of-scope** | TypeScript/Swift style rules |
| `why` | **out-of-scope** | design rationale walkthrough |
| `write-docs` | **out-of-scope** | documentation authoring playbook; Orchestra docs are maintained directly |
| `write-ticket` | **out-of-scope** | Linear/GitHub issue authoring |

## Inventory totals

| Repo | Total | Implemented | Missing-fit | Rejected | Out-of-scope |
|---|---:|---:|---:|---:|---:|
| pstack | 63 | 10 | 0 | 4 | 49 |
| mstack | 228 | 15 | 0 | 6 | 207 |
| gstack | 75 | 2 | 0 | 8 | 65 |
| astack | 43 | 6 | 0 | 7 | 30 |

## Maintenance

When a capability is implemented or a disposition changes, update its row, recount the summary table, and update `docs/handoff.md` and the atlas anchor if behavior changed. Do not clear a missing-fit row without code, tests, docs, and fresh evidence. Do not add an upstream skill merely because it exists; reject or declare out-of-scope with a reason.

