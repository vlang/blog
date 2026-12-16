Last week V got [compile-time execution](https://vlang.veery.blog/post/46/v-now-has-compile-time-execution-build-lookup-tables-constants-and-checks-with-plain-v-code): wrap a call in
`$comptime(...)` and the compiler runs ordinary V code and writes the resulting *value* into your
program. That post ended with a limitation: "Type-valued functions ... are outside this feature."

They aren't anymore. An `@[comptime]` function can now return a **type**, and `$comptime(...)`
can be used anywhere a declaration needs one.

```v
@[comptime]
fn word(bits int) type {
	if bits <= 32 {
		return u32
	}
	return u64
}

type Word = $comptime(word(32))

struct Packet {
	data $comptime(word(64))
}
```

`Word` is an alias of `u32`, and `Packet.data` is a `u64`. The function is plain V: an `if`, two
`return`s, and the return type `type`.

The feature landed in two pull requests:
[#34319](https://github.com/vlang/v/pull/34319) added type-returning functions, and
[#34340](https://github.com/vlang/v/pull/34340) added anonymous struct results and a builder for
computed layouts. The reference is the "Returning a type" section of
[`doc/meta.md`](https://github.com/vlang/v/blob/master/doc/meta.md).

Every example below is a complete program. Each was compiled and run with a plain `v run`
on current master, and its assertions pass.

## 1. Types in every declaration position

`$comptime(...)` works where a declaration expects a type: a type alias, a struct field, a
parameter, and a function result.

```v
@[comptime]
fn word(bits int) type {
	if bits <= 32 {
		return u32
	}
	return u64
}

type Word = $comptime(word(32))

struct Packet {
	data $comptime(word(64))
}

fn widen(x $comptime(word(32))) $comptime(word(64)) {
	return u64(x)
}

fn main() {
	p := Packet{
		data: widen(u32(42))
	}
	assert sizeof(Word) == 4
	assert typeof(p.data).name == 'u64'
	println('${sizeof(Word)} ${typeof(p.data).name} ${p.data}')
}
```

Prints `4 u64 42`. Each call is resolved separately, so `word(32)` and `word(64)` give different
types. The generated C contains only the result:

```c
struct main__Packet {
	u64 data;
};
```

`Word` follows the usual rules for a V type alias, so it is interchangeable with `u32`.

## 2. Constants, generics, and nested calls

Arguments can be constants and constant expressions. Type-returning functions can be generic,
take type parameters, and call each other.

```v
const bits = 16 * 4

@[comptime]
fn word(n int) type {
	if n <= 32 {
		return u32
	}
	return u64
}

@[comptime]
fn pick[T](wide bool) type {
	return if wide { word(64) } else { T }
}

type Counter = $comptime(word(bits))
type Small = $comptime(pick[u16](false))
type Large = $comptime(pick[u16](true))

fn main() {
	assert sizeof(Counter) == 8
	assert sizeof(Small) == 2
	assert sizeof(Large) == 8
	println('${sizeof(Counter)} ${sizeof(Small)} ${sizeof(Large)}')
}
```

Prints `8 2 8`. A function can return a named type too, such as `return Packet`.

## 3. Returning a struct

For a fixed layout, return an anonymous struct. In a generic function, the type parameters can be
used in the fields, and each call substitutes its own types.

```v
@[comptime]
fn point_type[T]() type {
	return struct {
		x T
		y T
	}
}

type Point = $comptime(point_type[int]())
type SmallPoint = $comptime(point_type[u16]())

fn main() {
	p := Point{
		x: 20
		y: 22
	}
	assert p.x + p.y == 42
	assert sizeof(SmallPoint) == 4
	println('${p.x + p.y} ${sizeof(SmallPoint)}')
}
```

`Point` has `int` fields and `SmallPoint` has `u16` fields, all from one function. If you export
such a function from a module, put the fields callers need under `pub:`.

## 4. Building a struct in a loop

When the fields themselves are computed, start with `$struct()` and call
`add_field(name, type)`. This is an ordinary value inside an ordinary function, so you can use
`for` loops, conditions, and string interpolation to build it.

```v
@[comptime]
fn record(names []string) type {
	mut s := $struct()
	for name in names {
		s.add_field(name, int)
	}
	s.add_field('label', string)
	return s
}

type Score = $comptime(record(['home', 'away']))

fn main() {
	s := Score{
		home:  2
		away:  1
		label: 'final'
	}
	assert s.home + s.away == 3
	println('${s.label}: ${s.home}-${s.away}')
}
```

Prints `final: 2-1`. Fields keep their insertion order. Field names must be unique V
identifiers.

Generic parameters and interpolated names combine as you would expect:

```v
@[comptime]
fn columns[T](n int) type {
	mut s := $struct()
	for i in 0 .. n {
		s.add_field('c_${i}', T)
	}
	return s
}

type Rgb = $comptime(columns[u8](3))

fn main() {
	px := Rgb{
		c_0: 255
		c_1: 128
		c_2: 0
	}
	assert sizeof(Rgb) == 3
	println('${px.c_0} ${px.c_1} ${px.c_2} (${sizeof(Rgb)} bytes)')
}
```

The C backend sees a normal struct:

```c
struct main__AnonStruct_comptime_0 {
	u8 c_0;
	u8 c_1;
	u8 c_2;
};
```

A field's type can itself come from another type-returning call, so layouts can be nested.

## 5. Mistakes are compile errors

Types only exist while compiling, so a type-returning function cannot be called at runtime:

```v failcompile
@[comptime]
fn word(bits int) type {
	if bits <= 32 {
		return u32
	}
	return u64
}

fn main() {
	t := word(32)
	println(t)
}
```

```text
f1.v:10:7: error: a type-returning function can only be called at compile time
   10 |     t := word(32)
      |          ~~~~~~~~
```

Arguments must be known at compile time. A runtime parameter can't choose its own function's
result type:

```v failcompile
fn widen(n int) $comptime(word(n)) {
	return 0
}
```

```text
f4.v:9:17: error: compile-time evaluation failed: v.eval: unknown variable `n` in `main.<comptime>`
    9 | fn widen(n int) $comptime(word(n)) {
      |                 ~~~~~~~~~~~~~~~~~~
```

And errors in the generated layout are reported with the compile-time call stack, like any other
evaluation failure:

```text
f3.v:10:12: error: compile-time evaluation failed: vmeta: duplicate field `a`
compile-time call stack: main.<comptime> -> main.record
   10 | type Bad = $comptime(record(['a', 'a']))
      |            ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
```

## Why this matters

Until now, choosing a type based on a configuration value meant generics, `$if` branches
duplicated across declarations, or an external code generator. Now the decision is one ordinary
function. The same V you use to compute a lookup table can compute a layout: a word size for a
target, a record with one field per column, a packed pixel format. The program receives plain
types, with no runtime cost and no reflection.

`$comptime` still does not generate arbitrary code. It produces values and, now, types. For
iterating over existing types, V's compile-time reflection (`$for`, `$if`) remains the tool.

## Try it

```sh
v up
v run main.v
```

The full rules are in
[`doc/meta.md`](https://github.com/vlang/v/blob/master/doc/meta.md). If a type you want to compute
doesn't work yet, please [open an issue](https://github.com/vlang/v/issues) with a small example.
