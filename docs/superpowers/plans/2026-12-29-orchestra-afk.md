# Orchestra away mode implementation plan

> **For agentic workers:** Use superpowers:executing-plans or superpowers:subagent-driven-development. Keep evidence from the isolated host separate from release proof.

**Goal:** Let the parent defer questions and continue already-authorized work, then return the queue in the owning chat at completion or a hard blocker.

**Architecture:** Add a session-keyed away row and a bounded, de-duplicated queue to the existing session-controls SQLite file. The existing slash command turns the mode on, checks status, and drains it manually. The workflow action records items and closes a reported completion or blocker without granting authority. The existing pre-tool hook captures valid native `clarify` requests before UI dispatch.

**Spec:** Operator's `/orchestra afk` command and away-mode contract, recorded in `evidence/session-controls-audit/operator-command-afk-residency-intake.md` in the enclosing project.

## Constraints and review focus

- No standalone command, prompt-history writes, dashboard inbox, imported credentials, live profile changes, or autonomous rescheduling. The model owns deciding when no authorized work remains.
- Do not make `/orchestra` dispatch mid-turn while it also owns interactive `plan review`. Applying the command to an already-running turn remains unsupported until the host can dispatch by subcommand.
- Neither the workflow action nor the clarify guard grants approval, answers prompts, or bypasses terminal, plan, disclosure or Judge boundaries. A workflow action cannot activate away mode.
- Keep active and overlapping sessions isolated; reject missing host sessions. Validate all inputs before an atomic queue append, and return a bounded queue only on a legitimate finish or explicit off.
- Keep the loaded skill and pinned schema/request budgets unchanged. Commit and exact-candidate packaging require separate gates.

## Steps

- [ ] In `tests/test_afk.py`, exercise the real slash handler and workflow tool: activation, status, no-run completion, blocked with queued work, deduplication, manual off without replay, master-off dormancy, invalid text, isolation and persistence. Run the failing tests before adding the sidecar implementation.
- [ ] Implement `engine/afk.py` over `SessionControls.transaction`; add `/orchestra afk [status|off]` and workflow `action=afk`. Use omitted `artifact_text` for status, `defer: TEXT` to record, and `complete` or `blocked` to close. Keep the queue accessible only to its owning chat.
- [ ] Test native `clarify` capture through actual host pre-tool dispatch in both isolation modes. It must return non-answering block text, preserve choices, and leave terminal and standalone approval paths unchanged. Compose it in the existing hook, without changing worker admission paths.
- [ ] Add concise workflow guidance and operator help, then run the added tests, strict portable verification, both host registration smokes, and the pinned context-budget lane. Record limitations and gate the final combined candidate separately.
