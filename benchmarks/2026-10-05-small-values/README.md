# Smaller V values: benchmark data

These measurements accompany `2026-10-05 Smaller maps, interfaces, and options in V.md`.

`results.json` contains the machine description, compiler versions, flags, all measured runs,
layout sizes, median peak RSS, and the observed ranges. `checkpoints.json` identifies the exact
before/after commits. Each pair consists of adjacent commits; pairs have different baselines.
`toolchain.json` records the bootstrap seeds and TinyCC binary hash. `raw/` retains the
original `/usr/bin/time -l` reports, including warm-ups.

`layout.v` checks the storage occupied by a map, an ordinary interface, `?u64`, and `?string`.
`layouts.json` records those V3 layouts at all six source checkpoints. The classic interface
figures in the article come from the interface change's regression tests and PR description.
`option_records.v` creates five million records, touches every record, reads every value, and
checks the resulting sum. Its records contain one `?u64` field.

## Reproduce

Requirements: macOS, Python 3, TinyCC, Apple Clang, Git, and the V source repository.
The memory tool is macOS `/usr/bin/time -l`; its maximum resident set size is reported in bytes.

Create four detached V worktrees next to `measure.py`: `interface-before`, `interface-after`,
`option-before`, and `option-after`, at the commits in `checkpoints.json`. Build each compiler
from that worktree's sources and rebuild it with:

```sh
env -u VEXE -u VFLAGS -u VOSARGS -u VROOT ./v \
  -no-parallel -nocache -gc none -prealloc -cc tcc self
```

Historical revisions can require a matching bootstrap compiler or VC snapshot. The initial
seeds came from `v.c` in [vlang/vc][vc], at these commits:

| Pair | VC seed commit |
| --- | --- |
| Interface | `4a1ba4d772f19c2752c9850d3b5421c71f54a4d6` |
| Option / Result | `9d59c143b6a68fc179d8b9f8eabe43e326653e16` |

Those seeds were compiled with Apple Clang at `-O0` and used to build a compiler from each
worktree's sources. The measured compilers were then rebuilt with the TinyCC command above.
Use the same TinyCC artifacts within each pair. A compiler merely copied from another
revision is not a valid before/after compiler; it must rebuild from the measured sources.
Some older TinyCC-built revisions print a blank commit hash in `./v version`; the source
commit and binary SHA-256 are recorded independently.

[vc]: https://github.com/vlang/vc

From this directory, run:

```sh
python3 measure.py
```

The script validates source commits and clean tracked files, records compiler versions and
binary hashes, checks layouts, then runs each command once to warm up and three more times
for measurement. The order of the four checkpoints reverses each iteration and benchmark
commands run sequentially. The compiler workload builds a runnable `cmd/v` executable and
checks its version after every build. Both the benchmark compilers and their output use
TinyCC, with no optimization flags.
This matches the development self-build toolchain on Apple Silicon; the explicit
`-no-parallel` flag makes the V compilation stages serial.

The Option record programs use `-gc none -cc clang -cflags -O1` without `-prealloc`. Their
three measured runtime samples follow an unrecorded warm-up for each side.
The Option pair includes the Result union and compact `IError` changes from the same commit;
its compiler RSS difference is not an Option-only measurement.

The original machine also ran unrelated background work. The article reports RAM, without
making build-time or runtime-speed claims from these samples.

The two map commits in `checkpoints.json` document the independently verified layout change.
The immediate post-map snapshot could not self-build in this setup: its bootstrap fallback
required a missing `vc/v.c`. It is excluded from compiler RSS measurements. No map-only
compiler RAM saving is claimed.

`period_overall` compares the September 9 interface parent with the September 30 Option
commit. This comparison includes other changes to the compiler and its source tree,
including arena page reclamation and removal of the V1 compatibility compiler. It does
not isolate the three representation changes, and the per-change savings must not be added.
