# Prior art and adoption

Orchestra implements original code and wording. It does not bundle any third-party skill, script, hook, automation, or policy. The catalog credits the design sources rather than implying compatibility or preserving their defaults.

| Source | Adopt | Deliberately leave out |
|---|---|---|
| [pstack](https://github.com/cursor/plugins/tree/main/pstack) | One entry skill; pick the right playbook; isolate independent work and make briefs testable | Always-on instructions, a large catalog, hardcoded models, autonomous PR landing |
| [mstack](https://github.com/manjunani/mstack) | Separate passing, failing, missing and blocked proof; encode the result instead of relying on prose | Wholesale packs, self-editing skills, shell-pattern guard as a security claim |
| [gstack](https://github.com/garrytan/gstack) | One lean path by default; use expensive review where evidence supports it; show what was actually checked | Fixed multi-agent fan-out, architecture based on one model's benchmark, automated ship/deploy |
| [astack](https://github.com/vahaah/astack) | Separate actor permissions and bind check/readiness records to a specific artifact and revision | Blanket formal-model requirements, merge scripting, native-host command policing |
| [Orchestrate](https://github.com/rfran059/orchestrames) | Live panel, role chains, capability-aware routing, explicit refusal, route audit and budget visibility | Unverified working tree, provider-specific defaults, transcript ingestion, release decisions based on advisory shell interception |

Reference heads observed during research: [pstack `37a77f7`](https://github.com/cursor/plugins/tree/37a77f767cd0a409a746e00bff005f6a9166d218/pstack), [mstack `f1a6903`](https://github.com/manjunani/mstack/tree/f1a6903eb63b893ad739ad0e06b2a267e293368e), [gstack `919b0d5`](https://github.com/garrytan/gstack/tree/919b0d549f12725ac7c5fcc0931e1345308a1f46), and [astack `0e29809`](https://github.com/vahaah/astack/tree/0e29809e22b41a9c72ff2aeda561a5b6a20a7208). These identify inspection sources, not runtime dependencies.

The differentiation matters: model guidance is not an authorization check; an admission is not a provider request; an operator attestation is not a CI event; a green check does not by itself merge a branch. See [control plane](control-plane.md) for concrete boundaries.

## What the 2026-12-19 read-only review added

- Adopt the evidence shape before the feature list: four outcomes (`pass`, `fail`, `not_verified`, `blocked`), stale evidence after an artifact or policy change, a non-author verifier, and no imported report counted as local proof. Orchestra implements these in `workflow.py`/`workflow_store.py`; only the operator or trusted host records `pass`/`fail`, and only the operator approves.
- Prefer structured authority over prose parsing: approvals and reports are bound to a digest and revision; no "full send" phrase grants anything. Orchestra's tool never accepts an actor or operator attestation; the local operator CLI is the trusted surface. Side-effect actions still require Hermes and repository protections outside this plugin.
- Escalation must be earned and bounded. The inspected gstack commit documents caps that its runtime did not enforce, so Orchestra does not copy runtime-less caps: it has no automatic model escalation, no council loop, and no network probe in selection. Its only bounds are enforced admission caps and operator-declared capabilities.
- A thin router beats a catalog: one skill entry, one small workflow tool, four delegation parameters, and no bundled packs. The remaining catalog ideas are deliberately out of scope until measured use justifies them.
