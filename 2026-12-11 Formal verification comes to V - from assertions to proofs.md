What if, instead of testing a function with a handful of inputs, you could ask V to prove that it behaves correctly for every input permitted by its specification?

![Finding an overflow, proving a postcondition, and proving array bounds with v verify](images/2026-12-11-formal-verification-cards.png)

That is the idea behind the new experimental formal verification support in V. Three pull requests merged on December 10–11 brought native function contracts, stronger static safety checks, and verification of supported functions across real V modules to `master`. Follow-up work on December 12–13 extends this to inductive loop invariants, direct recursion, mutable data, floating-point arithmetic, and even a first step toward verifying the C backend's output.

*Updated December 13, 2026, to reflect the latest merged verifier changes.*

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

This is Design by Contract as a specification mechanism, combined with deductive formal verification. The contracts describe what must be proved; the solver establishes whether those properties hold for every admissible input in the supported model. No handwritten proof terms are required. Compiling a contract alone does not establish a proof: static verification is an explicit step.

For functions returning multiple scalar values, V now also supports [named return bindings](https://github.com/vlang/v/pull/33945), such as `(lo u32, hi u32)`, which can be referenced in `ensures` without changing the function's return ABI.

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

The second stage extended verification beyond scalars to immutable arrays, fixed arrays, and strings. Their lengths and indexed reads can participate in proofs, including inside contracts. Subsequent changes also model supported local array writes, compound updates, appends, clones, and string concatenation.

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

## Proving loops and recursive functions

Checking a loop a fixed number of times is useful, but what if the number of iterations depends on an input? V now supports [inductive loop invariants](https://github.com/vlang/v/pull/33942) in conditional loops. You can express an invariant using an ordinary assertion with the message `'invariant'`:

```v
module properties

pub fn count_to(limit int) int
	requires
		limit >= 0
	ensures
		result == limit
{
	mut i := 0
	for i < limit {
		assert i >= 0, 'invariant'
		assert i <= limit, 'invariant'
		i += 1
	}
	return i
}
```

The verifier proves that the invariants hold before the loop starts, that an arbitrary iteration preserves them, and that the invariants together with the false loop condition imply the postcondition. It also checks arithmetic safety inside the loop. There is no need to unroll the loop for each possible value of `limit`.

This establishes partial correctness: if the loop terminates, its result satisfies the specification. General loop termination is not yet proved. The invariant annotations are ordinary assertions inside the loop at runtime, but the static proof also checks the loop head before entry and on exit. Small [literal range loops](https://github.com/vlang/v/pull/33906) can also be verified by exact unrolling within a bounded expansion budget.

[Direct recursion](https://github.com/vlang/v/pull/33946) is supported too:

```v
module properties

pub fn count(n int) int
	requires
		n >= 0
	ensures
		result == n
{
	if n == 0 {
		return 0
	}
	return count(n - 1) + 1
}
```

For each self-call, V proves that the first integer parameter strictly decreases and stays nonnegative. It can then use the function's contract as an induction hypothesis for the recursive call. This rules out infinite chains of direct self-calls and establishes the returned value, without enumerating all recursion depths. It does not prove sufficient stack space or termination of loops.

## More of ordinary V

The supported subset is expanding beyond integer functions and immutable arrays. Recent merged changes include:

- [Plain structs and immutable methods](https://github.com/vlang/v/pull/33942), including scalar fields, copies, assignments, and method results.
- [Scalar `match`](https://github.com/vlang/v/pull/33908) and [function-body `defer`](https://github.com/vlang/v/pull/33909), including deferred assertions and return snapshots.
- [Mutable local arrays and strings](https://github.com/vlang/v/pull/33946), with bounds, contents, and length safety tracked across control flow.
- [Local maps and scalar Option and Result calls](https://github.com/vlang/v/pull/33948), including membership, guarded lookups, fallbacks, and error propagation.
- [Explicit scalar generic specializations, immutable interfaces, and `f32`/`f64` arithmetic](https://github.com/vlang/v/pull/34021). Floating-point proofs model IEEE 754 rounding, NaN, and signed zero, rather than treating floats as mathematical real numbers.
- [Local references, heap aliases, private buffered channels, and isolated workers](https://github.com/vlang/v/pull/34028). V can track field writes through supported aliases, check buffer space and data availability, and reason about results from isolated `spawn`/`.wait()` calls.

Each feature has a deliberately restricted scope. For example, proving a private channel send has space is not the same as proving a concurrent program free of races or deadlocks. See the [verification guide](https://github.com/vlang/v/blob/master/doc/formal_verification.md) for the exact supported forms.

## A first step toward verifying generated C

The latest changes also introduce an [optional C-backend translation check](https://github.com/vlang/v/pull/34038). Save this as `mix.v`:

```v
module main

fn mix(x u32, y u32, z u32) u32 {
	return (x ^ y) & ~z
}
```

```sh
v verify --check-c-backend mix.v
```

V asks its standard C backend to emit the function, parses the generated return expression according to C operator precedence, and asks the solver whether any inputs could make the V and C expressions produce different results.

This is a narrow form of translation validation, currently restricted to a single unsigned `u32` or `u64` bitwise function with a supported return expression. It does not verify the C compiler, linking, machine code, or the entire V compiler. The same PR adds modeling of supported scalar `sizeof` expressions and an explicitly declared standard C `abs`, under the documented assumptions.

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

There were already examples in V's own standard library at the time of the December 11 launch. The follow-up PR reports that `math.bits.reverse_bytes_16`, `math.bits.ones_count_8_default`, and `math.bits.len_8` passed their generated obligations with both supported solvers. The reported Z3 run on `encoding.base64` also proved all 24 obligations generated for the helpers `assemble32` and `assemble64`. These are individual function results, not a proof of either entire module.

Later on December 13, [#34077](https://github.com/vlang/v/pull/34077) extended the verifier to every function in `math.bits`. It evaluates statement `$if` chains for the host target and checks each declaration in `bits.v`, `bits.c.v` and `bits.arm64.v` separately. It also models the GCC/Clang bit-counting builtins and the arm64 multiply instructions, and expands loops without invariants up to a bound. Multiple returns, `panic` and float bit reinterpretation are now supported too. The module total dropped from 94 to 82 functions because C function prototypes, which have no V body, are no longer counted.

Full coverage means every function is translated and checked, not that every check passes. 28 obligations in `math.bits` still fail, because the library intentionally wraps integers in carry chains and in tricks such as `x & -x`, which the verifier's no-overflow policy rejects. On amd64 hosts, the x86 assembly in `bits.amd64.v` is still skipped.

![v verify function coverage: math.bits 82 functions checked, 0 skipped; encoding.base64 2 checked, 17 skipped](images/2026-12-13-verify-coverage-math-bits.png)

*Coverage on V master as of December 13, after #34077 (`v verify` with Z3 on an arm64 Mac).*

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

## The initial milestone: three PRs

The work reached `master` in two implementation stages, with a third PR completing their integration:

| Pull request | Merged (UTC) | What it introduced |
| --- | --- | --- |
| [#33668](https://github.com/vlang/v/pull/33668) | Dec 10 | Native contracts, runtime checking, modular scalar proofs, arithmetic safety, and cvc5 support |
| [#33766](https://github.com/vlang/v/pull/33766) | Dec 10 | Project subsets, cross-module calls, wider integer coverage, immutable indexed reads, precondition feasibility, and solver budgets and caching |
| [#33803](https://github.com/vlang/v/pull/33803) | Dec 11 | Integrated the follow-up changes into `master` |

The last PR matters because #33766 merged into the feature branch just 19 seconds after #33668 merged into `master`. It was therefore not included in the original merge. #33803 brought that second stage into the main development branch.

The initial follow-up reported passing all nine verifier test files and all four CLI test files, alongside real Z3 and cvc5 tests. Broader compiler testing remained incomplete, and the final integration PR did not perform a fresh compiler/runtime test run because of a disk-space limitation.

The December 13 follow-ups, including [#34028](https://github.com/vlang/v/pull/34028) and [#34038](https://github.com/vlang/v/pull/34038), report all 14 verifier test files passing with both Z3 and cvc5, and all four CLI test files passing. These are focused verifier and CLI test results, not a completed full compiler test run or an independent soundness audit.

## What comes next?

This is an experimental verifier for a deliberately limited subset of V's standard C-backend semantics, not a formal verification of the compiler itself or a guarantee that every V program is bug-free.

General loop termination, mutual recursion, custom termination measures and `old(...)`/`decreases` clauses remain unsupported. So do unrestricted mutable parameters and shared storage, general pointer and heap safety, dynamic dispatch through interface parameters, general concurrency verification, and arbitrary generic or method contracts. Floating-point proofs assume separately rounded operations rather than fused or fast-math behavior. The static subset is narrower than the runtime contract language.

The proof depends on the correctness of V's parser and type checker, verification translation, and selected solver, as well as the assumptions of the modeled semantics. Independent proof-certificate checking is not yet part of the workflow. Even the new optional C translation check covers only a small subset of generated C.

Even with these limitations, the direction is exciting. V programmers can begin by specifying small, important functions in the same language they already use, prove their arithmetic and bounds safety, and compose those guarantees into larger modules. Tests remain essential, especially for code outside the supported subset and behavior not captured by contracts.

The next time you write a function, consider not only which inputs you should test, but also which properties you can prove.

## Learn more

- [Contracts and formal verification: official V guide](https://github.com/vlang/v/blob/master/doc/formal_verification.md)
- [Verifier implementation and module API](https://github.com/vlang/v/tree/master/vlib/v/verify)
- [The `v verify` command implementation](https://github.com/vlang/v/tree/master/cmd/tools/vverify)
- [V programming language](https://vlang.io/)
