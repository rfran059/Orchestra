# Let the main model choose a model alias

In **Settings → Model aliases**, give each routable alias a short description and whole-number **IQ** (the policy's `intelligence` value) and **Speed** values. The ratings are not percentages or scores out of 100. The compact **Context** value shows at most three significant figures; **Vision** is editable only if upstream capability is unknown. The grey **Effort** button cycles only through the model's declared levels, with no Default option. Click the green enabled or dark disabled **Status** button to toggle the alias. A legacy held alias displays as disabled and becomes configured when enabled.

Committed alias edits auto-save. Check the displayed saved revision and expand **Open saved revisions** in **Saved policy changes** to see the audit. Use **Save policy** for other Settings drafts.

When Orchestra is the active delegation backend, Hermes shows the main model a single `alias` choice in `delegate_task.tasks[]`. Each alias line in that parameter description reads:

`name · intelligence N · speed N: description`

The main model compares those descriptions and numbers with the task just as an agent compares a skill description with a request, and sends the chosen alias. Disabled aliases and aliases with `availability: manual` are omitted. No fallback is tried for a model-chosen alias: an unknown, disabled, held, or over-limit alias is refused, and its admission is not charged. If the model omits `alias` and names no role, no route is admitted unless the policy still has a legacy role chain for the default role.

Legacy policies may keep `agent_role` chains and operator-authored `route_pin` tasks; Orchestra still accepts them when both role and alias are present. Role chains are optional compatibility data and are not shown as an assignment table. `tools.vision_required` still must be set explicitly under host isolation when a task carries images.

If the model chooses an alias that is refused, have it choose another listed alias and delegate again; nothing retries or escalates automatically. Operator preview and batch-rehearsal HTTP endpoints remain for compatibility automation but are not rendered in Settings.
