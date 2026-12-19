# Working on Orchestra

Run `python -B -m unittest discover -s tests -v` and `node --test tests/desktop.test.mjs`. Use the host smoke procedure before changing registration, authorization, or route resolution. Do not test in a live Hermes profile.

- `engine/`: policy, audit transactions, workflow rules and Hermes adapters.
- `dashboard/`, `desktop/`: authenticated backend and the native panel. Both read the same store as delegation; keep their response contract explicit.
- `skills/workflow/`: one short entry skill. Do not add always-loaded playbooks or provider catalogs.
- `docs/context-checkpoints.md`: record trust assumptions, input provenance, and how changes interact. Keep raw prompts and private config out of the repository.

Do not create silent fallback routes, present model reports as verified evidence, or claim a Hermes hook is a sandbox. The operator supplies route IDs, owns policy changes, and attests checks against exact artifacts. Never install or enable from development tests in an operator's live profile.
