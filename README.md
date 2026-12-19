# Orchestra

Orchestra is a Hermes Agent plugin for routing software-engineering work and tracking what was verified. Use its Desktop panel to edit live policy, inspect route decisions and see where a workflow stopped. Use one opt-in skill to select a playbook; private prompts and transcripts stay out of its audit trail.

**Status:** 0.1.0 release candidate for supervised Hermes activation. It starts with no model aliases and routing off. It does not change the active Hermes backend or install other skills or tools.

| Capability | What Orchestra does |
|---|---|
| Model routing | Evaluates explicit role chains by availability setting, declared capabilities and rolling admission limits. Never inherits an unlisted model fallback. |
| Desktop control | Shows effective policy revision, route reasons, counters and workflow evidence. Rejects a stale settings save rather than overwriting another editor. |
| Workflow proof | Tracks requirements and results against a specific artifact. Separates the agent's actions from operator attestations and release-readiness approval. |
| Small prompt surface | Adds one skill index entry, one tool and four delegation parameters. No per-turn policy dump, model roster, transcript ingestion or additional runtime service. |
| Migration | Produces a reviewable draft from an explicit Orchestrate config input without installing or changing anything. |

## Verify a checkout without installing

Use Python 3.11+ and Node.js 22.15+ (or newer; the test harness uses `node:module` `registerHooks`).

```sh
python -B -m unittest discover -s tests -v
node --test tests/desktop.test.mjs
```

The host smoke test is opt-in and requires Hermes's dependencies. See [verify the host contract](docs/operator.md#verify-the-host-contract). The stock suite does not invoke a model endpoint.

## Read next

- [Operator guide](docs/operator.md): supervised activation, policy settings, rollback and evidence.
- [Control plane](docs/control-plane.md): inputs, decisions, outputs, and enforcement limits.
- [Context checkpoints](docs/context-checkpoints.md): source synthesis and integration relationships.
- [Ingestion checkpoints](docs/ingestion/README.md): per-source notes on pstack, mstack, gstack, astack, Orchestrate and their relationships.
- [Prior art](docs/prior-art.md): pstack, mstack, gstack, astack, and Orchestrate, plus the lessons adopted and rejected from the pinned review.
- [Third-party notices](THIRD_PARTY_NOTICES.md): source commits and licenses; no upstream bundles are shipped.

Orchestra does not sandbox a process, intercept arbitrary Git actions, or verify that a human's attestation is true. Keep sensitive actions behind Hermes and repository permissions. [MIT license](LICENSE).
