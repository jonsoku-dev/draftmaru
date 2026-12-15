---
name: verify-change-invariants
description: Define and verify an ambitious change against a fixed oracle. Use for behavior-preserving deletion, performance targets paired with semantic parity, recovery or concurrency invariants, and historical failures that need property tests or a TLA+ model. Use Lean when a general theorem about a pure model is part of the acceptance criteria.
---

# Verify Change Invariants

1. Set a measurable improvement target and name the boundaries it must respect. Identify observable outputs and side effects, the baseline revision, and the workloads or histories that distinguish success from failure. Use the [evidence plan](references/evidence-plan.md) when several checks must agree.
2. Freeze the acceptance criteria and record how the oracle produces its answers. Derive expected behavior from an authoritative contract or an agreed baseline. Keep the expected results independent of the candidate implementation. Record fixture inputs, expected results, checker revision and any canonicalization before implementing.
3. Choose checks by failure mechanism. Use byte or semantic parity and normal-entry-point tests for scoped deletion. Turn historical failures into regressions and useful generators. Use bounded TLA+ exploration for interleavings, retries or recovery. Use Lean for claims that require a general theorem over explicit assumptions. See [verification methods](references/methods.md) for how to connect these checks to the product.
4. Change the smallest code surface that reaches the target. Show which reachable callers, exported contracts and persisted states are covered. For behavioral parity, compare outputs and side effects before interpreting speed or deletion as success. Keep comments for intent or constraints a reader cannot infer from the code.
5. Run the frozen checks and record actual outcomes against each criterion. Include a relevant negative control that fails for the expected reason. If an oracle is defective, document the reason, establish the corrected criteria independently and rerun the baseline, control and candidate. Report gaps at the layer where they remain.

The [retry model example](references/retry-model.md) includes a correct and a failure-injected configuration for TLC. Adapt its state and actions to the real recovery boundary before using it as product evidence.
