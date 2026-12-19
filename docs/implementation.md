# Orchestra implementation plan

> **For agentic workers:** Use superpowers:executing-plans and test-driven development. Verify each slice before integration.

**Goal:** Build a standalone, reviewable Hermes orchestration plugin with a live operator panel.

**Architecture:** Pure Python engine and transactional profile-scoped storage; thin Hermes delegation, tool, observer, and operator HTTP adapters; a single Desktop ESM module.
**Tech stack:** Python standard library, Hermes PluginContext and FastAPI supplied by the host, Node built-in test runner.
**Spec:** [Orchestra design](design.md).

## Global constraints

- Never install or enable Orchestra in the active profile; never edit the existing Orchestrate workspace.
- Hard invariants are in executable code. Route names and numbers are settings, not implicit defaults or fallback privileges.
- One versioned shared state for REST/agent/CLI reads; only trusted operator surfaces write policy or attest evidence. Retain bounded metadata, not inputs.
- Include a no-write migration and publish only the clean new tree to `rfran059/Orchestra`.

## Review focus

- Concurrent operators cannot overwrite changes from a stale revision; concurrent workers cannot double-book a cap.
- Provider resolution or exhausted eligible routes must not fall through to an unconfigured billable model.
- A submission, malformed outcome or old artifact must never be treated as evidence of a successful release.
- Dashboard direct file loading must reach the same profile-scoped state across processes.
- Events or model identifiers must not inject markup or reread raw conversation contents.

## Slices

1. `engine/policy.py`, `engine/state.py`, `tests/test_engine.py`: validate policy atomically, persist audit, select and account eligible routes. Test malformed values, limit/refusal behavior, process races and stale policy writes first.
2. `engine/workflow.py`, `tests/test_workflow.py`: lock check requirements, separate reports from trusted records, invalidate previous evidence on artifact change. Prove each state boundary.
3. `__init__.py`, `engine/host.py`, `dashboard/plugin_api.py`, `desktop/plugin.js`: wire one skill/tool, live policy/control panel and host routing. Verify registration, direct router load, REST revision handling, real host route forwarding and desktop behavior.
4. `scripts/migrate_orchestrate.py`, operator docs and CI: read-only migration, no secrets or runtime state; check stock Python and Node paths. Verify a clean Git archive, then publish and read back remote head and CI.
