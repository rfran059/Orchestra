# Delegation and orchestration: decisions for Orchestra

Read this on demand. It informs routing and verification work; it is not part of the agent prompt or a grant to delegate.

| Pattern and source | Orchestra decision | Proof or next check |
|---|---|---|
| Anthropic distinguishes fixed workflows with programmatic gates from agents that choose their own process.[1] | Keep role eligibility, caps, evidence freshness, and approval in code. The model proposes assignments and summarizes results; it does not grant policy exceptions. | Verify direct work and delegated work use the same evidence/approval transitions. Do not insert a model judge ahead of a deterministic check. |
| Anthropic reports gains for parallel research whose subtasks can run independently, and uses tracing of decision structure separate from conversation contents.[2] | Choose direct work when tasks share a writable artifact or require frequent coordination. For independent work, delegate concerns rather than entire conversations. Keep route metrics separate from prompts and child text. | Later compare the same accepted output and artifact across direct, serial, and parallel paths; include parent synthesis and retries. Do not apply Anthropic's research speed results to coding or Orchestra. |
| OpenAI's manager pattern retains the conversation; peer handoff transfers control. Its handoff filter can remove structured tool items but cannot redact copies embedded in ordinary messages.[6][7] | Keep Orchestra in manager mode. A brief carries a goal, necessary context and an acceptance check. Prefer artifact references over copied logs; filtered history is not an authorization or privacy boundary. | An opt-in brief preflight can show what the child would receive without printing bodies. Only consider it if it catches excess context before dispatch and adds no eager tool schema. |
| AWS notes a timeout is not evidence that side effects did not happen; Temporal describes stable per-operation keys across retries.[3][5] | Recover an ambiguous bound-start commit by reading the existing receipt, never mint a new start or hand off to another provider. Keep existing receipt/replay behavior unchanged. | `test_bound_start_commit.py` and the IPC lost-grant fixture prove one debit and no extra start. Application work is not thereby exactly-once. |
| Google SRE distinguishes overload from capacity and recommends cancellation propagation so doomed work does not occupy resources.[4] | Record policy invalidation at the point where only the writer can decide. Do not introduce an Orchestra retry, health probe, or circuit breaker on the hot path; the transport and host own deadlines. | O108: save wins between proposal and commit → current revision refusal in Timeline, no receipt, no debit and no child. A readback of an existing receipt still does not grant a new start. |
| Anthropic distinguishes graders that read the actual resulting application/filesystem state from surface appearances. Microsoft distinguishes workflow patterns and describes gating sensitive calls rather than everything.[8][9] | Keep mechanical evidence and the owner's authorization separate. Preserve scoped human gates for install, routing activation, live commands, and release. An article, simulation, or agent summary cannot pass a native acceptance check. | Record skip and not-verified states distinctly. Promotion still requires the exact candidate and a separate supervised Desktop result. |

## Next decisions

1. **Configuration regression scenarios.** OPA puts tests alongside policy; Envoy's route-check configuration separates a case name, inputs, and expected route attributes.[10][11] Orchestra's [offline route check](harness.md#check-route-expectations-offline) takes the same shape, reusing the existing preview engine. An expected refusal passes; drift produces a batch-and-row mismatch. It cannot change saved policy, consume live capacity, or call a provider. Terraform's test runner can execute apply operations; that is not Orchestra's rehearsal model.[13]
2. **Brief preflight and result references.** The [local brief preflight](harness.md#measure-a-brief-before-delegation) uses Orchestra's admission parser to show the required context reserve without echoing task text or dispatching. Keep any future result envelope explicit: it must refuse missing or stale artifacts and add no eager catalog or schema. Do not add peer agents or forward sessions by default.
3. **Admission-to-outcome reporting.** Keep unknown separate from failed/succeeded. Use only support that the host can attest; do not infer child outcomes or provider requests from admission records. Prioritize native acceptance before expanding this surface.
4. **Performance evaluation later.** When authorized, freeze tasks and checks; compare verified result rate, elapsed distribution, actual usage and billable cost separately. Provider ratings today remain operator declarations. No model speed, quality or cost benchmark ran for this work.

Anthropic's long-running harness separates environment initialization from incremental work and leaves artifacts for the next session.[12] Orchestra keeps setup and the handoff separate: resume from the exact checkout and its proof, not from a larger prompt.

## Sources

[1] https://www.anthropic.com/research/building-effective-agents
[2] https://www.anthropic.com/engineering/multi-agent-research-system
[3] https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter
[4] https://sre.google/sre-book/addressing-cascading-failures
[5] https://docs.temporal.io/activity-definition
[6] https://openai.github.io/openai-agents-python/agents
[7] https://openai.github.io/openai-agents-python/handoffs
[8] https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
[9] https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/ai-agent-design-patterns
[10] https://www.openpolicyagent.org/docs/policy-testing
[11] https://www.envoyproxy.io/docs/envoy/latest/configuration/operations/tools/router_check
[12] https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
[13] https://developer.hashicorp.com/terraform/cli/commands/test
