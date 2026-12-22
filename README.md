# Krait

Krait is a verified systems language with machine-learning numerics built in. You write `.kr`. The compiler proves the shapes, the borrows, and the bounds, then hands you a binary.

The Rust compiler in this repository already covers [Phases 1–3](docs/SPEC.md): a decidable shape solver, SMT proofs through Z3 and CVC5, an LLVM backend, SIMD and float modes, `mmap`, proved `cdylib` exports, reverse-mode autodiff, GPU lowering to PTX and Metal, and release monomorphization.

The Krait compiler in [`selfhost/krait.kr`](selfhost/krait.kr) now compiles itself and links the C it emits. Rust stays the bootstrap host until that compiler matches it. The checklist is [docs/RETIRING_RUST.md](docs/RETIRING_RUST.md).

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

Rust 1.83+, LLVM/Clang 18, Z3, and optionally CVC5.

```bash
cargo build --workspace
cargo test --workspace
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
krait build examples/dot_bf16.kr --crate-type cdylib -o /tmp/libkrait_dot_bf16.so
python3 python/tests/test_bf16_kernel.py
```

- `krait check` type-checks, borrow-checks, and discharges proof obligations.
- `krait build` emits a native binary. Proved builds drop bounds and overflow checks that were discharged. `--unproved` and debug builds keep the checked panics, so safe code stays memory-safe.
- `krait test` builds a `.kr` file and runs it. `main` returns `0` on success.
- `krait axioms` prints the axiom manifest.
- `krait build --target linux-amd64 --static` emits a self-contained static Linux binary. Go-style aliases (`linux-amd64`, `linux-arm64`, `darwin-arm64`) and musl triples are accepted.
- `krait release` writes versioned archives and `SHA256SUMS` under `dist/`. The self-hosted compiler's `release` command does this without invoking `crates/`. See [docs/RETIRING_RUST.md](docs/RETIRING_RUST.md).
- Push a `v*` tag that matches the workspace version. [`.github/workflows/release.yml`](.github/workflows/release.yml) builds `linux-amd64`, `linux-arm64`, and `darwin-arm64` and attaches them to a GitHub Release named with that tag. The notes are generated from the commits since the previous tag. The host archive includes `libkrait_runtime.a`.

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

`selfhost/krait.kr` speaks the host commands: `krait check`, `krait build`, `krait test`, and `krait axioms`. It also accepts fixed-length arrays of the host scalar types, including by-value array parameters, array returns, whole-array assignment, struct array fields, nested arrays, arrays of structs, `[str; N]`, `[Buf; N]`, arrays of unit enums, and by-value const-generic array parameters, including array literals whose elements are calls, several `const` parameters, the host scalar types including `i64`, `f16`, `f64`, and `bf16`, `to::<T>()` between those scalar types, `for` loops, borrowed tensors, unit `enum` values, `match`, `extern "C"` blocks, inline `mod name { ... }` modules, the unit type `()`, identical string literals that share one object, references to array literals, arrays of references, proved `xs[0]` on `[T; N]`, `forall` in `requires` and as a bool expression, const-expression array lengths such as `N+1` and `N+M`, block expressions, and slice parameters `&[T]`, as in `examples/array.kr`, `examples/at.kr`, `examples/forbid_nan_scale.kr`, `examples/dot_bf16.kr`, `examples/matmul_bf16.kr`, and `examples/gpu_dot.kr`.

`check` prints `ok: <file>` or `K0201 <file>:<line>: <message>`. An index that is not proved in range, including a constant index outside a literal length, is `K0301`. `build` prints `built <path>` or `K0201: <message>`. `test` prints `test ok: <file>`. `axioms` prints the JSON manifest. `--json` on `check` prints the same diagnostic object as the host.

The driver compiles the Krait runtime in `selfhost/runtime.kr` and links `selfhost/rt_amd64.s` or `selfhost/rt_arm64.s`, so `--runtime` is an optional extra archive rather than a required `libkrait_runtime.a`. `--target` accepts the same Go-style aliases and triples as the host, and any other value is passed through to `clang`. `--static` adds `-static -fuse-ld=lld`. `--dynamic` keeps a shared libc. `--emit-c` writes the C file used for the fixed-point compare.

A proved `build` drops an overflow, division, or bounds check whose bounds were discharged, and rejects the rest with `K0302`, `K0303`, or `K0301`. A loop assignment drops the initializer bounds of the written name, so an unproved increment is `K0302`. `--unproved` and `--debug` keep those checks as calls to `krait_panic_overflow` or `krait_panic_bounds`, and an unproved array index can be stored through. A missing module is `K0002`. Conflicting named borrows are `K0402`, and an assignment while borrowed is `K0403`. The older `<in.kr> <out.c>` form still compiles.

From a release tarball:

```bash
KRAIT_BIN=./krait ./scripts/selfcompile.sh
```

CI downloads the `v0.1.7` self-hosted binary across `linux-amd64`, `linux-arm64`, and `darwin-arm64`, runs bootstrap verification and the standalone test suite, plus `scripts/release.sh`, without cargo:

```bash
./scripts/ci-bootstrap.sh
```

`scripts/selfcompile.sh` passes those flags to the driver. It does not invoke the linker itself. Stage 2 and stage 3 must emit the same C.

## Layout

Dependencies point inward.

- `krait-domain` — syntax, types, HIR, MIR
- `krait-ports` — solver, backend, filesystem, and Tier 2 traits
- `krait-application` — lexer, parser, types, borrow and linearity, verification conditions, check/build/test/axioms
- `krait-adapters` — Z3, CVC5, LLVM, the incremental cache, and the Tier 2 stub
- `krait-runtime` — allocator, mmap and SIGBUS, float state, atomics, NUMA and shared memory, FFI trampolines, and `exec` for the self-hosted driver
- `krait-cli` — the `krait` binary
- `selfhost/` — the Krait compiler, including `krait.kr` and `link.kr`
- `scripts/selfcompile.sh` — the three-stage bootstrap from a `krait` binary; later stages emit the runtime ABI
- `python/krait_runtime` — a thin ctypes wrapper over the proved C ABI

Unit tests use in-memory fakes. Integration tests run real LLVM and Z3.

## In the tree

- `examples/at.kr` — a bounds-check-free accessor, `requires { i < N }`
- `examples/matmul_bf16.kr` — verified `bf16` matmul with const-generic shapes
- `examples/forbid_nan_scale.kr` — a `#[forbid_nan]` numeric function
- `examples/failing_bounds.kr` — a missing bounds proof, returned as a JSON counterexample
- `examples/dot_bf16.kr` — a proved `bf16` dot kernel exported as a stable C ABI `cdylib`
- `examples/gpu_dot.kr` — a `#[gpu_kernel]` dot product with a cuBLAS contract
- `examples/tiny_transformer.kr` — a tiny transformer-style trainer that prints `cpu_loss_decreased`
- `selfhost/lexer.kr` — the stage-0 lexer, compiled by the Rust host
- Stage 1: `struct` fields and literals, `Buf` (`buf_new`, `buf_push`, `buf_len`, `buf_byte`, `buf_str`), and `mod` / `use`
- `selfhost/parser.kr`, `selfhost/typeck.kr`, `selfhost/codegen.kr` — parser, type checker, and C emitter for `examples/add.kr`
- `selfhost/krait.kr` — the stage-6 compiler. `selfhost/link.kr` turns `--target` and `--static` into the `clang` arguments
