# Orchestra

**Model-aware subagent routing and optional workflow gates for Hermes Agent.** Route a small task to a suited model, or run a larger change through planning, review, and verification in the same chat. Edit routing policy in Hermes Desktop; make approval decisions in the owning chat.

[![Orchestra architecture: independent chat controls, model routing, and workflow evidence](docs/architecture.svg)](docs/architecture.svg)

[Full system map](docs/orchestra-system-map.md) · [Editable Excalidraw download](docs/orchestra-system-map.excalidraw.zip)

## Start in the right mode

These are chat settings, not plugin installation or backend activation settings. On a compatible Hermes profile with Orchestra selected as the delegation backend, a fresh chat starts in **routing-only** mode.

| Switch | Default | What it controls |
| --- | --- | --- |
| `/orchestra on\|off` | **Off** | Structured work: plans, project setup, workflow evidence, and away mode. Turning this off does not turn routing off. |
| `/orchestra routing on\|off` | **On** | New subagent dispatch and continuation. Off pauses delegation in this chat without stopping running workers or switching backends. |
| `/orchestra gates on\|off` | **On** | Workflow Judge reviews. Off skips those reviews, not required checks, explicit consent, or owner approval. It has no effect on routing-only tasks without an active workflow. |

Use `/orchestra status` to see all three settings. For structured work without subagents, run `/orchestra routing off`, then `/orchestra on`. For routing-only work, leave the workflow off: the parent still uses the same alias table and admission rules, but no new plan or Judge review is required. A plan already awaiting approval still blocks delegation.

## What it includes

- **Bounded routing.** Pick a configured alias by fit, context, vision, or reasoning effort. Enforce worker, request, and provider capacity without silently falling back from a chosen alias. Compatible hosts can enforce provider readiness and distinct-model limits, including for single-model local providers.
- **Scoped workers.** On compatible hosts, assignments default to text-only workers. Explicit modes add public-web research or read-only access to an approved project. Active workers can trigger a 15-minute progress check in the owning chat.
- **Project workflow.** For major work, draft tasks and settle design questions before reviewing the exact plan and asking for in-chat approval. Use Hermes' native task list and goal when appropriate; scaffold new projects only after approval. `/orchestra afk` defers nonblocking questions without granting consent.
- **Desktop and evidence.** Edit model aliases, limits, Judge bindings, and the Projects directory. Use Overview and Timeline to inspect route decisions, worker outcomes, and saved workflow evidence. Verification and approvals are bound to the relevant artifact or plan revision; audit history is not a transcript archive.
- **Local engineering harness.** Preview routes, migrate an explicit legacy config into a reviewable draft, or run checkout-only playbooks for scope, checks, review, evaluations, and handoff. Previews do not dispatch work.

## Install or verify

This is a development checkout. Start with the [host compatibility checks](docs/operator.md#verify-the-host-contract) and [supervised setup guide](docs/operator.md#activate-only-after-the-operator-approves). Stock Hermes can register supported surfaces, but guarded session routing, worker permissions, supervision, and the native goal bridge need the corresponding host capabilities. Orchestra ships with an empty alias table; configure your own providers and aliases in your Hermes profile. Keep profile settings, exports, and trial data out of the repository.

To test without installing, follow [Start from a fresh checkout](docs/harness.md#start-from-a-fresh-checkout). The [pinned host lane](docs/harness.md#run-the-pinned-host-lane-by-itself) uses isolated fixtures rather than live credentials or model endpoints. See the [operator guide](docs/operator.md) for controls and rollback, and the [control plane](docs/control-plane.md) for enforcement boundaries. Orchestra does not replace a process sandbox or repository permissions.

[Four-stack command, tool, and skill audit](docs/command-skill-audit.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
