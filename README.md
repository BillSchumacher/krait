# Krait

Krait is a verified systems language with machine-learning numerics built in. You write `.kr`. The compiler proves the shapes, the borrows, and the bounds, then hands you a binary.

The compiler in this repository is [`selfhost/krait.kr`](selfhost/krait.kr). It compiles itself, emits C, and links a native binary. Bootstrap starts from the previous release binary. The retirement checklist is [docs/RETIRING_RUST.md](docs/RETIRING_RUST.md).

```kr
fn add(a: i32, b: i32) -> i32
    requires { a >= 0 && a <= 1000 && b >= 0 && b <= 1000 }
    ensures { true }
{
    a + b
}
```

```bash
krait build examples/add.kr --target linux-amd64 --static -o /tmp/add
/tmp/add
```

## Learn

The how-to guide is [docs/learn/README.md](docs/learn/README.md). It teaches the language from complete programs under `examples/learn/`, including the diagnostics a failed check reports. [docs/learn/train.jsonl](docs/learn/train.jsonl) stores the same programs as instruction and completion pairs for training a model that writes Krait. `python3 scripts/build_pages.py --out site` builds the same guide for GitHub Pages.

## License

Krait is licensed under the **MIT + NO CLAUDE License (MITNC-1.0)**, SPDX identifier `LicenseRef-MITNC-1.0`. MITNC means **MIT No Claude**: MIT-style terms for everyone except Anthropic, PBC, its affiliates, crawlers, training and evaluation pipelines, products, and models including Claude and Claude Code.

This license is **source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5)**.

See [LICENSE](LICENSE). Programs written in Krait are not restricted by this license.

## Where the ideas come from

Krait keeps the verification goals of Anthropic's Rattle research preview and cites the papers Rattle published, including Rust MIR, Polonius, RustBelt, Iris, Swift generics, CompCert, IEEE 754, and FIPS 180-4.

It also cites the SMT, Hoare/Dijkstra, LLVM, numeric-format, `mmap`, autodiff, C11 atomics, GPU ISA, and Go target-name sources that Rattle left out and that this repository uses. The list is [docs/RELATED_WORK.md](docs/RELATED_WORK.md).

## Targets

| Name | Triple | What you get |
|---|---|---|
| `linux-amd64` | `x86_64-unknown-linux-gnu` | Native x86-64 Linux |
| `linux-arm64` | `aarch64-unknown-linux-gnu` | Native ARM64 Linux |
| `darwin-arm64` | `aarch64-apple-darwin` | Native ARM64 macOS |
| `linux-amd64-musl` | `x86_64-unknown-linux-musl` | Static musl x86-64 |
| `linux-arm64-musl` | `aarch64-unknown-linux-musl` | Static musl ARM64 |

## Build

Clang, and a previous `krait` release binary. CI pins that bootstrap compiler at `v0.1.11`.

```bash
KRAIT_BIN=./krait ./scripts/selfcompile.sh
KRAIT_BIN=/tmp/krait-selfhost-bootstrap/stage3 ./scripts/test-selfhost.sh
```

## Commands

```bash
krait check examples/at.kr
krait check examples/matmul_bf16.kr --json
krait build examples/matmul_bf16.kr -o /tmp/matmul_bf16
krait build examples/matmul_bf16.kr --unproved -o /tmp/matmul_bf16_debug
krait build examples/add.kr --target aarch64-unknown-linux-gnu --emit-llvm
krait build examples/add.kr --target aarch64-apple-darwin --emit-llvm
krait build examples/add.kr --target linux-amd64 --static -o /tmp/add
krait release --out dist --target linux-amd64 --selfhost
krait test examples/add.kr
krait axioms examples/matmul_bf16.kr
krait prove examples/add.kr
krait build examples/dot_bf16.kr --crate-type cdylib -o /tmp/libkrait_dot_bf16.so
python3 python/tests/test_bf16_kernel.py
```

- `krait check` type-checks, borrow-checks, and discharges proof obligations.
- `krait build` emits a native binary. Proved builds drop bounds and overflow checks that were discharged. `--unproved` and debug builds keep the checked panics, so safe code stays memory-safe. An ordinary build asks clang for `-O1`. `--debug` asks for `-O0`, and `--release` asks for `-O3`. A native build caches each function object under `.krait-cache/obj`, or under `--cache-dir`, and reuses an object when the preamble, the function text, the optimization level, and the target match. Cache misses compile in parallel. `KRAIT_JOBS` sets that limit; otherwise the compiler uses the CPU count, up to 16. `--telemetry` prints phase timings on stderr, and `--telemetry-out` writes the same report to a file. A build without those flags does not read the clock. `scripts/bench-edit-latency.py` measures edit-to-binary latency for an incremental `--debug` rebuild. The Phase 1 target is under 100 ms; the script reports whether that target was met.
- `krait test` builds a `.kr` file and runs it. `main` returns `0` on success. Directory runs default to parallel child workers (`--jobs`, `KRAIT_JOBS`) and accept `--shard K/N`.
- `krait axioms` prints the axiom manifest.
- `krait prove` discharges integer `ensures` clauses with Z3, or with CVC5 when `--solver cvc5` is set. Those clauses may use `+`, `-`, `*`, `/`, `%`, a bounded `forall`, array indexing, `f32`/`f64` floating-point goals, a counted `while` loop, a counted `for` loop, and a `while` with an `invariant` clause. `krait prove --deep` uses that same Tier 1 check. A proved non-trivial `ensures` clause needs `z3` or `cvc5` on `PATH`. A proved result is cached under `.krait-cache`, or under `--cache-dir`, and reused when the solver and the verification condition match.
- `krait pkg` reads `krait.toml` and writes `krait.lock` with the package name and compiler. A package version is the git tag on that checkout. `krait.toml` stores the package name and does not store a version. A `[dependencies]` table lists a path dependency as `name = "path"` and a git module as `"github.com/example/core" = "^1.2.0"` (exact tags and SemVer ranges with optional `-rc.N`). A path contains `/` or starts with `.`. `krait pkg` fetches a git module at a matching tag, using `https://` plus the module path, or `KRAIT_PKG_ROOT` when that directory holds the module repos. The lock records each resolved package name, tag, commit, SHA-256 of the tagged files, and path, including transitive dependencies. A later `krait pkg` rejects a cached git package whose SHA-256 no longer matches the lock. `krait pkg --warn` prints that mismatch as a warning and continues. A path dependency is a local package and may be edited. A missing manifest, a missing tag, a dependency cycle, or two versions of one package name is an error. `krait lsp` speaks LSP on stdin and stdout and stays alive until the client closes the pipe. `initialize` names `krait-lsp` and advertises hover, definition, references, implementation, document symbols, workspace symbols, and pull diagnostics. `textDocument/didOpen` and `textDocument/didChange` publish a diagnostic whose message is the goal status and the obligation, and `textDocument/didClose` clears that diagnostic. Hover returns the `fn` signature line. Definition, references, and symbols use a reduced identifier scan. Completion returns the function names in the open document.
- Generic calls may omit turbofish when the argument types or the expected type determine the type arguments. A compile-once generic function receives a witness table for each type parameter, with the size, alignment, and a drop slot. A generic call forwards the caller's table, and a concrete type argument passes a static table. `#[specialize]` emits `name_specialized_...` clones. `#[grad]` on an `f32` arithmetic function emits scalar derivatives named `name_grad0`, `name_grad1`, and so on.
- `map_open`, `map_len`, and `map_try_u8` read a mapped file. `map_try_u8` returns `-1` when the index is out of range or the mapping faults. `map_lock` and `map_unlock` pin and unpin the current mapping. `map_advise` takes `0` for will-need, `1` for sequential, `2` for random, and `3` for dont-need. `read_direct` reads a file with `O_DIRECT` when the platform allows it. `map_seal` copies the current mapping into a sealed private mapping. `map_u8` reads a sealed mapping and returns `-1` when the mapping is not sealed or the index is out of range. `map_slice` returns the current mapping as a `MappedSlice`. `slice_try_u8` reads that slice and returns `-1` on a fault or an out-of-range index. Indexing a `MappedSlice` is a compile error. `slice_seal` returns a `SealedSlice`, and a `SealedSlice` may be indexed. `slice_try_copy` copies a slice into a `Buf` and returns `-1` on a fault. `fault_enter` starts a fault scope, `slice_u8` reads inside that scope, and `fault_leave` returns `1` when a fault happened. A `slice_u8` fault outside that scope aborts with `mapped file fault`. `slice_iter` starts a walk of the current slice. `slice_next` returns the next byte, `-2` at the end, or `-1` on a fault. An `async fn` with up to four integer, `bool`, float, enum, unit, raw pointer, ref, struct, array, SIMD, mapped slice, `str`, or `Buf` parameters and an integer, `bool`, float, enum, unit, raw pointer, struct, array, SIMD, mapped slice, `str`, or `Buf` result returns a `Future` and captures the arguments. A captured reference keeps its borrow for the rest of the caller. Fixed-length array references, SIMD references, tensor references, slice references, and const-generic array values and references are accepted as parameters. A slice reference carries its length. An `async fn` may take a by-value `Tensor` and return a by-value `Tensor`, a const-generic array, or a reference to an integer, `bool`, float, enum, unit, struct, `str`, `Buf`, fixed-length array, const-generic array, SIMD value, tensor, slice, or DeviceTensor. A returned slice carries the length of the first slice parameter. By-value slices `[T]` are accepted as parameters and results. A by-value slice carries its length, and a fixed-length array or a slice reference may be passed to it. Raw pointers to arrays, SIMD, tensors, and slices are accepted as parameters and results. `pin` returns a linear `PinnedFuture`, and `block_on` runs that pinned future and returns that result. `lock_enter` and `lock_leave` reject a lock level that is not higher than the level already held.
- `krait build --target linux-amd64 --static` emits a self-contained static Linux binary. Go-style aliases (`linux-amd64`, `linux-arm64`, `darwin-arm64`) and musl triples are accepted.
- `krait release` writes versioned archives and `SHA256SUMS` under `dist/`. The self-hosted compiler's `release` command does this without invoking `crates/`. See [docs/RETIRING_RUST.md](docs/RETIRING_RUST.md).
- Push a `v*` tag. That tag is the compiler version. [`.github/workflows/release.yml`](.github/workflows/release.yml) builds `linux-amd64`, `linux-arm64`, and `darwin-arm64` and attaches them to a GitHub Release named with that tag. The notes are generated from the commits since the previous tag. The host archive includes `libkrait_runtime.a`. An untagged checkout names a local release archive with the short commit.

NaN is allowed unless you say otherwise. `#[forbid_nan]` demands a proof that the float operations in that function do not produce one.

## The compiler, written in Krait

Build the stage-6 compiler, then let it compile and link a program:

```bash
krait build selfhost/krait.kr --unproved --static -o /tmp/kraitc
/tmp/kraitc check examples/add.kr
/tmp/kraitc build examples/add.kr --target linux-amd64 --static --emit-c /tmp/add.c -o /tmp/add
/tmp/kraitc test examples/add.kr -o /tmp/add
/tmp/kraitc axioms examples/add.kr
```

`selfhost/krait.kr` speaks the host commands: `krait check`, `krait build`, `krait test`, `krait axioms`, and `krait prove`. It also accepts fixed-length arrays of the host scalar types, including by-value array parameters, array returns, whole-array assignment, struct array fields, nested arrays, arrays of structs, `[str; N]`, `[Buf; N]`, arrays of unit enums, and by-value const-generic array parameters, including array literals whose elements are calls, several `const` parameters, the host scalar types including `i64`, `f16`, `f64`, and `bf16`, `to::<T>()` between those scalar types, `for` loops, borrowed tensors, unit `enum` values, `match`, `extern "C"` blocks, inline `mod name { ... }` modules, the unit type `()`, identical string literals that share one object, references to array literals, arrays of references, proved `xs[0]` on `[T; N]`, `forall` in `requires` and as a bool expression, const-expression array lengths such as `N+1` and `N+M`, block expressions, slice parameters `&[T]`, and by-value slices `[T]`, as in `examples/array.kr`, `examples/at.kr`, `examples/forbid_nan_scale.kr`, `examples/dot_bf16.kr`, `examples/matmul_bf16.kr`, and `examples/gpu_dot.kr`.

`check` prints `ok: <file>` or `K0201 <file>:<line>: <message>`. An index that is not proved in range, including a constant index outside a literal length, is `K0301`. `build` prints `built <path>` or `K0201: <message>`. `test` prints `test ok: <file>`. `axioms` prints the JSON manifest. `--json` on `check` prints the same diagnostic object as the host.

The driver compiles the Krait runtime in `selfhost/runtime.kr` and links `selfhost/rt_amd64.s` or `selfhost/rt_arm64.s`, so `--runtime` is an optional extra archive rather than a required `libkrait_runtime.a`. `--target` accepts the same Go-style aliases and triples as the host, and any other value is passed through to `clang`. `--static` adds `-static -fuse-ld=lld`. `--dynamic` keeps a shared libc. `--emit-c` writes the C file used for the fixed-point compare.

A proved `build` drops an overflow, division, or bounds check whose bounds were discharged, and rejects the rest with `K0302`, `K0303`, or `K0301`. A loop assignment drops the initializer bounds of the written name, so an unproved increment is `K0302`. `--unproved` and `--debug` keep those checks as calls to `krait_panic_overflow` or `krait_panic_bounds`, and an unproved array index can be stored through. A missing module is `K0002`. Conflicting named borrows are `K0402`, and an assignment while borrowed is `K0403`. The older `<in.kr> <out.c>` form still compiles.

From a release tarball:

```bash
KRAIT_BIN=./krait ./scripts/selfcompile.sh
```

CI downloads the `v0.1.11` self-hosted binary across `linux-amd64`, `linux-arm64`, and `darwin-arm64`, runs bootstrap verification and the standalone test suite, plus `scripts/release.sh`, without cargo:

```bash
./scripts/ci-bootstrap.sh
```

`scripts/selfcompile.sh` passes those flags to the driver. It does not invoke the linker itself. Stage 2 and stage 3 must emit the same C.

## Layout

- `selfhost/` — the Krait compiler, including `krait.kr`, `link.kr`, and the runtime
- `scripts/selfcompile.sh` — the bootstrap from a previous `krait` binary through a stage2/stage3 fixed point
- `scripts/ci-bootstrap.sh` — download the pinned release binary, bootstrap, test, and package
- `tests/selfhost/` — the standalone compiler suite
- `examples/` — sample programs
- `examples/learn/` — programs used by the learning guide
- `docs/learn/` — how-to lessons and the training corpus
- `python/krait_runtime` — a thin ctypes wrapper over the proved C ABI
- `docs/REMAINING.md` — planned compiler work that is still open, in implementation order
- `plugins/krait/` — Grok Build plugin with `.lsp.json` and the diagnostic skill
- `.grok/lsp.json` — project language-server config so Grok Build starts `krait lsp` for `.kr` files

## In the tree

- `examples/at.kr` — a bounds-check-free accessor, `requires { i < N }`
- `examples/matmul_bf16.kr` — verified `bf16` matmul with const-generic shapes
- `examples/forbid_nan_scale.kr` — a `#[forbid_nan]` numeric function
- `examples/failing_bounds.kr` — a missing bounds proof, returned as a JSON counterexample
- `examples/dot_bf16.kr` — a proved `bf16` dot kernel exported as a stable C ABI `cdylib`
- `examples/gpu_dot.kr` — a `#[gpu_kernel]` dot product with a cuBLAS contract
- `examples/tiny_transformer.kr` — a tiny transformer-style trainer that prints `cpu_loss_decreased`
- Grok Build reads `.grok/lsp.json` in this repository. Install `plugins/krait` when working in another tree. `krait` must be on `PATH`. Passive diagnostics need that config. The `lsp` tool also needs `GROK_LSP_TOOLS=1` or `[features] lsp_tools = true`.
- `selfhost/krait.kr` — the compiler driver. `selfhost/link.kr` turns `--target` and `--static` into the `clang` arguments
- `selfhost/runtime.kr` — the runtime linked into every self-hosted binary
- `tests/selfhost/run.py` — the standalone suite run by `scripts/test-selfhost.sh`
