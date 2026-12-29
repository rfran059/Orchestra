# Choose the controls for a piece of work

Use this decision tree before you implement or delegate. Agree on the target, acceptance criteria, and authorized checkout or worktree in the session brief. Select that directory in the workspace. Evaluate the three controls independently; none changes routing policy or gives permission to release.

| Ask | If yes | If no |
| --- | --- | --- |
| Is this project work beyond a quick, well-defined edit? | Consult the applicable `AGENTS.md` for durable repository guidance. Create or update it only to capture standing conventions, such as test commands and safety boundaries. | Follow existing repository guidance. Don't create an `AGENTS.md` just for the edit. |
| Did the user ask for a goal, or does this need repeated iteration? | Use native Hermes `/goal` with the outcome, acceptance evidence, authorized scope, and stop conditions. Reuse a matching active goal; don't replace an unrelated one. | Work from the session brief without starting a new goal. |
| Does this session have three or more distinct, meaningful steps? | Put them in the native Hermes task list. Close each after verification and keep blocked steps visible. | The task list is optional. Verify the work either way. |

`AGENTS.md` applies across sessions. Keep session targets, goals, assigned project directories, and progress out of it. Use a goal to keep iterating, not to bypass an operator decision. Pause for missing authority, a hard blocker, cancellation, or a required manual check. If the surface cannot set a goal, provide the exact `/goal` contract for the operator to enter instead of claiming it is active or substituting a scheduler.

## Ask Orchestra for a decision

Call the existing `orchestra_workflow` tool with `action: "work_setup"` and a `signals` array. Include only applicable values:

- `project`: This is project work.
- `quick`: The project target is quick, easy, and well-defined. Include `project` too.
- `iterate`: Repeated iteration is needed to reach the acceptance criteria.
- `goal`: The user requested a goal.
- `multi_step`: Legacy advisory signal; pass `steps` explicitly to apply the three-step rule.

For example, plan a multi-step repo change that needs repeated implementation and verification:

```json
{"action":"work_setup","signals":["project","iterate","multi_step"]}
```

Expected response:

```json
{
  "ok": true,
  "advisory": true,
  "agents_md": true,
  "agents_md_scope": "durable_repository_guidance_only",
  "goal": true,
  "task_list": true
}
```

`agents_md` recommends consulting standing repository guidance, not writing a session brief into it. `work_setup` does not open project files or assign directories. In an active chat, `project` without `quick` opens a session-local major-plan hold without changing the profile's routing policy.

Pass `steps` as a list of meaningful step names. For three or more, read the
owning chat's native `todo_list`, merge the returned payload while preserving
existing statuses, then read it back. `work_setup` does not write the list.
Calls without `steps` keep their original `multi_step` recommendation.

For an explicit or iterative goal, include `goal_text` with the outcome,
acceptance evidence, scope, and stop rules. In major work, include the exact
goal text in the plan and repeat `work_setup` after approval. With the native
goal overlay, the owning Hermes host creates or reuses the goal and reads it
back without starting another turn. If the host lacks this capability, run
the returned `/goal` command in the owning chat after approval. Resolve any
unrelated active or paused goal before retrying; Orchestra preserves it.

## Set up a new project directory

Set **Projects directory** in Orchestra Setup or Settings. This is an absolute path on the Hermes host (default: `~/hermes workspace/projects`); saving it does not create the directory, change routing policy, or move a chat. It applies to newly drafted projects. The chosen root's parent must already exist; linked directories are refused rather than redirected.

For a new large project, include a single `project_name` folder name in `plan_draft`. The exact absolute destination is pinned to that plan version and shown in chat. After review and chat approval, call `plan_scaffold` with that version. It creates the folder and a missing `AGENTS.md` without moving the chat or initializing Git. It reports existing higher-priority context rather than replacing it. Read the applicable instructions explicitly before delegation; the current prompt does not automatically reload. Existing repositories use their own applicable context without a scaffold. Small work does not create one.

## Work from idea to handoff

1. Agree on the problem, alternatives, allowed scope, evidence of success, and who can approve. Apply the decision tree.
2. For major work, draft the task list, resolve material design questions in chat, then freeze the plan. With gates on, get a Workflow Judge pass first. With gates off, skip every Workflow Judge review. Present the exact plan for `/orchestra plan approve VERSION`; only then start implementation or delegate. A material revision requires approval of the new version. See [operator commands](operator.md#approve-a-major-project-in-chat).
3. In every delegation batch, name at least one concrete task owned by the parent in the task list. The parent does it while workers tackle disjoint work. For example, the parent builds a regression fixture while workers fix independent components. Waiting for replies, forwarding messages and post-join synthesis don't count. If there's no useful task to run alongside a worker, do the work locally instead of handing off the whole job. This rule still applies with Judge gates off. Orchestra's routing policy decides worker admission; verify child reports and bind checks to the exact candidate.
4. When manual acceptance is required, give the operator the exact candidate, evidence, and scoped worksheet. Wait for their result; don't attest for them. Return failures to implementation, and mark missing evidence unverified.
5. Hand off the exact artifact, verified results, open issues, and rollback. Record approval and archive where the selected workflow requires it. `ready` doesn't authorize installation, activation, or publication.

Use the [project handoff](handoff.md) to align the native goal and task list with the editable system map. Update the map and source index when this decision tree, routing, or acceptance changes. Connect new steps to the end-to-end flow; label arrows with the condition or payload and preserve revise, wait, and stop paths.