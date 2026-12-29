# Committed scope in the review worksheet

> Verify the command against a real disposable Git history before and after implementation.

**Goal:** Show a reviewer's complete change inventory even after the author commits the work. The report still does not approve a change.

**Approach:** Extend `review` rather than add another command. Keep the existing worksheet without `--base`; with an explicit local ancestor commit, show its net metadata delta to the observed HEAD separately from uncommitted changes. Do not infer a base branch, fetch, or include file contents. This applies gstack's base-anchored review and pstack's scoped inspection while using mstack-style explicit incomplete results and astack's authority separation. No Hermes runtime changes.

## Steps

- [x] In `tests/test_project_workflow.py`, commit one addition and one deletion after a known base. Make an unstaged edit and an untracked file. Assert `review --base` emits each in the right section, pins both commits, preserves the index, and still returns the old schema when the option is omitted. Test a missing, abbreviated and non-ancestor base; the JSON must preserve the other sections and exit 2.
- [x] In `scripts/project_workflow.py`, add the opt-in `--base COMMIT` section. Compare local immutable commit IDs without replacement objects or external diff drivers. Use the existing 100-row presentation limit with exact counts; represent moves as delete/add so output doesn't depend on rename detection. Keep `scope`, `checks`, and `open_decisions` unaltered.
- [x] Add the command to `docs/harness.md`. Run `python -B -m unittest discover -s tests -p test_project_workflow.py` and exercise the command from Orchestra's own checkout. No install, live profile change, or publication.
