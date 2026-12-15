# Verification methods

## Fixed oracle and a scoped rewrite

Freeze what gets compared, the comparison rule and the acceptable deltas before changing the implementation. For existing behavior, capture canonical outputs through the baseline's public entry points, including exit codes, structured errors and observable side effects when they matter. For behavior deliberately changing, use independent expected results from the contract. A differential oracle may execute the baseline while comparing against the candidate. Keep any independently written reference algorithm simple, and verify it against hand-checked cases. Shared implementation helpers can make both paths agree on the same mistake.

Keep stable ordering, identities and distinctions whenever callers observe them. Normalize only fields whose variation is explicitly irrelevant, such as an incidental temporary path. Compare bytes for byte-level contracts. For structured results, parse and compare the agreed semantics, including ordering wherever meaningful. Run the baseline and candidate with identical inputs and environment. Record original outputs or digests and the normalization procedure so a reviewer can reproduce the comparison.

Before deleting code, inspect entry points, direct and dynamic callers, exports, persisted data and fixtures. Choose a reviewable boundary where existing behavior can be exercised by the golden cases. Measure scoped deletion against the pinned baseline and run the same parity suite there and on the candidate. A negative control can deliberately perturb a meaningful output to confirm that the comparator rejects it.

## Historical failures and generated cases

Turn a past failure into the smallest reproducible case with a test that fails against the defective behavior for the expected reason. Extract the underlying relation into a property with an independent expectation. Examples include preserving identity through a round trip, making repeated application idempotent, and observing one final commit after a retry. Generate inputs that vary the cause, such as legacy shapes, empty inputs, interrupted phases or event order, and include known boundary cases. Retain the shrunk case, seed and tool version. If the failure depends on reaching a particular sequence of actions, model or generate the reachable history through operations and assert the outcome there.

## Recovery and concurrency

Use TLA+ when correctness depends on interleavings or sequencing. Distinguish durable state from volatile state. Include interruption immediately before and after each relevant durable write, competing operations and replay. Write the safety invariant in terms of observable state. Check reachability of a representative interesting state or use a failure injection that reaches a forbidden state. Confirm the negative run produces the named invariant violation and an intelligible trace. A parse failure, deadlock or timeout is separate evidence. State exploration establishes properties of the finite model under its assumptions. Model progress separately, with explicit fairness assumptions if required.

Map actions to real entry points and write boundaries. Justify atomic actions with the implementation's transaction or storage guarantees. Turn a relevant trace into an implementation fault-injection or regression test, and report product results beside model results. Revisit the mapping when the persistence, runtime or state representation changes.

## General claims about pure models

When acceptance calls for a theorem over an unbounded domain, formalize pure definitions and propositions in Lean. State premises for validity, termination, ordering, external behavior and arithmetic as applicable. Compile with the project's pinned toolchain, make warnings about incomplete proofs fail the proof check, and inspect `#print axioms TheoremName` for each exported acceptance theorem. Reject `sorryAx`, `sorry`, `admit` and undeclared assumptions. Review any permitted axioms explicitly. Explain whether the implementation shares the proved definitions, is connected through a refinement argument, or only has independent tests. Kernel checking establishes the stated theorem under the listed assumptions.

## Comparable measurements

Check that baseline and candidate completed the same work and produced equivalent canonical results before comparing time. Use the same machine, runtime settings, workload, cache policy, warmup and timing boundary. Alternate or pair revision runs where practical to limit drift. Report independent sample counts, p50 and an agreed tail percentile such as p95 or p99 with the calculation method. With few samples the tail estimate is unstable, so state the limitation or take more samples. Keep raw measurements and report repeats, variability, errors and any timeout policy alongside the improvement threshold.
