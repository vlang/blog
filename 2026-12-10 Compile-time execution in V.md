V can now run ordinary V code while it compiles your program. Wrap a call in `$comptime(...)`,
and the compiler evaluates it, checks the result, and writes the resulting *value* into the
generated program. Loops, recursion, generics, closures, methods, arrays, maps, structs, Options,
Results, custom errors, and string formatting all work inside the evaluator.

![Compile-time execution in V: explicit evaluation, attributed functions, and whole initializers](images/2026-12-10-compile-time-execution.png)

This makes it easy to build lookup tables, derive constants, size arrays, and validate data before
the program is even linked, without a separate code generator, a build script, or a macro
language. It is the same V you already write.

The feature landed in three pull requests:
[#33451](https://github.com/vlang/v/pull/33451) added opt-in compile-time execution,
[#33456](https://github.com/vlang/v/pull/33456) fixed the remaining review findings, and
[#33458](https://github.com/vlang/v/pull/33458) added formatted and aggregate strings.
The reference documentation is
[`doc/meta.md`](https://github.com/vlang/v/blob/master/doc/meta.md).

Every example below is a complete program. Each was compiled and run with `v -meta run`
on current master, and its assertions pass.

## Turning it on

Compile-time execution is opt-in. Pass `-meta` before the subcommand or file:

```sh
v -meta run main.v
v -meta -o program main.v
v -meta -meta-limit 5000000 main.v   # raise the evaluation budget
```

The evaluator lives in a separate helper compiler, `vmeta`. The first `-meta` build compiles
it and caches it with V's other optional tools. Later builds reuse it until its sources or build
configuration change. The regular `v` binary does not carry the interpreter, so builds that do not
use the feature pay nothing for it.

Without the flag, an explicit `$comptime` is a compilation error rather than a silent runtime
fallback:

```text
main.v:8:16: error: `$comptime` requires `-meta`
    6 | }
    7 |
    8 | const answer = $comptime(fib(12))
```

## 1. Explicit evaluation

`$comptime(expression)` requires the expression to be evaluated during compilation. The functions
it calls are ordinary V functions and need no annotation.

```v
fn fib(n int) int {
	if n < 2 {
		return n
	}
	return fib(n - 1) + fib(n - 2)
}

const answer = $comptime(fib(12))

fn main() {
	assert answer == 144
	assert $comptime(fib(10)) == 55
	println(answer)
}
```

`$comptime` works in a constant initializer and directly inside an expression in `main`. The
generated C contains the answer, not the computation:

```c
#define main__answer (144)
```

`fib` itself does not appear in the generated program at all: it is only reachable from
compile-time expressions, so normal unused-code elimination removes it.

## 2. Functions marked `@[comptime]`

If a function exists mainly to prepare constant data, mark it with `@[comptime]`. With `-meta`,
any constant or enum initializer that calls it is evaluated during compilation, with no
`$comptime` at the call site.

```v
@[comptime]
fn twice(n int) int {
	return n * 2
}

const answer = twice(21)

enum Size {
	small = 1
	large = twice(8)
}

fn main() {
	assert answer == 42
	assert int(Size.large) == 16
	assert twice(5) == 10 // an ordinary runtime call
	println('${answer} ${int(Size.large)}')
}
```

The attribute only affects constant and enum initializers. `twice(5)` inside `main` is still an
ordinary runtime call. Use `$comptime(...)` at a particular call site if you need evaluation
there. Without `-meta`, `@[comptime]` keeps its previous behavior.

## 3. Whole initializers, normal evaluation order

When an initializer contains an `@[comptime]` call or a `$comptime(...)` expression, the
*whole* initializer is evaluated at compile time. It keeps V's usual evaluation rules:
short-circuiting operators and untaken branches are not executed.

```v
@[comptime]
fn fail() bool {
	panic('not reached')
}

const a = false && fail()
const b = true || fail()
const strict = false
const c = if strict {
	$comptime(fail())
} else {
	true
}

fn main() {
	assert a == false
	assert b == true
	assert c == true
	println('${a} ${b} ${c}')
}
```

`fail()` would panic, and a panic during evaluation stops compilation. It is never reached: the
`&&` and `||` short-circuit, and the `if` takes its `else` branch. Prints `false true true`.

## 4. Compile-time validation

A `$comptime(...)` call of a function that returns nothing is a statement. Use it at module scope
or inside a function to run checks during compilation. The loops and assertions run in the
compiler, and no runtime call is left behind.

```v
fn validate() {
	mut total := 0
	for i in 0 .. 4 {
		total += i
	}
	assert total == 6
}

$comptime(validate())

fn main() {
	$comptime(validate())
	println('validated while compiling')
}
```

If the assertion fails, the program does not compile (see section 18 below).

## 5. Array sizes and enum values

Computed integer constants are real constants. They can size fixed arrays, including struct
fields, and provide enum values. Following enum values continue from the computed one as usual.

```v
fn pow2(n int) int {
	mut value := 1
	for _ in 0 .. n {
		value *= 2
	}
	return value
}

const capacity = $comptime(pow2(3))

struct Buffer {
	data [capacity]u8
}

enum Size {
	large = $comptime(pow2(4))
	next
}

fn main() {
	b := Buffer{}
	assert b.data.len == 8
	assert int(Size.large) == 16
	assert int(Size.next) == 17
	println('${b.data.len} ${int(Size.large)} ${int(Size.next)}')
}
```

## 6. Generated lookup tables

The classic use case: a table that is expensive or awkward to write by hand. This builds the
standard CRC-32 table with fixed arrays, typed bitwise operations, and nested loops:

```v
fn crc32_table(poly u32) [256]u32 {
	mut table := [256]u32{}
	for i in 0 .. 256 {
		mut crc := u32(i)
		for _ in 0 .. 8 {
			crc = if crc & 1 == 1 { (crc >> 1) ^ poly } else { crc >> 1 }
		}
		table[i] = crc
	}
	return table
}

const crc_table = $comptime(crc32_table(0xedb88320))

fn main() {
	assert crc_table[0] == 0
	assert crc_table[1] == 0x77073096
	assert crc_table[255] == 0x2d02ef8d
	println('0x${crc_table[1]:08x}')
}
```

The 2,048 loop iterations happen in the compiler. The program receives a static C array, and
`crc32_table` itself is not emitted:

```c
const u32 main__crc_table[256] = {((u32)(0)), ((u32)(1996959894)), ((u32)(3993919788)), ...};
```

Precomputing a value does not promise that every collection gets a static, allocation-free
representation. Arrays, maps, and structs still follow the backend's normal rules for literal
storage and initialization.

## 7. Arrays, maps, and structs

Compile-time functions can build aggregate values with normal statements: `<<`, map updates,
struct literals. The result is materialized into the program.

```v
struct Record {
	items  []int
	counts map[string]int
}

fn build() Record {
	mut items := []int{}
	for i in 0 .. 4 {
		items << i * i
	}
	mut counts := map[string]int{}
	for word in ['red', 'blue', 'red'] {
		counts[word] += 1
	}
	return Record{
		items:  items
		counts: counts
	}
}

const data = $comptime(build())

fn main() {
	assert data.items == [0, 1, 4, 9]
	assert data.counts['red'] == 2
	assert data.counts['blue'] == 1
	println(data)
}
```

Output:

```text
Record{
    items: [0, 1, 4, 9]
    counts: {'red': 2, 'blue': 1}
}
```

## 8. Receiver methods

Methods work, including `mut` receivers that update a local value. An `@[comptime]` method used
in a constant initializer is evaluated as well.

```v
struct Counter {
mut:
	value int
}

fn (mut c Counter) add(n int) {
	c.value += n
}

@[comptime]
fn (c Counter) read() int {
	return c.value
}

fn make_counter() Counter {
	mut c := Counter{
		value: 2
	}
	c.add(3)
	return c
}

const counter = $comptime(make_counter())
const total = counter.read()

fn main() {
	assert total == 5
	println(total)
}
```

## 9. Closures

Closures and their captured values work inside the evaluator:

```v
fn compute(n int) int {
	bias := 7
	add := fn [bias] (value int) int {
		return value + bias
	}
	return add(n)
}

const result = $comptime(compute(4))

fn main() {
	assert result == 11
	println(result)
}
```

A closure can *run* during compilation, but a function value cannot be the *result*: there is no
way to transfer an interpreter's function object into the compiled program.

## 10. Generics and type branches

Concrete generic instances can be evaluated, and `$comptime` can appear inside generic functions.
`$if T is ...` branches are resolved per instance, and only the selected branch is evaluated.

```v
fn last[T](items []T) T {
	return items[items.len - 1]
}

const n = $comptime(last[int]([2, 3, 5]))

fn width[T]() int {
	return $comptime(int(sizeof(T)))
}

fn choose[T]() int {
	$if T is int {
		return $comptime(42)
	} $else {
		return $comptime(7)
	}
}

fn main() {
	assert n == 5
	assert width[u16]() == 2
	assert choose[int]() == 42
	assert choose[string]() == 7
	println('${n} ${width[u16]()} ${choose[int]()} ${choose[string]()}')
}
```

## 11. Options and Results

An Option, `?T`, can be materialized in both of its states: a value or `none`. A Result, `!T`, must
be handled inside the compile-time expression with `or { ... }`, so that only its payload reaches
the program. The `or` block can read `err` as usual.

```v
fn maybe(n int) ?int {
	if n < 0 {
		return none
	}
	return n * 2
}

fn checked(n int) !int {
	if n < 0 {
		return error('negative')
	}
	return n * 3
}

const present = $comptime(maybe(4))
const absent = $comptime(maybe(-1))
const fallback = $comptime(checked(-1) or { 9 })
const ok = $comptime(checked(4) or { 0 })
const recovered = $comptime(checked(-1) or { err.msg().len + 1 })

fn main() {
	assert present? == 8
	assert absent == none
	assert fallback == 9
	assert ok == 12
	assert recovered == 9
	println('${present} ${absent} ${fallback} ${ok} ${recovered}')
}
```

Output: `Option(8) Option(none) 9 12 9`.

## 12. Custom errors

Custom error types implementing `IError` work too: you can return them, propagate them with `!`,
and inspect `err.code()` and `err.msg()` in an `or` block, all during evaluation.

```v
struct ProbeError {
	Error
}

fn (e ProbeError) msg() string {
	return 'probe failed'
}

fn (e ProbeError) code() int {
	return 7
}

fn fail() !int {
	return ProbeError{}
}

fn propagate() !int {
	return fail()!
}

fn recover_code() int {
	propagate() or { return err.code() + err.msg().len }
	return -1
}

const value = $comptime(recover_code())

fn main() {
	assert value == 19
	println(value)
}
```

`7 + 'probe failed'.len` is `19`. (Don't name this function `recover`: that name is taken by a
builtin.)

## 13. Imported pure V code

Functions from imported modules participate, including through an import alias. A public
function can call the module's private helpers, while the usual visibility rules still apply to
the caller.

`helper/helper.v`:

```v
module helper

fn square(n int) int {
	return n * n
}

pub fn fold(n int) int {
	mut total := 0
	for i in 1 .. n + 1 {
		total += square(i)
	}
	return total
}
```

`main.v`:

```v
module main

import helper as source

const sum = $comptime(source.fold(6))

fn main() {
	assert sum == 91
	println(sum)
}
```

## 14. Target and static type queries

`sizeof` reads a binding's *type*, not its value, so it works even on runtime parameters and on
`it` in an array method. Layout queries use the target chosen with `-os` and `-arch`, not the
machine running the compiler.

```v
const pointer_bytes = $comptime(sizeof(voidptr))
const scalar_bytes = $comptime(sizeof(u16))

fn describe(value string) string {
	size := $comptime(int(sizeof(value)))
	return '${value} uses a ${size} byte header'
}

fn main() {
	assert scalar_bytes == 2
	assert describe('hi') == 'hi uses a ${sizeof(string)} byte header'
	values := [u16(1), 2]
	assert values.all($comptime(int(sizeof(it))) == 2)
	println('${pointer_bytes} ${scalar_bytes} ${describe('V')}')
}
```

On a 64-bit Mac this prints `8 2 V uses a 24 byte header`. Building the same file with
`-os linux -arch arm32` produces `#define main__pointer_bytes (4)` in the generated C.

Portable C output (`-os cross`) has no fixed layout, so layout queries are rejected there rather
than guessed:

```text
e14.v:1:23: error: compile-time evaluation failed: vmeta: target layout is not fixed for portable C output
```

The same goes for layouts that depend on the C compiler, such as empty structs.

## 15. Enum identity and type aliases

Compile-time type tests see through type aliases and keep an enum's identity:

```v
enum Colour {
	red
}

type Hue = Colour

fn is_enum[T](value T) bool {
	$if T is $enum {
		return true
	} $else {
		return false
	}
}

const a = $comptime(is_enum(Colour.red))
const b = $comptime(is_enum(Hue(Colour.red)))
const c = $comptime(is_enum(7))

fn main() {
	assert a
	assert b
	assert !c
	println('${a} ${b} ${c}')
}
```

## 16. Numeric semantics

The evaluator follows V's runtime numeric rules exactly: intermediate promotion, narrowing at
typed boundaries, unsigned arithmetic, and shifts. Each assertion below compares the compile-time
constant with the same call made at runtime.

```v
fn wide(a u8, b u8) int {
	return int(a + b)
}

fn narrow(a u8, b u8) u8 {
	return a + b
}

const s = $comptime(wide(250, 10))
const t = $comptime(narrow(250, 10))

const high = u64(0x8000000000000000)
const c = $comptime(high >> 3)
const d = $comptime(high / 2)

fn main() {
	assert s == wide(250, 10)
	assert t == narrow(250, 10)
	assert c == high >> 3
	assert d == 4611686018427387904
	println('${s} ${t} ${c} ${d}')
}
```

Output: `260 4 1152921504606846976 4611686018427387904`. `wide` promotes before converting,
`narrow` wraps at the `u8` return type, and the `u64` values keep their top bit with no
sign confusion.

That is also the best way to test compile-time code: compare `$comptime(f(x))` with `f(x)` at
runtime, especially for algorithms that depend on integer widths, shifts, or floating-point
rounding.

## 17. Strings and formatting

String interpolation with format specifiers works at compile time, as does string conversion of
arrays, maps, and structs. The output is identical to the runtime result:

```v
struct Entry {
	name  string
	score int
}

fn render() string {
	code := u32(42)
	values := [1, 2, 3]
	counts := {
		'v': 2
	}
	entry := Entry{'V', 3}
	return '${code:08x}\n${values}\n${counts}\n${entry}'
}

const text = $comptime(render())

fn main() {
	assert text == render()
	assert text.starts_with('0000002a\n[1, 2, 3]\n')
	println(text)
}
```

Output:

```text
0000002a
[1, 2, 3]
{'v': 2}
Entry{
    name: 'V'
    score: 3
}
```

Pure V custom `str()` methods are used too, including on values nested inside arrays, maps, and
structs. For a `str()` method with a `mut` receiver, call `.str()` explicitly. Implicit conversion
rejects such methods so that their receiver updates cannot be lost.

Formatting still needs compile-time inputs: a width computed inside the evaluated function is
fine, a runtime parameter is not. String results are limited to 16 MiB.

## 18. Failures stop compilation

There is no runtime fallback. If evaluation cannot finish, the build fails with a normal
diagnostic that points at the expression that requested evaluation, plus the compile-time call
stack.

Reading a runtime value:

```v failcompile
fn bad(value int) int {
	return $comptime(value + 1)
}

fn main() {
	println(bad(1))
}
```

```text
f1.v:2:9: error: compile-time evaluation failed: vmeta: runtime binding `value` is not available at compile time
compile-time call stack: main.<comptime>
    1 | fn bad(value int) int {
    2 |     return $comptime(value + 1)
      |            ~~~~~~~~~~~~~~~~~~~~
```

This is true even when a runtime local's initializer happens to be a literal. Only constants and
values created by the evaluated code itself are available.

Division by zero:

```v failcompile
fn divide(n int) int {
	return 10 / n
}

const a = $comptime(divide(0))

fn main() {
	println(a)
}
```

```text
f2.v:5:11: error: compile-time evaluation failed: vmeta: division by zero
compile-time call stack: main.<comptime> -> main.divide
    5 | const a = $comptime(divide(0))
      |           ~~~~~~~~~~~~~~~~~~~~
```

A failed assertion in a validation function:

```v failcompile
fn check() {
	assert false
}

$comptime(check())

fn main() {}
```

```text
f3.v:5:1: error: compile-time evaluation failed: v.eval: assertion failed
compile-time call stack: main.<comptime> -> main.check
    5 | $comptime(check())
      | ~~~~~~~~~~~~~~~~~~
```

Panics (the panic message becomes the error), out-of-bounds indexing, and exceeding the step
budget fail the same way:

```text
error: compile-time evaluation failed: bad table
error: compile-time evaluation failed: v.eval: array index out of bounds
error: compile-time evaluation failed: vmeta: compile-time evaluation exceeded 1000000 steps
```

So does reaching the operating system:

```v failcompile
import os

fn home() string {
	return os.getenv('HOME')
}

const h = $comptime(home())

fn main() {
	println(h)
}
```

```text
f8.v:7:11: error: compile-time evaluation failed: vmeta: host operation `os.getenv` is not available at compile time
```

Meta expressions also stay subject to ordinary type and visibility checks. Evaluation never makes
an invalid argument, an inaccessible declaration, or an ill-typed branch legal.

## Limits

Evaluation is bounded, so a bug in compile-time code cannot hang your build:

- **1,000,000 evaluation steps** per expression by default. Raise the budget with
  `-meta-limit`, e.g. `v -meta -meta-limit 5000000 main.v`.
- **64 recursive call frames.**
- **16 MiB** per string result, including padding and repeated text.

The evaluator registers the program's declarations and evaluates the requested expression. It
does not run your `init` functions or `main`.

## What it does not do

`-meta` evaluates *values* from pure V code. By design, the following are rejected with a
diagnostic:

- runtime parameters and runtime local variables;
- mutable globals;
- operating-system operations: files, environment variables, processes, and the network;
- calls into C functions, and native pointers, which cannot move from the compiler process into
  your program;
- function values and other execution-only objects as results;
- layout queries for `-os cross` or for compiler-dependent layouts such as empty structs;
- `-meta` combined with `-check-overflow`, until the evaluator implements overflow panics;
- conversions of `IError`-implementing type aliases to interfaces.

Type-valued functions and an AST macro API are outside this feature. `$comptime` produces values,
not code. For code generation from types, V's existing compile-time reflection (`$for`, `$if`)
is still the tool to use.

## What's next

`$comptime` is built on V's `eval` backend, an interpreter for V. The next step is already in
progress: [#33468](https://github.com/vlang/v/pull/33468) adds the runtime foundations for using
the same interpreter on much larger programs, with mutable storage identity, runtime type
information, native memory, files, and processes. Its goal is to interpret the V compiler itself.
These capabilities belong to the runtime evaluator. Compile-time evaluation keeps the restrictions
listed above: `$comptime` code still cannot reach files, processes, or native memory.

## Try it

Update V and run any of the examples:

```sh
v up
v -meta run main.v
```

The full reference, including all the rules above, is in
[`doc/meta.md`](https://github.com/vlang/v/blob/master/doc/meta.md). If you find something that
should evaluate at compile time but doesn't, please
[open an issue](https://github.com/vlang/v/issues) with a small example.
