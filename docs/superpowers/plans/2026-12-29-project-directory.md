# Projects directory implementation plan

**Goal:** Configure a profile-local projects root and create a named, approved project with its own `AGENTS.md` before dispatch.

**Architecture:** `engine/projects.py` validates host paths, reads/saves the projects setting in the profile-local controls database without altering routing policy, and creates the initial context without overwriting. `engine/major_plan.py` stores a separate one-to-one scaffold record, pins the absolute path to a reviewed plan version, and gates dispatch until the context is checked. `dashboard/plugin_api.py` exposes an authenticated GET/PUT for the setting; the Setup and Settings field uses that contract with readback.

**Spec:** SC1 in `evidence/session-controls-audit/requirements.md` and the approved successor direction in `successor-design.md`.

- [ ] RED the host directory and workflow tests: default/read-only state, invalid paths, only approved current version can create, preserved files and precedence, stable path across settings changes, no cwd/Git mutation.
- [ ] Implement `ProjectsDirectory.read/save/destination` and `scaffold(directory)`. Permit one local, portable project folder name; refuse symlinks/junctions and non-directory parents, and do not create the root on save.
- [ ] Expose authenticated `GET/PUT /projects` using `{projects_directory}` independently of the policy revision. Verify the actual router and rejected writes.
- [ ] Add optional `project_name` to `plan_draft` and `plan_scaffold` with only `plan_version`. Review and display the pinned directory; dispatch stays held until a successful scaffold. No approval change for existing repos without a scaffold.
- [ ] Verify Setup and Settings with real React, host-side persistence and two separate isolation modes, context budget, documentation and atlas anchors. Keep all checks in fixtures; no production install or activation.
