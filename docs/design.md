# Orchestra design

## Intent

Make everyday software engineering cheaper to route and harder to declare done without proof. Keep a single Hermes Desktop control panel for active settings, route decisions, capacity and workflow evidence. Build outside the live profile; do not install, enable, or modify the incumbent plugin. Adopt workflow ideas, not upstream bundles or private configuration.

## Approaches

- Fork the live Orchestrate tree. This would preserve more controls on day one but inherit a large uncommitted diff, old compatibility assumptions and long prompt instructions.
- Replace Hermes with a separate agent launcher. This could own more execution boundaries but would duplicate the host lifecycle and fragment the desktop.
- Build a fresh plugin against the host interfaces. Preserve the functional panel and route-chain model, provide an offline migration preview, and let Hermes manage credentials, model calls, child processes and native permissions. This is the chosen path; it is not feature-for-feature parity.

## Boundaries

- Engine: strict versioned policy, explicit role chains, conservative limits, workflow state machine and SQLite audit trail. Nothing imports Hermes inside the engine. Reject unknown keys and invalid transitions; settings provide bounds and choices, not code or new privilege.
- Host adapter: stable `delegate_task` properties; live operator policy read atomically; no unlisted model fallback; no shell wrapping or raw provider credentials. Hermes owns actual execution, network and tool authorization.
- Operator panel: latest revision and concise trace metadata; changes use compare-and-set. No model tool changes policy or records a human approval. Keep provider/model IDs as labels, not URLs, and never ingest transcripts, prompts, command output or credentials into telemetry.
- Proof: model reports may suggest work, never become completion evidence on their own. Mark externally recorded evidence as such. Artifacts and revisions bind workflow decisions; release readiness does not commit, push, deploy, or merge. A real production boundary requires host/OS controls and repository protections, not a plugin hook.
- Context: one opt-in entry skill, one workflow tool, fixed-size delegation extension, no per-turn prompt injection, no custom compressor, and no bulk import of skill packs.

## Release evidence

Verify with red/green domain checks, independent source review and an isolated real Hermes package/host smoke test. Check the committed distribution before publishing. Keep provider calls and first-time enablement for the supervised session.
