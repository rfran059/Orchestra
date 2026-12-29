# Local coding calibration protocol

The first local pilot used short reasoning questions and seldom produced the requested two-child split. This calibration uses executable SQL deliverables: two independent read models over the same synthetic inventory ledger. A worker can implement and reason about either query without seeing the other. One calibration is a sanity check for the method, not evidence that delegation generally wins.

## Arms and budgets

- Use one warmed, isolated Basalt model and the same sampling settings, brief, output format, and parent runtime limits. Run in fresh Hermes homes. A model must never see grading rows, canaries, another arm's output, or the role of its opaque grading ID.
- Solo returns both queries without tools. Orchestra exposes only joined `delegate_task`. Ask for one dispatch containing two tasks: one per named query, each with a distinct configured role, an explicit permitted alias, the relevant contract, and no tools. The parent returns both queries. No retry to manufacture adherence. Set `delegation.max_iterations` in the disposable config; a tool-call argument is not a worker budget.
- Use four turns in ABBA order, with a new home per turn. The preceding warm-up and preparation are not scored. Bound total runtime, response size, children and local network access. Retain failed, partial and non-adherent runs. Do not use a paid route, a live Hermes home, or held-out cases.

## Evidence and scoring

The internal `scripts/local_coding_calibration.py` library implements fixture grading and dispatch-adherence checks. It has no operator CLI and does not run the calibration or invoke a provider. The protocol below governs how to collect and grade a run in an authorized isolated environment.

1. Before inference, freeze the brief, schema, rubric rows, expected result rows, arm order and interpreter settings. Verify correct and known-wrong query pairs. Run the same scorer for both arms without an arm argument; join scores to arm labels only after grading.
2. Accept a JSON object with exactly `stock_balance` and `reorder_queue`; each value must be one bounded SQLite SELECT yielding the specified column labels and exact ordered rows. Evaluate statements only against trusted synthetic in-memory data. Disallow all SQL effects except reads of the named fixture tables and explicitly allowed pure scalar/aggregate functions; bound SQLite work and returned rows. Never run arbitrary Python, shell, or repository code from a model reply.
3. Report independent dimensions: checks passed, seconds from parent submission through final response, and dispatch adherence. For adherence, require one two-task batch, exact role-to-query assignment, and two joined worker results. Tie each receipt to the corresponding worker result using the host-issued attempt ID and dispatch batch ID, with both the receipt and result recording the same IDs; an opaque alias or `completed` status alone does not link them. Record an empty tool list explicitly (`tool_trace: []`) on each result; an absent field is unverified, not proof of no tools. Extra dispatches, a refusal, a missing or mismatched ID, or the wrong work count as non-adherence, not as grounds to omit the turn.
4. Preserve raw replies and redacted worker and receipt observations separately from the arm-blind grader input. Report fixture startup and grading clocks separately from turn latency. Record model and configuration provenance; paid cost remains unmeasured.

## Acceptance for a calibration run

- The frozen scenarios include a product with active stock, negative available units and no qualifying order: a missing order is not a reorder demand. Reference SQL passes every frozen scenario; a deliberately wrong case cannot pass its corresponding check; malformed or non-read-only output receives no credit for that query.
- Both arms run against the same fixtures in the frozen order; every observation is paired and the scorer is independent of arm labels.
- The delegated arm demonstrates the intended split in at least one run before the method is used on held-out tasks. Record non-adherence, ties, regressions and ambiguous timing as observed.
