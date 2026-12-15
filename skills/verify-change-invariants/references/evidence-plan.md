# Verification evidence plan

Copy this outline into the change record and fill it before editing the implementation. Retain evidence where reviewers can access it.

## Target and boundary

- Intended improvement and measurable threshold
- User or caller entry points, inputs, outputs and durable side effects
- Allowed behavior changes and behavior covered by parity
- Baseline revision, dirty-state policy and fixture or dataset identity
- Scope of deletion or rewrite and quantities to measure

## Frozen checks

| Criterion | Source of expected result | Frozen input, checker and version | Expected result | Negative control and expected failure |
| --- | --- | --- | --- | --- |
| Observable behavior or recovery | … | … | … | … |
| Correctness under generated cases | … | … | … | … |
| Improvement threshold, if measured | … | … | … | … |

- Canonicalization applied equally to both results and why each discarded field is outside the contract
- Benchmark hardware and runtime, workload digest, warmup, paired run order, repetitions, timing boundaries, percentile method and acceptance threshold
- Historical failure inputs, expected properties and retained reproducers
- If modeling, map each action and invariant to product code, persistence boundaries and a product-level check. Record finite domains, atomicity, fault assumptions, fairness and any excluded transitions.
- If proving, record the theorem statement, imported definitions, toolchain and permitted axioms

## Results

| Criterion | Baseline evidence | Negative control evidence | Candidate evidence | Verdict and limits |
| --- | --- | --- | --- | --- |
| … | command, revision, result and artifact | expected versus observed failure | command, revision, result and artifact | pass, fail or unverified |

- Scope measurement and how the removed behavior was examined at its callers
- Actual benchmark sample count, p50 and selected tail percentile, variability, work completed and semantic parity
- Model checker bounds, states explored, counterexample outcome and product replay result
- Proof check and axiom audit output
- Failed or skipped checks, contract corrections and remaining uncertainty
