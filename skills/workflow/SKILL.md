---
name: workflow
description: Use for evidence-led software work with Orchestra.
---

# Orchestra workflow

Use `orchestra_workflow` with `catalog` on demand. Choose the smallest matching workflow. Record an artifact fingerprint before asking an operator to attest a check. When the artifact changes, revise the run and gather fresh evidence. A model's report is not an attestation.

Delegate only work with a clear deliverable: goal, scope, needed context and observable acceptance. Use disjoint ownership for parallel edits; a reviewer does not own the implementation. Pick roles by task, not by a memorized model name. Put exact source locations in child results instead of pasting full files into the parent. For native images set `vision_required: true`.

A check can pass, fail, be unverified or be blocked. Describe what ran and what remains unverified. `ready` is a workflow state, not authorization for a commit, push, deployment or merge. Do not record the operator's attestation or approval on their behalf.
