# Remaining planned work

Krait is licensed under MITNC-1.0 (`LicenseRef-MITNC-1.0`). The license is **source-available (not OSI-approved open source)**.

Self-hosting, the Rust retirement checklist, and the `v0.1.9` release are done. CI bootstraps from the `v0.1.9` static compiler. This note records the planned work that is still open, in the order it should be done. `docs/SPEC.md` is the full blueprint. `docs/RETIRING_RUST.md` records what the self-hosted compiler already covers.

Several items from the post-retirement list exist only in a reduced form. Those reduced forms stay until the matching item below replaces them.

## Order

1. **Counted-loop bounds.** Done. A proved `while` comparison restores the condition bound for the body, so `step = step + 1` inside `while step < 40` discharges, including `examples/tiny_transformer.kr`.
2. **JSON diagnostics.** Done. `krait check --json` names the obligation, classifies bounds, overflow, division, and contract goals, and gives a counterexample for a constant index outside the array length. Assumptions are still empty.
3. **SMT beyond integer contracts.** In progress: contract goals may use `*`, `/`, `%`, a bounded `forall`, array indexing, `f32`/`f64` floating-point comparisons, a counted `while` that increments by one, a counted `for` that stores `index + 1`, and a `while` with an `invariant` clause. A proved result is cached per solver and verification condition. Linear goals stay in QF_LIA. Bit-vectors stay open until wrapping arithmetic is in the language surface. `krait prove --deep` currently runs that same Tier 1 check.
4. **Tooling.** In progress: `krait pkg` reads `krait.toml` and writes `krait.lock` with the package name, version, and compiler. `krait lsp` answers `initialize` and publishes a diagnostic whose message is `status: obligation`. Dependency resolution and further editor requests are still open.
5. **Mapped files.** In progress: `map_open`, `map_len`, and `map_try_u8` read a mapping and return `-1` on a fault or an out-of-range index. `map_lock`, `map_unlock`, and `map_advise` operate on the current mapping. `read_direct` reads a file with `O_DIRECT` when the platform allows it. `map_seal` copies the current mapping into a sealed private mapping, and `map_u8` reads that sealed mapping directly. `MappedSlice` is read with `slice_try_u8`. Indexing a `MappedSlice` is a compile error. `slice_seal` returns a `SealedSlice`, which allows indexing. `try_copy_to` and a scoped fault handler are still open.
6. **Async.** `async fn` compiles and runs as an ordinary function. Futures and pinning are still open.
7. **Phase 1 compile model.** Generics are compile-once only as opaque `void*` values, plus monomorphized clones and `#[specialize]`. Witness tables, an incremental object cache, the LLVM O0/O1 versus O3 split, and the edit-to-binary latency benchmark are still open.
8. **Phase 2 systems runtime.** Native SIMD ISA lowering, scoped float modes, C callback trampolines, a scalable allocator, NUMA, affinity, shared memory, and C11 atomics are still open. The Python bf16 kernel test already loads a self-hosted `cdylib`.
9. **Phase 3.** `#[grad]` emits scalar `f32` derivatives. `#[gpu_kernel]` writes `.ptx` and `.metal` text, and the host launch stays on the CPU. MIR reverse-mode autodiff, GPU execution, vendor-library bindings, the Tier 2 proof checker, translation validation, a proved transformer, and release baselines against Rust/LLVM and PyTorch are still open.
10. **Language surface still only in the spec.** Trait contracts, termination measures beyond `#[total]` rejecting `while`, recursion, and host IO, `unsafe` and `unsafe_axiom`, and verified `asm fn` / `#[kernel]` forms.

## Current slice

Counted-loop bounds and JSON diagnostics are done. SMT beyond integer contracts is in progress: multiply, divide, remainder, a bounded `forall`, array indexing, `f32`/`f64` floating-point goals, a counted `while`, a counted `for`, annotated `while` invariants, and a per-function proof cache are encoded. Bit-vectors stay open until wrapping arithmetic is in the language surface. Tooling is in progress: `krait pkg` reads `krait.toml` and writes `krait.lock`, and `krait lsp` publishes a diagnostic with the goal status. Dependency resolution and further editor requests stay open. The current slice is mapped files. Locking, advising, direct reads, and sealed mappings are in place. This increment adds `MappedSlice` with fault-aware `slice_try_u8`, rejects indexing an unsealed slice, and allows indexing a `SealedSlice` after `slice_seal`. `try_copy_to` and a scoped fault handler stay open. Later slices stay listed here until they land.
