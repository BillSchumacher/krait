# Related work and sources

Krait is licensed under MITNC-1.0 (`LicenseRef-MITNC-1.0`). The license is **source-available (not OSI-approved open source)**.

This note records the research that made Krait possible. Krait keeps Rattle's verification goals and cites both the work Anthropic published with Rattle and the work Rattle left uncited that Krait actually uses. Krait does not vendor Rattle, AnTT, or x86-model sources.

The comparison in [SPEC.md](SPEC.md) is based on the public Rattle tree at commit `3237c1496bb7566637d2bacf51c67d8c984d4e56` (17 December 2026), the third-party ML audit, and the community ML library listed below.

## Primary sources

- Anthropic PBC, Rattle research preview: https://github.com/anthropics/rattle (commit `3237c1496`). Apache-2.0, except where a folder `NOTICE` says otherwise.
  - Rattle's README acknowledgments, [`rattle/RELATED_WORK.md`](https://github.com/anthropics/rattle/blob/main/rattle/RELATED_WORK.md), [`antt/docs/sources.md`](https://github.com/anthropics/rattle/blob/main/antt/docs/sources.md), and [`NOTICE`](https://github.com/anthropics/rattle/blob/main/NOTICE) are the published lists of what Rattle itself credits.
- Third-party ML audit of Rattle, 20 December 2026: https://macintog.github.io/rattle-ml-audit/. This audit is the source for the ML, SIMD, float-mode, `mmap`, Python/`cdylib`, NUMA, and const-generic gaps that Krait is designed to close.
- Zhiyu Wang, `ml-with-rattle`: a proved machine-learning library built with Rattle: https://github.com/ZW471/ml-with-rattle (`CITATION.cff`, version 0.2.0, 20 December 2026). It shows tensors, reverse-mode autodiff, and CUDA bindings written against Rattle's current limits.
- Krait repository: https://github.com/BillSchumacher/krait

## Research Rattle published and Krait still uses

Rattle's README and `RELATED_WORK.md` credit the following work. Krait keeps the corresponding ideas and cites the same sources.

| Work | What Krait takes from it | Where Rattle cited it |
|---|---|---|
| The Rust language, MIR, and standard library | Rust-like syntax, ownership, linearity, `Drop`/`Copy`, and the host bootstrap toolchain | README acknowledgments; `compiler/body`, `compiler/borrowck` |
| Rust RFC 1211, *MIR*, https://rust-lang.github.io/rfcs/1211-mir.html | Places, explicit drops, and a typed mid-level IR between HIR and code generation | `compiler/body` |
| Rust RFC 2094, *Non-lexical lifetimes* (2017), https://rust-lang.github.io/rfcs/2094-nll.html | Loans that follow the control-flow graph | `compiler/borrowck` |
| The Rust Polonius project, https://github.com/rust-lang/polonius | Polonius-style borrow checking: origins, loans, and kills. Krait's checker is a simplified loan tracker, not a port of Polonius | README acknowledgments; `compiler/borrowck`; `compiler/proving/derivation` |
| Ralf Jung, Jacques-Henri Jourdan, Robbert Krebbers, Derek Dreyer, *RustBelt: Securing the Foundations of the Rust Programming Language*, POPL 2018, DOI 10.1145/3158154 | Ownership, sharing, and the duty to prove `unsafe` libraries. Krait cites this foundation; it does not implement RustBelt | README acknowledgments; `logic/sep` |
| Ralf Jung et al., *Iris from the Ground Up*, Journal of Functional Programming 28, e20, 2018, DOI 10.1017/S0956796818000151 | Separation-logic framing for later Tier 2 proofs of unsafe code. The current Tier 2 kernel checks small proof terms and is not Iris | README acknowledgments; `logic/sep` |
| Slava Pestov and John McCall, *Implementing Swift Generics*, LLVM Developers' Meeting 2017, https://llvm.org/devmtg/2017-10/slides/Pestov-McCall-ImplementingGenerics.pdf | Compile-once generics and witness tables. Phase 1 emits a witness-table stub and selective monomorphization for `#[specialize]` kernels | README acknowledgments; `compiler/backend/abi/tables` |
| Xavier Leroy, *Formal verification of a realistic compiler* (CompCert), Communications of the ACM 52(7), 2009, DOI 10.1145/1538788.1538814 | The verified-backend comparison: Krait's v0 trusts LLVM, as SPEC §1.2 and §4.6 say | README acknowledgments; `compiler/backend/refinement` |
| IEEE 754-2019, *IEEE Standard for Floating-Point Arithmetic* | Float formats, rounding, NaN, and subnormals | `logic/semantics` |
| Intel 64 and IA-32 manuals, and the AMD64 manuals, which Rattle cites for instruction semantics | x86-64 instruction and MXCSR background. Krait's `#[float_mode]` uses MXCSR rounding, FTZ, and DAZ | README acknowledgments, processor modeling |
| LLVM, cited by Rattle for expansion thresholds and float conversion sequences | Krait uses LLVM as the production backend; see the omitted-research section for the LLVM paper itself | `compiler/backend/codegen/optimizing`; `compiler/backend/codegen/baseline` |
| FIPS 180-4, *Secure Hash Standard* | SHA-256. The Rust host writes `SHA256SUMS` for release archives with the `sha2` crate. The self-hosted `krait release` command writes the same `SHA256SUMS` format with `sha256sum` or `shasum`, without invoking `crates/` | `logic/semantics`; `compiler/interpreter` |
| AnTT, Cartesian cubical type theory, Angiuli, Brunerie, Coquand, Favonia, Harper, and Licata, MSCS 2021, with sources in `antt/docs/sources.md` | Cited as Rattle's proof engine. Krait does not reuse AnTT; Tier 1 is SMT | README acknowledgments; `antt/docs/sources.md` |

Rattle's `RELATED_WORK.md` also lists papers for its verified zlib, ray tracer, allocator, and AnTT kernel. Those artifacts are not part of Krait, so this note does not copy that full bibliography. The Rattle file remains the authoritative list for Rattle itself.

Rattle's README says the published toolchain statically links musl. Krait's musl citation is in the omitted-research section because Rattle's related-work lists do not name musl as a source.

## Research Rattle omitted that Krait depends on

Rattle's README acknowledgments and `rattle/RELATED_WORK.md` do not list the following works. Krait uses them directly.

### SMT solvers and floating-point theories

Rattle discharges contracts in AnTT. Krait's Tier 1 uses SMT.

- Leonardo de Moura and Nikolaj Bjørner, *Z3: An Efficient SMT Solver*, TACAS 2008, LNCS 4963, pp. 337–340, DOI 10.1007/978-3-540-78800-3_24. Default solver.
- Haniel Barbosa et al., *cvc5: A Versatile and Industrial-Strength SMT Solver*, TACAS 2022, pp. 415–442, DOI 10.1007/978-3-030-99524-9_24. Second solver behind the same port.
- Clark Barrett, Pascal Fontaine, and Cesare Tinelli, *The SMT-LIB Standard: Version 2.6*, 2017. Krait emits SMT-LIB 2 scripts.
- SMT-LIB logics, including `QF_LIA`. Phase 1 verification conditions currently use quantifier-free linear integer arithmetic.
- SMT-LIB FloatingPoint theory, Cesare Tinelli and Martin Brain, version 2.7, https://smt-lib.org/theories-FloatingPoint.shtml. SPEC §5.1 names this theory for float goals.
- Martin Brain, Cesare Tinelli, Philipp Rümmer, and Thomas Wahl, *An Automatable Formal Semantics for IEEE-754 Floating-Point Arithmetic*, 2015, http://smt-lib.org/papers/BTRW15.pdf. Semantics behind that theory.

### Contracts, verification-condition generation, and translation validation

- C. A. R. Hoare, *An Axiomatic Basis for Computer Programming*, Communications of the ACM 12(10), 1969, DOI 10.1145/363235.363259. Pre/post specifications. Krait keeps Rattle's `requires`/`ensures` surface and cites Hoare for that contract form.
- Edsger W. Dijkstra, *A Discipline of Programming*, Prentice-Hall, 1976. The weakest precondition calculus. Krait's VC generator turns MIR checks and `ensures` clauses into SMT obligations in that tradition.
- Amir Pnueli, Michael Siegel, and Eli Singerman, *Translation Validation*, TACAS 1998, LNCS 1384, pp. 151–166, DOI 10.1007/BFb0054170. Check each compiler run instead of proving the compiler once.
- George C. Necula, *Translation Validation for an Optimizing Compiler*, PLDI 2000, pp. 83–95, DOI 10.1145/349299.349314. Practical translation validation for a production compiler.
- Nuno P. Lopes, Juneyoung Lee, Chung-Kil Hur, Zhengyang Liu, and John Regehr, *Alive2: Bounded Translation Validation for LLVM*, PLDI 2021, pp. 65–79, DOI 10.1145/3453483.3454030. SPEC §4.6 describes Krait's deep-mode check as similar in spirit to Alive2. The current checker confirms that MIR adds have matching LLVM `add`/`fadd` operations.

### Production code generation

Rattle ships a verified self-hosted backend and cites LLVM only for selected sequences and thresholds. Krait's Phase 1 backend is LLVM.

- Chris Lattner and Vikram Adve, *LLVM: A Compilation Framework for Lifelong Program Analysis & Transformation*, CGO 2004, DOI 10.1109/CGO.2004.1281665.

### ML numerics Rattle does not model

The ML audit records that Rattle's core and MIR omit `f16`, bfloat16 (`bf16`), and `fp8`. Krait adds those formats.

- Dhiraj Kalamkar et al., *A Study of BFLOAT16 for Deep Learning Training*, arXiv:1905.12322, 2019.
- Neil Burgess, Jelena Milanovic, Nigel Stephens, Konstantinos Monachopoulos, and David Mansell, *Bfloat16 Processing for Neural Networks*, IEEE ARITH 2019, DOI 10.1109/ARITH.2019.00022.
- Paulius Micikevicius et al., *FP8 Formats for Deep Learning*, arXiv:2209.05433, 2022. Defines E4M3 and E5M2, which Krait exposes as `fp8_e4m3` and `fp8_e5m2`.
- Open Compute Project, *OCP 8-bit Floating Point Specification (OFP8)*, https://www.opencompute.org/documents/ocp-8-bit-floating-point-specification-ofp8-revision-1-0-2023-12-01-pdf-1. SPEC §3.3 follows the finite-only E4M3 variant.

### Float control state

Rattle's model fixes MXCSR to round-to-nearest with subnormals kept. Krait's `#[float_mode]` saves and restores MXCSR and FPCR.

- Intel, *Intel 64 and IA-32 Architectures Software Developer's Manual*, Volume 1, §10.2.3, MXCSR: rounding control, FTZ (bit 15), and DAZ (bit 6). Rattle cites the Intel manuals for the processor model; Krait cites the same manual for the float-mode bits Rattle's model leaves fixed.
- Arm Architecture Reference Manual for A-profile, FPCR: rounding and flush-to-zero control on ARM64. Rattle's published target is x86-64 Linux, so the ARM ARM is outside Rattle's related-work lists.
- W. Kahan, *Lecture Notes on the Status of IEEE 754*, 1996. Background on IEEE features, including subnormals, that language implementations often leave unused.

### Mapped files, checkpoints, and the C library

Rattle leaves `mmap`, `mlock`, and `O_DIRECT` out of its verified model. Krait models mapped files, including the SIGBUS hazard, and loads safetensors by mapping.

- POSIX.1-2017 / IEEE Std 1003.1, `mmap()`: https://pubs.opengroup.org/onlinepubs/9699919799/functions/mmap.html. A reference past the end of a mapped object delivers SIGBUS.
- Hugging Face safetensors format: https://github.com/huggingface/safetensors. 8-byte little-endian header length, JSON header, then tensor bytes.
- musl libc, https://musl.libc.org/. Static Linux releases link musl when a musl target is requested.

### Reverse-mode autodiff

Rattle has no built-in autodiff. The community library implements it as a Rattle program. Krait builds reverse mode from MIR.

- Atilim Gunes Baydin, Barak A. Pearlmutter, Alexey Andreyevich Radul, and Jeffrey Mark Siskind, *Automatic Differentiation in Machine Learning: a Survey*, JMLR 18(153), 2018.

### Atomics

SPEC §2 and the runtime expose Relaxed, Acquire, Release, AcqRel, and SeqCst. The runtime lowers those orderings through Rust and LLVM atomics.

- ISO/IEC 9899:2011, *Programming languages — C*, atomics and the C11 memory model.
- Hans-J. Boehm and Sarita V. Adve, *Foundations of the C++ Concurrency Memory Model*, PLDI 2008, DOI 10.1145/1375581.1375591. The C/C++ model that C11 adopted.

### GPU kernels

Phase 3 lowers `#[gpu_kernel]` functions to NVPTX LLVM IR and to Metal Shading Language.

- NVIDIA, *Parallel Thread Execution ISA*, https://docs.nvidia.com/cuda/parallel-thread-execution/. PTX is the NVIDIA GPU target.
- LLVM NVPTX backend, target triple `nvptx64-nvidia-cuda`.
- Apple, *Metal Shading Language Specification*, https://developer.apple.com/metal/Metal-Shading-Language-Specification.pdf.

### Static cross-compilation and release names

- The Go project, `GOOS` and `GOARCH` names, https://go.dev/doc/install/source#environment. Krait accepts the same `linux-amd64`, `linux-arm64`, and `darwin-arm64` aliases for `--target` and release archives.

## How to read a citation

If a design point in SPEC.md comes from Rattle, the Rattle repository and, where Rattle named one, the paper in the first table are the sources. If a design point exists because Rattle left a capability out, the ML audit records the gap and the second section records the research Krait uses to fill it.
