# Session-first workflow

Use the active Hermes chat for routine work. Start the run, submit its exact artifact, and report the result in the same session. A successful run stays visible in Orchestra, but does not wait for a dashboard approval.

| Action or record | What it means |
| --- | --- |
| `complete` | The owning session reports completion. Pending checks stay unverified; failed or blocked checks and an unsatisfied required judge block completion. This does not approve the artifact or a release. |
| `judge` | The owning session requests an independent review for the exact artifact and policy revision. The host asks before disclosing the artifact and check statuses to the named candidate routes. If the host cannot ask or the user does not accept, no judge request is sent. |
| `ready` / `approve` | The separate owner-authorized readiness path. Existing records stay readable. Approval does not transfer to a new artifact or authorize unrelated action. |

The agent cannot choose its actor or pass a consent flag. The active-session prompt authorizes disclosure for that request only; it does not record owner approval. If review returns rework or stop, follow that verdict in chat instead of retrying on another judge. The dashboard provides evidence and retains the separate owner controls for compatibility. It is not a second screen to click through for ordinary work.

In Hermes Desktop, the host can show this prompt as **Approval needed** with **Reject** and **Run**. Read the prompt body for the exact artifact digest, the contents and check statuses it would send, and the ordered provider/model destinations. **Run** authorizes that single disclosure request, not the workflow or a release. If you cannot confirm the scope or destination, select **Reject** or leave the request unanswered. A rejected or unanswered request must not produce a judge verdict.

Implementation anchors: [`engine/integration.py`](../engine/integration.py) for tool entry points, [`engine/workflow_store.py`](../engine/workflow_store.py) for ownership and revision checks, [`engine/workflow.py`](../engine/workflow.py) for transitions, and [`engine/review_host.py`](../engine/review_host.py) for the Hermes disclosure prompt and wire binding. See the [operator guide](operator.md) for first use and the [completion criteria](goal-contract.md) for native Desktop proof requirements.
