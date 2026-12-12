What if, instead of testing a function with a handful of inputs, you could ask V to prove that it behaves correctly for every input permitted by its specification?

![Finding an overflow, proving a postcondition, and proving array bounds with v verify](images/2026-12-11-formal-verification-cards.png)

That is the idea behind the new experimental formal verification support in V. Three pull requests merged on December 10–11 bring native function contracts, stronger static safety checks, and verification of supported functions across real V modules to `master`.

You write ordinary V code, describe what a function must guarantee, and run `v verify`. An external solver then looks for a mathematical counterexample. If none exists within the modeled semantics, the corresponding property is proved.

No separate specification language is required, and normal V compilation does not need a solver.

## Contracts are now part of the language

Two new contextual clauses, `requires` and `ensures`, let a function express its contract directly in its declaration.

- `requires` describes what must be true when the function is called.
- `ensures` describes what must be true when it returns normally.
- `result` refers to the returned value inside a postcondition.

Consider a function that returns the greater of two unsigned integers. Save this as `properties.v`:

```v
module properties

pub fn maximum(a u32, b u32) u32
	ensures
		result >= a
		result >= b
		result == a || result == b
{
	return if a > b { a } else { b }
}
```

The first two conditions say that the result cannot be smaller than either input. The third is equally important: the result must actually be one of the inputs. Without it, a function that always returns the largest possible `u32` could satisfy the first two conditions.

Install [Z3](https://github.com/Z3Prover/z3), update V to a revision containing the new changes, and run:

```sh
v verify properties.v
```

Rather than trying a selection of numbers, the verifier reasons symbolically about both inputs. The specification covers all possible pairs of `u32` values — 2⁶⁴ combinations — without enumerating them one at a time.

Contracts also work without formal verification. Ordinary builds using the standard C backend check preconditions at function entry and postconditions at every normal return, including early returns. Return expressions are evaluated only once, and postconditions run after user `defer` blocks. With `-prod`, contract expressions are still type-checked, but the generated runtime checks are removed.

Compiling a contract is not the same as proving it. Static verification is an explicit step.

## Finding bugs without writing a specification

Formal verification is useful even for functions with no contracts at all.

```v
module properties

pub fn increment(n u32) u32 {
	return n + 1
}
```

This function looks harmless. But what happens when `n` is `4294967295`, the largest `u32`?

The mathematical result cannot fit into the return type. The verifier can discover that boundary case automatically. V's proof model uses fixed-width machine arithmetic rather than pretending that integers have unlimited precision, and it generates safety obligations that rule out unintended wrapping.

One way to make the intended domain explicit is to add a precondition:

```v
module properties

pub fn increment(n u32) u32
	requires
		n < u32(4294967295)
	ensures
		result == n + 1
{
	return n + 1
}
```

The caller must now establish that the increment is safe. Alternatively, the implementation could explicitly handle the maximum value.

The verifier also generates checks for integer overflow and underflow, invalid division and remainder, out-of-range casts, invalid shift counts, and ordinary assertions. Branch conditions and short-circuit Boolean expressions are taken into account, so an operation only needs to be safe on paths where it executes.

## Proving array access is safe

The second stage extends verification beyond scalars to immutable arrays, fixed arrays, and strings. Their lengths and indexed reads can participate in proofs, including inside contracts.

```v
module properties

pub fn first(values []int) int
	requires
		values.len > 0
	ensures
		result == values[0]
{
	return values[0]
}
```

The precondition excludes empty arrays. The verifier can then establish both that reading index `0` is safe and that the returned value matches the first element.

Remove the precondition and an empty array becomes a counterexample. For more complicated indexed reads, diagnostics can show relevant lengths, indices, and observed elements.

This is a useful foundation for reasoning about parsers, lookup tables, binary formats, and numerical routines. For now, however, a successful bounds proof does **not** remove runtime bounds checks or otherwise change the generated executable.

## From individual functions to real projects

The initial implementation handled a small, loop-free subset of functions in a single file. The follow-up expands the command to selected files and module directories:

```sh
v verify path/to/module
```

The verifier can resolve calls across files in the same module and through public functions in imported modules. Instead of having to inline every implementation into every proof, it can use verified contracts as a function's interface: the caller establishes the preconditions, and the callee's postconditions describe its result.

There are two important safeguards. First, a callee must pass its own verification before its guarantees can be trusted by callers. Second, V checks whether a function's preconditions can actually hold. A contradictory specification must not make an incorrect implementation appear correct merely because there are no admissible inputs.

Real projects inevitably contain features outside the current verification subset. Rather than rejecting an entire module because one function uses an unsupported construct, V checks the supported functions and reports what it skipped and why. Partial coverage is not silently treated as complete success.

| Exit status | Meaning |
| --- | --- |
| `0` | Checked obligations succeeded, with full coverage unless skips were explicitly allowed |
| `1` | A proof failed, remained inconclusive, or was blocked by a failed dependency |
| `2` | Invalid input, compiler, solver, or other tool error |
| `3` | Incomplete coverage or no functions checked, without a proof or tool failure |

`--allow-skips` is available for incremental adoption, but an entirely skipped selection still cannot succeed.

There are already examples in V's own standard library. The follow-up PR reports that `math.bits.reverse_bytes_16`, `math.bits.ones_count_8_default`, and `math.bits.len_8` passed their generated obligations with both supported solvers. The reported Z3 run on `encoding.base64` also proved all 24 obligations generated for the helpers `assemble32` and `assemble64`. These are individual function results, not a proof of either entire module.

![v verify function coverage: math.bits 23 functions checked, 75 skipped; encoding.base64 2 checked, 17 skipped](images/2026-12-11-verify-coverage.png)

## Under the hood: SMT solvers

V translates supported functions into logical verification conditions and sends them to an external SMT (satisfiability modulo theories) solver. Z3 is the default; [cvc5](https://cvc5.github.io/) is also supported.

For an ordinary proof, the solver searches for inputs satisfying the assumptions while violating the property. A `sat` answer identifies a possible counterexample; `unsat` means no such counterexample exists in the encoded model. Precondition feasibility queries reverse that expectation: the solver must find at least one admissible input.

You can choose a different solver, limit solver work, or export the generated queries:

```sh
v verify --solver-kind cvc5 --solver /path/to/cvc5 properties.v
v verify --resource-limit 1000000 properties.v
v verify --emit-smt properties.smt2 properties.v
```

There is also an opt-in cache for successful, identical proof queries:

```sh
v verify --cache-dir .vproof-cache path/to/module
```

The cache is a trusted local optimization, not a collection of independently checked proof certificates. Solver exhaustion and timeouts are inconclusive, never successful proofs.

## Three PRs, one milestone

The work reached `master` in two implementation stages, with a third PR completing their integration:

| Pull request | Merged (UTC) | What it introduced |
| --- | --- | --- |
| [#33668](https://github.com/vlang/v/pull/33668) | Dec 10 | Native contracts, runtime checking, modular scalar proofs, arithmetic safety, and cvc5 support |
| [#33766](https://github.com/vlang/v/pull/33766) | Dec 10 | Project subsets, cross-module calls, wider integer coverage, immutable indexed reads, precondition feasibility, and solver budgets and caching |
| [#33803](https://github.com/vlang/v/pull/33803) | Dec 11 | Integrated the follow-up changes into `master` |

The last PR matters because #33766 merged into the feature branch just 19 seconds after #33668 merged into `master`. It was therefore not included in the original merge. #33803 brought that second stage into the main development branch.

The follow-up reports passing all nine verifier test files and all four CLI test files, alongside real Z3 and cvc5 tests. Broader compiler testing remained incomplete, and the final integration PR did not perform a fresh compiler/runtime test run because of a disk-space limitation.

## What comes next?

This is an experimental verifier for a deliberately limited subset of V's standard C-backend semantics, not a formal verification of the compiler itself or a guarantee that every V program is bug-free.

Loops and loop invariants, recursion and termination proofs, mutable containers, heap and pointer reasoning, floating-point proofs, and general method and generic-function verification are not yet supported. The static subset is narrower than the runtime contract language. The proof also depends on the correctness of V's type checker, verification translation, and selected solver; independent proof-certificate checking is not yet part of the workflow.

Even with these limitations, the direction is exciting. V programmers can begin by specifying small, important functions in the same language they already use, prove their arithmetic and bounds safety, and compose those guarantees into larger modules. Tests remain essential, especially for code outside the supported subset and behavior not captured by contracts.

The next time you write a function, consider not only which inputs you should test, but also which properties you can prove.

## Learn more

- [Contracts and formal verification: official V guide](https://github.com/vlang/v/blob/master/doc/formal_verification.md)
- [Verifier implementation and module API](https://github.com/vlang/v/tree/master/vlib/v/verify)
- [The `v verify` command implementation](https://github.com/vlang/v/tree/master/cmd/tools/vverify)
- [V programming language](https://vlang.io/)
