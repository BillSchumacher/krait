# Krait

Krait is a verified systems language with first-class machine-learning numerics. Source files use the `.kr` extension. The compiler CLI is `krait`.

This repository implements **Phase 1**, **Phase 2**, and **Phase 3** of the [design specification](docs/SPEC.md): a Rust compiler with a decidable shape solver, SMT verification (Z3 and CVC5), an LLVM backend, SIMD/float-mode/FFI/mmap systems support, proved `cdylib` exports, reverse-mode autodiff, GPU kernel lowering to PTX and Metal, and release monomorphization. The pre-release goal is a self-compiling Krait compiler. Rust remains the bootstrap host. Stage 0 adds `str`, `enum`/`match`, and file IO so `selfhost/lexer.kr` can be compiled by the host `krait`. Stage 1 adds structs, growable `Buf` values, and `mod`/`use` so later compiler stages can be split across files. Stages 2–4 add a Krait parser, type checker, and C code generator for `examples/add.kr`. Stage 5 adds `arg_count`/`arg`. Stage 6 is `selfhost/krait.kr`, a compiler written in Krait that compiles itself and links the emitted C.

## License

Krait is licensed under the **MIT + NO CLAUDE License (MITNC-1.0)**, SPDX identifier `LicenseRef-MITNC-1.0`. MITNC means **MIT No Claude**: MIT-style terms for everyone except Anthropic, PBC, its affiliates, crawlers, training and evaluation pipelines, products, and models including Claude and Claude Code.

This license is **source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5)**.

See [LICENSE](LICENSE). Programs written in Krait are not restricted by this license.

## Research and acknowledgments

Krait keeps the verification goals of Anthropic's Rattle research preview and cites the papers Rattle published in its README and [`rattle/RELATED_WORK.md`](https://github.com/anthropics/rattle/blob/main/rattle/RELATED_WORK.md), including Rust MIR, Polonius, RustBelt, Iris, Swift generics, CompCert, IEEE 754, and FIPS 180-4. It also cites the SMT, Hoare/Dijkstra verification, LLVM, ML-numeric, `mmap`, autodiff, C11 atomics, GPU ISA, and Go target-name sources that Rattle omitted and that this repository uses. The full list is in [docs/RELATED_WORK.md](docs/RELATED_WORK.md).

## Phase 1 targets

| Triple | Role |
|---|---|
| `x86_64-unknown-linux-gnu` | Native x86-64 Linux |
| `aarch64-unknown-linux-gnu` | Native ARM64 Linux |
| `aarch64-apple-darwin` | Native ARM64 macOS |

## Build

Requires Rust 1.83+, LLVM/Clang 18, Z3, and optionally CVC5.

```bash
cargo build --workspace
cargo test --workspace
```

## CLI

```bash
krait check examples/at.kr
krait check examples/matmul_bf16.kr --json
krait build examples/matmul_bf16.kr -o /tmp/matmul_bf16
krait build examples/matmul_bf16.kr --unproved -o /tmp/matmul_bf16_debug
krait build examples/add.kr --target aarch64-unknown-linux-gnu --emit-llvm
krait build examples/add.kr --target aarch64-apple-darwin --emit-llvm
krait build examples/add.kr --target linux-amd64 --static -o /tmp/add
krait release --out dist --target linux-amd64 --selfhost
krait build selfhost/krait.kr --unproved --static -o /tmp/kraitc
/tmp/kraitc --target linux-amd64 --static --runtime target/debug/libkrait_runtime.a -o /tmp/add examples/add.kr /tmp/add.c
krait test examples/add.kr
krait axioms examples/matmul_bf16.kr
krait build examples/dot_bf16.kr --crate-type cdylib -o /tmp/libkrait_dot_bf16.so
python3 python/tests/test_bf16_kernel.py
```

- `krait check` type-checks, borrow-checks, and discharges proof obligations.
- `krait build` emits a native binary. Proved builds elide verified bounds and overflow checks. `--unproved` and debug builds keep checked panics so safe code stays memory-safe.
- `krait test` builds and runs a `.kr` file whose `main` returns `0` on success.
- `krait axioms` prints the axiom manifest.
- `krait build --target linux-amd64 --static` emits a self-contained static Linux binary. Go-style aliases (`linux-amd64`, `linux-arm64`, `darwin-arm64`) and musl triples are accepted.
- `krait release` writes versioned archives and `SHA256SUMS` under `dist/`. See [docs/RETIRING_RUST.md](docs/RETIRING_RUST.md).
- Push a `v*` tag that matches the workspace version to publish those archives. `.github/workflows/release.yml` builds `linux-amd64`, `linux-arm64`, and `darwin-arm64` and attaches them to a GitHub Release named with that tag. The release notes are generated from the commits since the previous tag. The host archive includes `libkrait_runtime.a`. Extract it and self-compile with `KRAIT_BIN=./krait KRAIT_RUNTIME_LIB=./libkrait_runtime.a ./scripts/selfcompile.sh`.
- The self-hosted driver is `selfhost/krait.kr [--target T] [--static|--dynamic] [--unproved] [--runtime LIB] [-o BIN] <in.kr> <out.c>`. It always writes `<out.c>`. `-o` links that file with `clang` and `--runtime` (`libkrait_runtime.a`). `--target` accepts the same Go-style aliases and triples as the host, and any other value is passed through to `clang`. `--static` adds `-static -fuse-ld=lld`. `--dynamic` keeps a shared libc. `--unproved` is accepted and does not change this C backend. `scripts/selfcompile.sh` passes those flags; it does not invoke the linker itself.

NaN is allowed by default. Mark a function with `#[forbid_nan]` to require a proof that float operations do not produce NaN.

## Workspace layout

Clean Architecture, dependencies pointing inward:

- `krait-domain` — syntax, types, HIR, MIR semantics
- `krait-ports` — `SolverPort`, `BackendPort`, filesystem and Tier 2 proof-checker traits
- `krait-application` — lexer, parser, type checker, borrow/linearity, VC generation, check/build/test/axioms
- `krait-adapters` — Z3/CVC5 SMT, LLVM backend, incremental cache, Tier 2 stub
- `krait-runtime` — allocator, mmap/SIGBUS, float-state, atomics, NUMA/shm, FFI trampolines, and `exec` for the self-hosted driver
- `selfhost/` — the Krait compiler sources, including `krait.kr` and `link.kr`
- `scripts/selfcompile.sh` — three-stage bootstrap using a `krait` binary and `libkrait_runtime.a`
- `krait-cli` — `krait` binary
- `python/krait_runtime` — thin ctypes wrapper over the proved C ABI

Unit tests use in-memory fakes for solver and backend ports. Integration tests run real LLVM and Z3.

## Examples

- `examples/at.kr` — bounds-check-free accessor with `requires { i < N }`
- `examples/matmul_bf16.kr` — verified `bf16` matmul with const-generic shapes
- `examples/forbid_nan_scale.kr` — `#[forbid_nan]` numeric function
- `examples/failing_bounds.kr` — missing bounds proof, JSON counterexample
- `examples/dot_bf16.kr` — proved `bf16` dot kernel exported as a stable C ABI `cdylib`
- `examples/gpu_dot.kr` — `#[gpu_kernel]` dot product with a cuBLAS vendor contract
- `examples/tiny_transformer.kr` — tiny transformer-style trainer that prints `cpu_loss_decreased`
- `selfhost/lexer.kr` — stage-0 lexer written in Krait, compiled by the Rust host
- Stage 1 language support: `struct` fields and literals, `Buf` with `buf_new`/`buf_push`/`buf_len`/`buf_byte`, and file or inline modules with `mod`/`use`
- `selfhost/parser.kr` — stage-2 parser written in Krait; prints function, parameter, let, if, and call counts for `examples/add.kr`
- `selfhost/typeck.kr` — stage-3 type checker written in Krait
- `selfhost/codegen.kr` — stage-4 C emitter written in Krait for `examples/add.kr`
- `Buf` also supports `buf_str` so compiler stages can write generated source
- `selfhost/krait.kr` — stage-6 compiler written in Krait. `krait build selfhost/krait.kr --unproved --static -o /tmp/kraitc` produces a compiler that can compile `selfhost/krait.kr` again. With `-o` and `--runtime`, that compiler links the C it writes. `selfhost/link.kr` turns `--target` and `--static` into the `clang` arguments.
