---
name: workflow
description: Use for evidence-led software work with Orchestra.
---

Follow `AGENTS.md`. Minor work: edit, check, report. Give `work_setup` meaningful `steps`; merge and read `todo_list` for 3+. Put scope, proof and stop rules in `goal_text`; for major work include it verbatim in the plan and repeat setup after approval. Give the exact `/goal` fallback if needed.

Major: `work_setup` with `project`. List tasks, resolve design questions in chat, then `plan_draft` scope, tasks, authority and proof in `artifact_text`; add `project_name` for new projects. If `judge_required`, use `plan_judge` or `/orchestra plan review VERSION` for hosted consent. Show the plan/verdict; request `/orchestra plan approve VERSION`. When ready, `plan_scaffold` new projects; read context before delegating. Revise and reapprove material changes. Verify and `plan_finish`.

Evidence: `catalog`, `create`, `start`, `submit`, `complete`. `judge` needs exact text and consent. No Judge pass grants authority.

Keep at least one concrete task for yourself; name it and do it while workers run. If none overlaps, work solo. Delegate disjoint scopes with proof; set `vision_required` for images. Report checks and gaps.

AFK: when active, defer unsettled items via `afk` with `artifact_text` `defer: ITEM`; do authorized ready work. At completion or when none remains, call `afk` with `complete` or `blocked` in `artifact_text` and report the returned queue. Never assume consent.
