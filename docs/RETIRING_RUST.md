# Self-host bootstrap

Krait is licensed under MITNC-1.0 (`LicenseRef-MITNC-1.0`). The license is **source-available (not OSI-approved open source)**.

This document describes the Go-style static release model, the bootstrap chain, and the parity checklist that retired the Rust host. `crates/` is gone. Each build starts from the previous release's static `krait` binary.

## Go-style static cross-compilation

`krait build --target <target>` accepts Go-style aliases and LLVM triples:

| Alias | Triple | Artifact |
|---|---|---|
| `linux-amd64`, `linux-x86_64` | `x86_64-unknown-linux-gnu` | static Linux executable when a CRT or `lld` is available |
| `linux-amd64` + musl triple | `x86_64-unknown-linux-musl` | static musl executable |
| `linux-arm64`, `linux-aarch64` | `aarch64-unknown-linux-gnu` | aarch64 object, or static executable when a cross linker and matching runtime exist |
| musl ARM64 | `aarch64-unknown-linux-musl` | aarch64 musl object or executable |
| `darwin-arm64`, `macos-arm64` | `aarch64-apple-darwin` | Mach-O object on non-Darwin hosts |

`--static` forces a static link. Standalone Linux executables default to static linking when a static libc/CRT or `lld` static link path is available. If that path is missing, the linker falls back to a dynamic executable and prints a diagnostic. `--dynamic` keeps a conventional shared-libc link. `cdylib` builds stay shared libraries.

A successful static Linux link produces a binary with **zero dynamic shared-library dependencies**:

```text
$ ldd ./krait-app
        not a dynamic executable
$ readelf -d ./krait-app
        There is no dynamic section in this file.
```

## Release artifacts

`krait release` and `scripts/release.sh` write:

- `dist/krait-<version>-<target>.tar.gz` — standalone `krait`, `libkrait_runtime.a`, `LICENSE`, `README.md`
- `dist/krait-selfhost-<version>-<target>.tar.gz` — standalone `krait-selfhost`, `LICENSE`, `README.md`
- `dist/SHA256SUMS` — SHA-256 checksums for those archives

The self-hosted compiler accepts `krait release --out dist --target linux-amd64 --selfhost`. It rebuilds `selfhost/krait.kr`, packs `krait-<version>-<target>.tar.gz` and, with `--selfhost`, `krait-selfhost-<version>-<target>.tar.gz`, and writes `SHA256SUMS` with `sha256sum` or `shasum`. Those archives contain the compiler, `LICENSE`, `README.md`, and a `VERSION` file written from the git tag. The runtime is already linked into the binary, so this path does not ship `libkrait_runtime.a` and does not invoke `crates/`.

`KRAIT_SELFHOST_RELEASE=1 KRAIT_BIN=./krait ./scripts/release.sh` uses that path.

`<target>` is the Go-style name (`linux-amd64`, `linux-arm64`, `darwin-arm64`).

Push a legacy `v0.x.y` tag or a CalVer `vYY.M.N` / `vYY.M.NrcX` tag, for example `v0.1.0` or `v26.12.1rc1`, to run `.github/workflows/release.yml`. That tag is the compiler version. That workflow builds `linux-amd64`, `linux-arm64`, and `darwin-arm64` archives and publishes them with `SHA256SUMS` on a GitHub Release named after the tag (`rcX` tags are marked prerelease). GitHub generates the release notes from the commits since the previous tag.

`workflow_dispatch` builds the same archives without creating a release unless the run is on a `v*` tag.

## Bootstrap chain

1. **Stage 0.** The previous release `krait` compiles `selfhost/krait.kr` to the `stage0` binary.
2. **Stage 1.** `stage0` compiles `selfhost/krait.kr` to C and links that C into `stage1`.
3. **Stage 2.** `stage1` compiles and links `selfhost/krait.kr` into `stage2`.
4. **Stage 3.** `stage2` compiles and links `selfhost/krait.kr` into `stage3`.
5. **Fixed point.** `stage2` and `stage3` must emit identical C for `selfhost/krait.kr`. Darwin uses the same stage2/stage3 compare.
6. **Smoke.** `stage3` compiles, links, and runs `examples/add.kr`, and rejects `examples/type_error.kr`.

Run the chain with a `krait` binary:

```bash
KRAIT_BIN=./krait ./scripts/selfcompile.sh
```

`./scripts/verify-selfhost-bootstrap.sh` does the same after it finds or builds `krait`. `scripts/selfcompile.sh` passes `build`, `--static`, `--emit-c`, and `-o` to the self-hosted driver. The script does not invoke the linker itself, and it does not pass `--runtime`.

CI's `selfhost` matrix (`linux-amd64`, `linux-arm64`, `darwin-arm64`) does not install Rust. `scripts/ci-bootstrap.sh` downloads `krait-selfhost-0.1.10-<target>.tar.gz` from the `v0.1.10` release, checks it against that release's `SHA256SUMS`, runs bootstrap verification, runs the standalone test suite (`scripts/test-selfhost.sh` / `tests/selfhost/run.py`) against the bootstrapped compiler, and runs `scripts/release.sh`.

Override the pin with `KRAIT_BOOTSTRAP_TAG` when a newer release should become the bootstrap compiler.

## Self-hosted driver

`selfhost/krait.kr` is the stage-6 compiler. It accepts the host commands:

```text
krait check <file.kr> [--json] [--telemetry] [--telemetry-out PATH]
krait build <file.kr> [--target T] [--static|--dynamic] [--unproved] [--debug] [--release] [--runtime LIB] [--emit-c OUT.c] [--telemetry] [--telemetry-out PATH] [-o BIN]
krait test <file.kr> [--runtime LIB] [--telemetry] [--telemetry-out PATH] [-o BIN]
krait axioms <file.kr> [--telemetry] [--telemetry-out PATH]
krait prove <file.kr> [--telemetry] [--telemetry-out PATH]
krait release [--out DIR] [--target T] [--selfhost]
```

- `check` prints `ok: <file>` or a host diagnostic, `K0201 <file>:<line>: <message>`, on stderr. An index that is not proved in range is `K0301`. `--json` prints the diagnostic object.
- `build` links when `-o` is set and prints `built <path>`. A type error is `K0201: <message>`. An unproved index is `K0301: <message>`. `--emit-c` writes the C used to compare bootstrap stages.
- `test` builds, runs, and prints `test ok: <file>` when `main` returns 0.
- `axioms` prints the JSON manifest. It compiles the input and records `foreign contract` entries for `extern "C"` declarations (plus `foreign contract: gpu vendor library` for `cublas`, `cuda`, `metal`, or `mps` names), as well as `float_mode:<fn>`, `gpu_kernel:<fn>`, and `callback:<fn>` entries matching the host manifest format, leaving the list empty when none are present.
- The self-hosted driver compiles `selfhost/runtime.kr` and links `selfhost/rt_amd64.s` or `selfhost/rt_arm64.s`. That runtime provides `krait_str_len`, `krait_buf_new`, `krait_exec`, and the other self-host builtins, so a link does not need `libkrait_runtime.a`. `--runtime` still appends an extra archive when one is given, and then the Krait runtime is left out of the link. The link also passes `-lpthread`, `-ldl` (except Apple targets), and `-lm`.
- Fixed-length arrays are part of the subset: arrays of `bool` and the host scalar types, including `[i64; N]`, `[f64; N]`, `[f16; N]`, and `[bf16; N]`, plus literals, indexing, references to those arrays, by-value array parameters, array returns, and whole-array assignment. Struct fields may hold those arrays, an array element may itself be a fixed-length array, and arrays may hold `str`, `Buf`, a struct, or a unit enum. A by-value `[T; N]` parameter copies the argument, so a store in the callee leaves the caller unchanged. A literal `N` is from 1 to 255. An annotated array literal may use integer literals for an integer element type and float literals for a float element type. A by-value array is emitted as a C wrapper struct so the value can be passed, returned, and assigned.
  - A function may declare generic type parameters (`<T>`) as well as several `const` parameters and use those `const` names as array lengths or tensor dimensions. Type parameters are lowered as opaque `void*` values (`void**` when borrowed) for compile-once generics. Each type parameter also receives a `KraitWitness` with the size, alignment, and a drop slot. A call inside a generic function forwards that table. A concrete type argument that is still compiled once passes a static table. Lengths may be const expressions such as `N+1`, `(N+1)`, `N*2`, `2+1`, and `N+M`, as well as `min(a, b)`, `max(a, b)`, and `ceil_div(a, b)` (evaluated on literals, name-validated when symbolic). Unknown const functions and non-positive `ceil_div` divisors are rejected. The call site infers each length from the argument and passes it as a hidden parameter. When the length names more than one const parameter, each of those parameters is passed as the argument's length. A by-value const-generic array argument may be a literal, including a literal whose elements are calls, and a nested call does not drop the inferred length.
  - A block is an expression. `let x: i32 = { 4 }` and `fn main() -> i32 { { let x: i32 = 4; x } }` match the host.
  - Slice parameters `&[T]` and `&mut [T]` accept a reference to a fixed-length array of the same element type. The call passes a pointer to the first element.
  - `forall i in 0..N { body }` is a bool expression. The emitted value is the body, matching the host lowering.
  - A constant index outside a literal length is `K0301`, matching the host (`xs[5]` on `[i32; 4]` is `5 < 4`). A proved `check` or `build` rejects a dynamic index that is not shown to be in range with `K0301`. The constant index `0` is proved for `[T; N]`, matching the host. Assigning `xs[i] = ...` keeps the bounds of `i`, so a later `xs[i]` still uses `requires { i < N }`.
  - The proof accepts `requires { i < N }` or `requires { i < 4 }` for a `usize` index, including the same fact inside `forall`, and a loop `for i in 0..N` whose bound is the array length or tensor dimension. `requires` and `ensures` may repeat in either order. A conjunction keeps the tighter bound, so `i < 4 && i < 5` proves `i < 4`. A disjunction such as `i < 4 || i < 1` leaves the index unproved.
  - Arrays may hold references, so `let xs: [&i32; 1] = [&x]` and `[&mut i32; 1]` construct and pass like the host.
  - `examples/array.kr` and `examples/at.kr` cover proved array indexes. `examples/failing_bounds.kr` is rejected.
- The numeric subset accepts the host integer widths, `f16`, `bf16`, `fp8_e4m3`, `fp8_e5m2`, `f32`, `f64`, float literals, `for i in 0..N`, `x.to::<T>()` for those scalar types and `bool`, `x.is_finite()` / `x.is_nan()` on float types (including reduced floats decoded via `f32`), `&Tensor<T, [B, M, K]>` with multi-index loads and stores, raw pointers `*const T` / `*mut T`, `Simd<T, N>` (emitted as `Kv_<elem>_<lanes>` wrapper structs, supporting `.cast::<T>()` lane-wise conversion), and `DeviceTensor<T, S, D>` (checking device-tag compatibility so cross-device and host-vs-device mismatches reject with `K0201`). `f64` is emitted as C `double`, and `i64` is emitted as C `long long`. A float literal may initialize any of those float types; a named value of a different float type may not. `to::<T>()` converts by numeric value, so `3.9.to::<i32>()` is `3`. Proved builds reject float binary operations inside `#[forbid_nan]` with `K0304` unless `requires` mentions `is_finite` (`--unproved` allows them). Calls to host IO builtins inside `#[gpu_kernel]` are rejected with `K0340`. `#[export(...)]` sets the exported C symbol name. `examples/forbid_nan_scale.kr`, `examples/dot_bf16.kr`, and `examples/matmul_bf16.kr` cover that surface.
- Unit `enum` declarations, `Enum::Variant` literals, and `match` with a variant arm or `_` are accepted. `extern "C"` blocks declare foreign functions as C prototypes. `examples/gpu_dot.kr` checks.
- `--static` adds `-static -fuse-ld=lld`. `--dynamic` leaves the link shared. When `-o` is set and neither flag is given, the link is static.
- An ordinary build passes `-O1` to clang. `--debug` passes `-O0` and keeps runtime checks. `--release` passes `-O3`.
- A native build caches each function object under `.krait-cache/obj`, or under `--cache-dir`. The cache key is the preamble, the function text, the optimization level, and the target. An unchanged function keeps its object, and the link uses the cached objects. Cache misses compile in parallel. `KRAIT_JOBS` sets that limit; otherwise the compiler uses the CPU count, up to 16. `--telemetry` prints collect, emit, object-cache, clang, and link timings on stderr. `--telemetry-out PATH` writes that report to a file. `check`, `prove`, `test`, and `axioms` accept both flags. The default build does not read the clock.
- `scripts/bench-edit-latency.py` times a cold `--debug` build and an incremental rebuild after a one-function edit. CI runs that measurement. The Phase 1 target is under 100 ms from edit to binary. Missing the target is reported and does not fail the run.
- `--target` accepts the same Go-style aliases and musl, GNU, and Darwin triples as the host table above. Any other value is forwarded to `clang` unchanged.
- A proved build drops an overflow, division, or bounds check whose bounds were discharged, and rejects the rest with `K0302`, `K0303`, or `K0301`. A name assigned in a loop loses its initializer bounds. A `while` condition `name < LIMIT`, `name <= LIMIT`, `name > LIMIT`, or `name >= LIMIT` restores that bound for the body, so `step = step + 1` inside `while step < 40` discharges. An increment whose condition does not bound the name is still `K0302`. `--unproved` and `--debug` keep those checks as calls to `krait_panic_overflow` or `krait_panic_bounds`. An `--unproved` array index is an lvalue, so `w[0] = ...` compiles.
- A parse error (`expect` mismatch) is `K0001`, a missing `mod name;` file is `K0002`, duplicate function definitions are `K0101`, and unresolved names are `K0102`. Inline `mod name { ... }` modules are accepted, including a struct, enum, or function declared in the module. Two live named borrows of one place conflict with `K0402` when either is mutable, and an assignment to a borrowed place is `K0403`. Temporary borrows check those loans and do not create new ones. Unused owned linear values (`Buf`, `Tensor`, `DeviceTensor`, excluding `_`) are rejected with `K0502`, and using or consuming a moved linear value is rejected with `K0501`.
- The unit type `()` is accepted on function returns, parameters, and `let` bindings. A unit `main` runs and returns 0. The never type `!` is accepted on function returns (lowered to C `void`) and coerces to any expected type.
- Identical string literals share one object, so `"a" == "a"` and `"a" != "a"` match the host. `==` and `!=` on `str` compare those object pointers.
- A reference to an array literal, or to another by-value array temporary, materializes that array for the enclosing block, so `first(&[4])` and `first(&[buf_new()])` match the host.
- `exec(path, args)` is the runtime call that runs `clang`. `args` is a `Buf` of NUL-separated arguments.
- The positional form `<in.kr> <out.c>` still writes C, so earlier invocations keep working.

Every release is produced by the self-hosted compiler, bootstrapped from the previous release's static `krait` binary.

## Parity checklist

The self-hosted compiler in `selfhost/krait.kr` covers the following:

- [x] Lex, parse, module load, type check, and C/LLVM emission for the documented language surface
- [x] `examples/add.kr` compiles and returns 0
- [x] `examples/type_error.kr` is rejected
- [x] Three-stage bootstrap reaches a stage2/stage3 fixed point
- [x] `--target` and `--static` are accepted and passed through to the backend or linker
- [x] Go-style aliases and musl/gnu/darwin triples resolve to the same matrix as the host
- [x] Static Linux executables have no `NEEDED` entries
- [x] `krait check`, `krait build`, `krait test`, and `krait axioms` exist with host-compatible diagnostics
- [x] Proved vs `--unproved` builds preserve the host safety model
- [x] Runtime ABI (`libkrait_runtime`) is either emitted by the self-hosted compiler or replaced by a Krait runtime
- [x] Release archives and `SHA256SUMS` can be produced without invoking `crates/`
- [x] CI runs `scripts/verify-selfhost-bootstrap.sh` and `scripts/release.sh` using only the previous static `krait` binary

`crates/` has been removed. Future releases build from the prior static `krait` binary. Planned work that is still open is listed in [REMAINING.md](REMAINING.md).

## Post-retirement compiler work

These items are implemented in `selfhost/`:

- **Direct LLVM IR emission**: `--emit-llvm` runs `selfhost/ll.kr` by default and falls back to `clang -S -emit-llvm` when `--emit-c` is also requested or the direct emitter declines a construct. `--emit-llvm-direct` requires the direct emitter. File modules `mod name;` are concatenated, and `name::item` calls are rewritten to `item`.
- **Monomorphized generics**: `selfhost/mono.kr` instantiates top-level generic functions from explicit turbofish arguments and from inferred argument and expected types. A call whose type arguments cannot be inferred is `K0201`. `#[specialize]` emits `name_specialized_...` clones.
- **SMT contracts**: proved builds send integer `requires`/`ensures` goals to Z3, or to CVC5 with `--solver cvc5`. Goals may use `+`, `-`, `*`, `/`, `%`, a bounded `forall`, array indexing, `f32`/`f64` comparisons, arithmetic, `is_finite`, and `is_nan`, a counted `while` loop that increments by one, a counted `for` loop that stores `index + 1`, and a `while` whose `invariant` clause is preserved by assignments of the form `name = expr`. A goal the solver does not return as unsat is `K0320`. `krait prove` runs the same check. `krait prove --deep` uses that Tier 1 result. A proved result is cached per verification condition and solver, in `.krait-cache` or `--cache-dir`.
- **`FnAttrs`**: `#[total]` rejects host IO, recursion, and `while` loops with `K0305`. `#[specialize]` drives the specialized clones. `#[grad]` on an `f32` arithmetic function emits `name_grad0`, `name_grad1`, and so on. A non-`f32` `#[grad]` function is `K0330`, and an unsupported body is `K0331`.
- **Tier 3 surface**: `--crate-type cdylib` links a shared library and emits C ABI exports plus boundary wrappers. `#[gpu_kernel]` builds write `.ptx` and `.metal` files lowered from the kernel body. `krait mutate` flips the first `+` and expects the proved check to fail. `krait lsp` answers `initialize`, stays alive on a stdio pipe, rechecks a document on `textDocument/didChange`, clears diagnostics on `textDocument/didClose`, publishes diagnostics with the goal status, and answers hover, definition, references, implementation, document symbols, workspace symbols, pull diagnostics, and completion. `krait pkg` reads `krait.toml` and writes `krait.lock`, including resolved path dependencies and git modules fetched at a tag. An `async fn` with up to four integer, `bool`, float, enum, unit, raw pointer, ref, struct, array, SIMD, mapped slice, `str`, or `Buf` parameters and an integer, `bool`, float, enum, unit, raw pointer, struct, array, SIMD, mapped slice, `str`, or `Buf` result returns a `Future` and captures the arguments. A captured reference keeps its borrow for the rest of the caller. Fixed-length array references, SIMD references, tensor references, slice references, and const-generic array values and references are accepted as parameters. A slice reference carries its length. An `async fn` may take a by-value `Tensor` and return a by-value `Tensor`, a const-generic array, or a reference to an integer, `bool`, float, enum, unit, struct, `str`, `Buf`, fixed-length array, const-generic array, SIMD value, tensor, slice, or DeviceTensor. A returned slice carries the length of the first slice parameter. By-value slices `[T]` are accepted as parameters and results. A by-value slice carries its length, and a fixed-length array or a slice reference may be passed to it. Raw pointers to arrays, SIMD, tensors, and slices are accepted as parameters and results. `pin` returns a linear `PinnedFuture`, and `block_on` runs that pinned future and returns that result. `map_open`, `map_len`, and `map_try_u8` read a mapped file; a fault or an out-of-range index returns `-1`. `map_lock`, `map_unlock`, and `map_advise` operate on that mapping, and `read_direct` reads a file with direct IO. `map_seal` copies the mapping into a sealed private mapping, and `map_u8` reads a sealed mapping directly. `MappedSlice` is read with `slice_try_u8`. Indexing a `MappedSlice` is rejected. `slice_seal` returns a `SealedSlice`, which allows indexing. `slice_try_copy` copies a slice into a `Buf` and returns `-1` on a fault. `fault_enter` and `fault_leave` bound a fault scope for `slice_u8`. A fault outside that scope aborts with `mapped file fault`. `slice_iter` starts a fault-aware walk, and `slice_next` returns the next byte, `-2` at the end, or `-1` on a fault. `lock_enter` and `lock_leave` enforce increasing lock levels.
