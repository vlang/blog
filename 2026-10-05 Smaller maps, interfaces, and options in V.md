We recently made three of V's most common value representations much smaller: maps, interfaces,
and Options. On 64-bit targets, a map value now fits in one pointer, an ordinary interface fits
in two machine words, and an Option no longer reserves space for an error it cannot contain.

These changes matter anywhere values are embedded in structs, collected in arrays, or passed
between functions. V itself is one such application: its compiler creates many maps and moves
large amounts of type and syntax information through memory.

## How much smaller?

The numbers below describe the value stored directly in a variable, struct, or array element.
They include alignment and padding, but exclude any separately allocated data.

| Representation on a 64-bit target | Before | After | Smaller by |
| --- | ---: | ---: | ---: |
| Map value, V3 C backend | 144 bytes | 8 bytes | 94.4% |
| Ordinary interface, classic C backend | 24 bytes | 16 bytes | 33.3% |
| Ordinary interface, V3 C backend | 32 bytes | 16 bytes | 50.0% |
| `?u64`, V3 C backend | 64 bytes | 16 bytes | 75.0% |
| `?string`, V3 C backend | 80 bytes | 32 bytes | 60.0% |

The before/after columns describe each individual change. The Option baseline already includes
the smaller interface header. An ordinary interface here means one without declared fields.
Interfaces with fields need additional storage. V3 is V's newer compiler; the two interface
rows reflect the different layouts of the classic compiler and V3 before the change.

## Maps: one pointer per value

Previously, each map value carried its bookkeeping directly: key and value sizes, hash-table
metadata, the dense key/value array, callback pointers, and the entry count. That made the
map's inline representation large even though its entries already lived elsewhere.

The new representation moves that bookkeeping behind a pointer. The value itself is just
8 bytes on a 64-bit target. A struct containing a map becomes smaller, and an array or another
map containing map values has much smaller elements.

This does not mean a populated map uses only 8 bytes. Its internal metadata, keys, values,
and hash-table storage still occupy memory. Moving metadata to the heap can also add
allocation overhead. The benefit depends on how an application stores and copies map values.

The implementation and regression tests are in
[the map change](https://github.com/vlang/v/pull/28466).

## Interfaces: two machine words

An interface needs to identify a concrete object and dispatch its methods. Previously, the
classic C backend stored the object pointer, a runtime type tag, and a method-table pointer
separately. The new layout combines type information and method dispatch through a shared
interface-table entry, leaving two pointers in each value.

V3 uses a different dispatch mechanism. It packs its runtime type tag and boxed-ownership
flag into a single metadata word beside the object pointer. That reduces its ordinary
interface header from 32 to 16 bytes.

The concrete object still has its own storage. Smaller interface headers improve the density
of collections of interface values; they do not shrink every object those values reference.
See [the interface change](https://github.com/vlang/v/pull/28451).

## Options: a value or none

An Option, `?T`, represents a value or `none`. A Result, `!T`, represents a value or an error.
Options previously retained an error field despite that distinction. We removed it.

Conceptually, the new C layout for `?u64` is:

```c
struct OptionU64 {
    bool ok;
    uint64_t value;
};
```

After alignment, that occupies 16 bytes rather than 64. Before both the interface and Option
changes, the same wrapper occupied 80 bytes; together, those changes made it 80% smaller.
Five million such records need about 76.3 MiB of inline storage rather than 305.2 MiB:
a calculated saving of 228.9 MiB, before allocator overhead or any other application data.

Results still carry errors. Their value and error now share storage in a tagged union,
and `IError` dispatches through its concrete object instead of duplicating message and code
fields in the interface value.

There is a source-level consequence: an Option's `or` block no longer introduces an implicit
`err`. Use a Result when callers need error details. See
[the Option change](https://github.com/vlang/v/pull/29151) and
[the Option and Result documentation][option-docs].

[option-docs]: https://github.com/vlang/v/blob/54e680a/doc/docs.md#optionsresults-and-error-handling

## How much RAM does compiling V save?

The Option/Result change reduced median peak RAM in a full V compiler build by **53.0 MiB
(2.1%)**. We compared the change with its immediate parent, using the same build settings. This
commit includes the compact Result and `IError` layouts, so the compiler figure covers that
whole change.

| Compiler change | Before peak RSS | After peak RSS |
| --- | ---: | ---: |
| Interface header | 2,303.8 MiB | 2,296.7 MiB |
| Option / Result | 2,546.2 MiB | 2,493.1 MiB |

The interface median was 7.1 MiB lower (0.3%), but the observed ranges overlap: 2,295.1–2,303.9
MiB before and 2,296.3–2,297.4 MiB after. That small difference is within the observed
variation. The Option/Result ranges were 2,545.9–2,546.2 MiB before and 2,493.1–2,493.2 MiB
after.

The large gain appears in the Option record workload: five million records reduced median peak
RAM from **306.8 MiB to 77.8 MiB**, saving **228.9 MiB (74.6%)**. Every record was written and
read, and both programs produced the same verified checksum. That agrees with the calculated
reduction in inline storage.

An additional comparison across September 9–30 measured 2,303.8 → 2,493.1 MiB, an increase of
8.2% in this configuration. Those snapshots include many other compiler and source changes,
including arena page reclamation and removal of the V1 compatibility compiler. This period
comparison cannot isolate the three layout changes, and the per-change savings must not be added
together.

## Reproducing the measurements

The compiler measurements use an Apple M5 Max with 128 GiB of RAM, macOS 26.5, and the same
bundled TinyCC in every checkout. Both the compilers being measured and their output use
the same development build settings. The measured workload is a full build of `cmd/v`:

```sh
/usr/bin/time -l ./v -no-parallel -nocache -gc none -prealloc \
  -cc tcc -o bench-output cmd/v
```

Each compiler was rebuilt from its checked-out sources before measurement. Each checkpoint
gets one warm-up and three measured builds. The order reverses between rounds, commands run
sequentially, and every resulting compiler must run and report its version. Peak resident
set size comes from macOS `/usr/bin/time -l`, which reports bytes; tables convert to MiB.

The Option record programs use the same before/after commits, with Apple Clang 21 at `-O1`,
`-gc none`, and no preallocation arena. Each program allocates five million records, writes
every record, reads every value, and checks the sum. It also gets one warm-up and three
measured runs. The machine ran unrelated background work, so these runs make no speed claim.

The [benchmark directory][benchmarks] contains the source probes, runner, exact commits,
compiler hashes, raw measurements, medians, and observed ranges. The immediate post-map
historical snapshot could not self-build in this setup, so we verified its layout separately
and make no claim about compiler RSS saved by the map change alone.

[benchmarks]: https://github.com/vlang/blog/tree/main/benchmarks/2026-10-05-small-values
