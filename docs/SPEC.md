# Krait: Language & Compiler Design Spec

**Status:** v1.0 blueprint, decisions locked by Bill on Dec 20, 2026. Ready for Phase 1 implementation.

**Phase 1 amendments (Bill, Dec 21, 2026):** MITNC means MIT No Claude (canonical MITNC-1.0, `LicenseRef-MITNC-1.0`). ARM64 Linux (`aarch64-unknown-linux-gnu`) is a first-class Phase 1 native target alongside x86-64 Linux and ARM64 macOS. The license is source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5).

**Pre-release amendment:** Krait must be self-compiling before release. Release requires a Krait compiler written in Krait that can compile itself.

**Release amendment (Bill, Dec 21, 2026):** `krait build --target` accepts Go-style aliases and emits static Linux executables with zero shared-library dependencies when a static CRT or `lld` path is available. Release archives are `dist/krait-<version>-<target>.tar.gz` plus `SHA256SUMS`. The previous release's static `krait` binary is the bootstrap compiler. See `docs/RETIRING_RUST.md`.

**Modules and imports amendment (Bill, Dec 23, 2026):** Multi-file modules (directory-as-module sharing one `c.prefix` with zero intra-module import boilerplate) and concise imports (`use mod::{a, b};`, `use mod::*;`, multi-segment paths, optional `as` aliases) are specified in [docs/specs/modules-and-imports.md](specs/modules-and-imports.md). Ambiguous glob or grouped binds are hard error `K0103`. Modules with no `pub` items stay legacy-open (all top-level defs export) so `selfhost/` self-compiles under #161 without a mass `pub` annotation; a module with ≥1 `pub` is explicit. Mutual file/module references stay legal. `selfhost/` may adopt the new syntax only after a supporting compiler release (target `v0.1.12`) is cut and pinned in `scripts/ci-bootstrap.sh`. Implementation is issue #161.

**Versioning amendment (Bill, Dec 23, 2026):** Git tags and release archives use SemVer `vMAJOR.MINOR.PATCH` with optional `-rc.N` prereleases (for example `v0.1.11`, `v1.0.0`, `v1.0.0-rc.1`; `-rc.N` tags are marked prerelease on GitHub Releases). Package lock entries continue to record the git tag as the package version.

**Name:** Krait (final).

**License:** MITNC (MIT No Claude), canonical text MITNC-1.0 (`LicenseRef-MITNC-1.0`). Source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5).

**Repository:** public, `BillSchumacher/krait` (https://github.com/BillSchumacher/krait).

**Host implementation language:** Krait. The compiler lives in `selfhost/` and is bootstrapped from the previous release binary.

**Syntax:** every code sample is illustrative. The grammar is fixed once Phase 1 starts, with a failing parser test for each construct (strict TDD).

---

## 1. Executive overview and design philosophy

Krait is a verified systems language that keeps every core strength of Anthropic's Rattle and makes machine learning and GPU systems first-class.

Rattle's strengths are worth keeping:

- **Rust-like ownership with a Polonius-style borrow checker.** This gives memory safety by default.
- **`requires`/`ensures` contracts that remove runtime checks.** Bounds and overflow checks are proved at build time, so the compiled code carries none of them. NaN is allowed by default; in code marked `forbid_nan` / `#[forbid_nan]`, the absence of NaN is proved at build time too.
- **Swift-style compile-once generics.** A generic function is compiled once and reads its types' layout from tables at run time, which keeps debug builds fast.
- **Fast native optimizing code generation,** including verified hand-written assembly kernels.
- **Verification diagnostics an LLM or agent can act on.**

Krait changes what Rattle leaves out or limits for ML work:

- low-precision numerics
- vectorized conversions
- float-mode control
- shape arithmetic on const generics
- proved shared libraries and Python bindings
- memory-mapped files
- large heaps
- NUMA and affinity control
- true relaxed atomics
- targets beyond x86-64 Linux

The Rattle findings behind this list come from the public Rattle repository, the third-party ML audit, and the sources in [docs/RELATED_WORK.md](RELATED_WORK.md) and Appendix B.

### 1.1 Design principles

1. **Proofs replace checks, never safety.** A proved build carries no bounds, overflow or shape checks. An unproved or debug build keeps them as checked panics, so safe code stays memory-safe even without proofs. Rattle's unproved builds can corrupt memory even in safe code.
2. **ML is a first-class citizen.** Tensors, shapes, reduced-precision floats, SIMD, GPUs and Python bindings are part of the language and library design, not afterthoughts.
3. **Fast feedback first.** Verification is incremental and per function, and it gives structured counterexamples. There is no multi-hour bootstrap and no single global step ceiling.
4. **Explicit trust.** Every assumption is named, listed in an axiom manifest, and printed by the build: C and CUDA contracts, `unsafe_axiom` blocks, and hardware models.
5. **One semantics, many targets.** x86-64, ARM64 (Linux and macOS) and GPUs share one MIR semantics with target-specific lowerings.
6. **Source-available under MITNC.** The code is public in `BillSchumacher/krait` under the MIT + NO CLAUDE License (MITNC-1.0, `LicenseRef-MITNC-1.0`): MIT-style terms for everyone except Anthropic, PBC and its affiliates, crawlers, training/eval pipelines, products, and models including Claude and Claude Code. The license is source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5). There are no domain restrictions on what programs may be written in Krait.

### 1.2 Goals and non-goals

**Goals**

- Memory safety and functional contracts proved at build time.
- Debug builds at least as fast as Rattle's goal of under 100 ms from edit to binary in incremental mode. This is a target to measure, not a promise.
- Release code competitive with LLVM O3 on CPU, and GPU kernels that call vendor libraries (cuBLAS, cuDNN, Metal Performance Shaders) or are written in Krait.
- Proved Python and C library boundaries.
- Agent-friendly diagnostics in a stable JSON schema.
- Self-compiling before release: a Krait compiler written in Krait that compiles Krait, including itself. The previous release binary builds the next compiler.

**Non-goals for v0**

- A verified backend like Rattle's or CompCert's. Krait's v0 trusts the backends, or validates them by translation validation in deep mode (see §4.6).
- Proving that gradients are numerically correct. Krait proves shapes, bounds, definedness and memory safety of autodiff. Numerical gradient checks stay tests.
- Distributed multi-process verification theorems.

---

## 2. Rattle vs. Krait

| Dimension | Rattle (research preview, Dec 17, 2026) | Krait (v1) |
|---|---|---|
| Purpose | Verified systems code proved down to x86 bytes | Same verification model, with ML and GPU as first-class targets |
| Ownership | Rust-like, Polonius borrow checker | Rust-like, Polonius-style borrow checker, plus tensor views with shape-carrying borrows |
| Runtime checks | None in proved builds; operators create proof obligations | None in proved builds; debug and unproved builds keep checked panics, so safe code stays memory-safe |
| Numerics | f32, f64; f16 and f128 "not modeled" | f16, bf16, fp8_e4m3, fp8_e5m2, f32, f64 (fp8 scalar types from Phase 1), plus tf32 as an accumulation mode; NaN allowed by default, `forbid_nan` opt-in |
| SIMD int↔float casts | Lane by lane through a stack array ("MIR has no such operation on vectors") | Native vector convert ops in MIR, lowered to vcvtdq2ps, vcvtneps2bf16, NEON fcvtl/fcvtn and SVE equivalents |
| VNNI / AVX-512 | vpdpbusd modeled in the assembly language; the AVX-512/VNNI processor flag is accepted only by `theorem`, and `verdict` without `--image` | AVX-512, AVX-VNNI, AVX-512-BF16, AMX-class tile ops, NEON dotprod/I8MM and SVE2 available through portable SIMD and kernel intrinsics in every build mode |
| Float modes | MXCSR fixed to round-to-nearest with subnormals kept; foreign code assumed to preserve that | Scoped `#[float_mode(...)]` with FTZ, DAZ and rounding; the mode is part of the contract; the runtime saves and restores MXCSR/FPCR around foreign calls |
| Const generics | No arithmetic on generic const parameters (`const MASK: usize = N - 1` must be a function) | Const-generic arithmetic and shape expressions, with a decidable solver for shape obligations |
| Tensors / shapes | No built-in tensor type | `Tensor<T, S>` with compile-time or symbolic shapes, broadcast rules as proof obligations |
| Shared libraries / Python | `rattle_join` always builds unproved; a program foreign code calls in needs `proved = False` | Proved `cdylib` with a stable C ABI, plus a thin Python wrapper package over that ABI; boundary wrappers check preconditions at run time and call proved inner functions |
| C / CUDA FFI | Import contracts are axioms; verdicts with axioms refuse `asm fn` and callbacks | Axioms allowed with an explicit manifest; callbacks and verified kernels allowed across FFI, with trampolines that check contracts |
| mmap / file IO | mmap, mlock and madvise excluded; O_DIRECT rejected | Safe `MappedSlice` with a fault-aware contract; SIGBUS becomes a defined trap with a diagnostic; mlock, madvise and O_DIRECT supported |
| Allocator | Huge-page flags differ between zeroed and uninitialized large blocks; the docs note that about 65,000 mappings can run out "from about 64 GiB of address space" | Segment-based allocator with one huge-page policy per segment class, reserved address ranges, and optional large-page arenas for tensors; no VMA-fragmentation cliff |
| NUMA / affinity / IPC | mbind, sched_setaffinity, shmget and fork excluded | NUMA placement, thread affinity, shared-memory segments and process spawning supported, with contracts on ownership of shared memory |
| Atomics | Relaxed behaves like acquire/release | True Relaxed, Acquire, Release, AcqRel and SeqCst, with a C11-style memory model in the semantics |
| Proof engine | AnTT (cubical type theory), designed for agent-written proofs; 50,000,000-step limit per declaration | Tier 1: SMT (Z3 and CVC5 behind one solver port, Z3 default) plus a decidable linear and shape solver. Tier 2: Krait-native proof checker, a small auditable kernel of Krait's own |
| Bootstrap | 4–6 hours from source; trusts the Rust-built AnTT | The previous static `krait` release builds the next self-compiling Krait compiler |
| Targets | x86-64 Linux only | Phase 1: x86-64 Linux (`x86_64-unknown-linux-gnu`), aarch64 Linux (`aarch64-unknown-linux-gnu`), and aarch64 macOS (`aarch64-apple-darwin`). Later: x86-64 macOS (best effort); GPU via CUDA PTX and Metal |
| License / status | Apache-2.0, unmaintained research preview | MITNC-1.0 (`LicenseRef-MITNC-1.0`, MIT No Claude), source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5), public repo `BillSchumacher/krait` |

Sources for the Rattle column: the anthropics/rattle repo at commit 3237c1496 (README, GUIDE, FFI README, heap README, semantics README, and `rattle/RELATED_WORK.md`). Research that Rattle cited, and research Rattle omitted that Krait uses, is listed in [docs/RELATED_WORK.md](RELATED_WORK.md).

---

## 3. Language design

### 3.1 Core type system and ownership

- **Syntax:** Rust-like. Krait files use the extension `.kr`. A Rust dialect for porting existing `.rs` code is a later option, not in Phase 1.
- **Ownership:** every value has one owner. `&T` is a shared borrow and `&mut T` an exclusive borrow. The borrow checker is Polonius-style and tracks loans per control-flow point.
- **Linearity:** as in Rattle, a type is linear by default and must be consumed exactly once. `Drop` makes a type affine, and `Copy` makes it duplicable.
- **Regions and arenas:** `Arena<'a>` allocates values that all live until the arena is dropped. This suits autodiff tapes and per-step scratch memory.
- **Tensor views:** `Tensor<'a, T, S>` owns its storage. `View<'a, T, S>` and `ViewMut<'a, T, S>` borrow it. Views carry their shape and strides in the type when they are static, and in a header otherwise. Borrow rules prevent aliasing a `ViewMut` with any other view of the same storage.

### 3.2 Contracts and proof obligations

A function may declare:

- `requires { P }`: the precondition the caller must prove.
- `ensures { Q }`: the postcondition the function must prove.
- `#[total]`: the function terminates and does not panic.
- `effects(...)`: which effects it may have, such as `io`, `alloc`, `gpu` or `foreign`.

Contracts are written in a small specification language embedded in braces. It has mathematical integers, sequences, shapes, real-valued specs for floats, and quantifiers over finite ranges. It is not a full dependent type theory.

Every operation that could be undefined creates a verification condition (VC):

| Operation | Obligation |
|---|---|
| `a + b`, `a - b`, `a * b` (integers) | No overflow, unless `wrapping_*`, `saturating_*` or `checked_*` is used |
| `a / b`, `a % b` | `b != 0`, and no overflow of `MIN / -1` |
| `xs[i]` | `i < len(xs)` |
| `a as u8` | Value fits |
| Float arithmetic (`f16`, `bf16`, `fp8_*`, `f32`, `f64`) by default | None: NaN results are allowed |
| Float arithmetic under `forbid_nan` / `#[forbid_nan]` | Result is not NaN |
| Tensor op `matmul(a, b)` | Inner dimensions agree; output shape matches the declared shape |
| Broadcast | Shapes are broadcast-compatible |
| `View` slicing | Slice within bounds; strides valid |
| Call `g(x)` | `g`'s `requires` holds |
| Foreign call | Boundary check emitted, or precondition proved by the caller |

If every VC is discharged, the compiler emits no runtime check for that operation.

**Example: a bounds-check-free accessor**

~~~rust
pub fn at<'a, T, const N: usize>(xs: &'a [T; N], i: usize) -> &'a T
    requires { i < N }
    ensures  { result == xs[i] }
{
    &xs[i]   // no bounds check: the caller proved i < N
}
~~~

### 3.3 First-class ML numerics

**Scalar types**

| Type | Format | Notes |
|---|---|---|
| `f16` | IEEE binary16 | Conversions and arithmetic native where the hardware supports them, otherwise emulated by proved software sequences |
| `bf16` | bfloat16 | Widening to f32 is exact; narrowing uses round-to-nearest-even by default |
| `fp8_e4m3` | E4M3 (finite-only variant, as in OCP FP8) | Used for weights and activations; always paired with a scale |
| `fp8_e5m2` | E5M2 | Used for gradients |
| `f32` | IEEE binary32 | Default accumulator for reduced precision |
| `f64` | IEEE binary64 | Reference numerics |
| `tf32` | 19-bit tensor-core input mode | Not a storage type; an accumulation mode selected by `#[float_mode(tf32_inputs)]` on GPU kernels |

**Conversions**

- `x.to::<f32>()` widens exactly.
- `x.to_rounded::<bf16>(Rounding::NearestEven)` narrows.
- `v.cast::<f32>()` on `Simd<i32, N>` is a native vector conversion in MIR (`simd_cast`), never a scalar loop.
- Quantized types `q8`, `q4` and `i8` come with scale-aware dot products that lower to VNNI `vpdpbusd`, NEON `sdot`/`smmla`, or a proved scalar fallback.

**Float semantics and modes**

Each float operation is specified against IEEE 754 under a **float mode**, a compile-time value with these fields:

- rounding: nearest-even (default), toward zero, up or down
- subnormals: `keep` (default, IEEE strict) or `flush` (FTZ/DAZ)
- NaN policy: `allow` (default, for ML ergonomics: float operations may produce NaN and create no NaN obligation) or `forbid` (opt-in with `forbid_nan` on a function or `#[forbid_nan]` on a function, module or crate: each float operation must be proved not to produce NaN)

~~~rust
// IEEE strict: subnormals preserved, round to nearest even. NaN allowed (default).
pub fn layernorm_ref(x: &[f32]) -> Vec<f32> { ... }

// Opt in to proving that no NaN is produced.
#[forbid_nan]
pub fn layernorm_checked(x: &[f32]) -> Vec<f32> { ... }

// Fast mode: flush subnormals to zero. The contract records the mode,
// so proofs about results use FTZ semantics.
#[float_mode(ftz, daz)]
pub fn layernorm_fast(x: &[f32]) -> Vec<f32> { ... }
~~~

Rules:

1. The float mode is part of a function's signature for proof purposes. A caller in a different mode may call a callee only through an explicit mode-switch boundary, which the compiler inserts and which saves and restores MXCSR (x86) or FPCR (ARM64).
2. Around every foreign call, the runtime saves the float control register, sets the callee's declared mode, and restores it afterwards. A C library that turns on FTZ therefore cannot silently invalidate Krait float proofs, which is the failure Rattle's model is exposed to.
3. Changing the rounding mode is allowed only through the same scoped mechanism.
4. Proofs about floats use real-valued specifications with explicit error bounds when a contract needs them. Tier 1 discharges simple float goals with interval reasoning, and harder ones go to the floating-point SMT theory or to Tier 2.

### 3.4 Const-generic arithmetic and tensor shapes

Krait allows arithmetic in const-generic expressions and in array and shape positions:

- operators `+`, `-`, `*`, `/`, `%` on const parameters
- `min`, `max`, `ceil_div`
- shape concatenation and broadcasting as type-level functions

~~~rust
pub struct Tensor<T, S: Shape> { ... }          // S is a shape: a list of Dim
pub type Dim = usize;                           // static, or symbolic at run time

// Compile-time shape math
pub fn conv_out<const N: usize, const K: usize, const S: usize, const P: usize>()
    -> usize
{
    (N + 2 * P - K) / S + 1
}
~~~

**Shape checking**

- Shapes are lists of dimensions. A dimension is either a constant expression over const generics or a symbolic run-time value.
- Broadcasting follows NumPy rules. Compatibility is a VC.
- Matmul shapes: `[B, M, K] x [B, K, N] -> [B, M, N]`, with batch dimensions broadcast.
- A shape VC that mentions only const generics and linear arithmetic is decided by the shape solver (§4.2). If it can't be decided, the compiler emits a runtime check only in debug builds. In proved builds it reports an open goal, unless the programmer writes `#[runtime_check]`, which keeps the check and records it in the build report.

~~~rust
pub fn matmul<T: Float, const B: usize, const M: usize, const K: usize, const N: usize>(
    a: &Tensor<T, [B, M, K]>,
    b: &Tensor<T, [B, K, N]>,
) -> Tensor<T, [B, M, N]> { ... }

pub fn attention<const B: usize, const H: usize, const L: usize, const D: usize>(
    q: &Tensor<bf16, [B, H, L, D]>,
    k: &Tensor<bf16, [B, H, L, D]>,
    v: &Tensor<bf16, [B, H, L, D]>,
) -> Tensor<bf16, [B, H, L, D]> { ... }
~~~

### 3.5 Example (a): verified bf16 matmul kernel with const-generic shapes

~~~rust
use krait::simd::{Simd, dot_bf16_f32};   // lowers to vdpbf16ps / bfdot where available
use krait::tensor::{Tensor, Shape};

/// C[b, i, j] = sum_k f32(A[b, i, k]) * f32(B[b, k, j]), accumulated in f32.
#[total]
pub fn matmul_bf16<const B: usize, const M: usize, const K: usize, const N: usize>(
    a: &Tensor<bf16, [B, M, K]>,
    b: &Tensor<bf16, [B, K, N]>,
    c: &mut Tensor<f32, [B, M, N]>,
)
    requires { K % 32 == 0 }                 // kernel walks K in 32-lane blocks
    ensures  { forall b in 0..B, i in 0..M, j in 0..N {
                   c.new[b, i, j] == spec::dot_f32(a[b, i, 0..K], b[b, 0..K, j])
               } }
{
    for bb in 0..B {
        for i in 0..M {
            for j in (0..N).step_by(16) {
                let mut acc: Simd<f32, 16> = Simd::splat(0.0);
                for kk in (0..K).step_by(32) {
                    let av: Simd<bf16, 32> = a.load_row_block(bb, i, kk);
                    let bv: Simd<bf16, 32 * 16> = b.load_panel_bf16(bb, kk, j);
                    acc = dot_bf16_f32(av, bv, acc);
                }
                c.store_row_block(bb, i, j, acc);
            }
        }
    }
}
~~~

Proof notes:

- `a.load_row_block(bb, i, kk)` requires `kk + 32 <= K`. The loop invariant `kk + 32 <= K`, together with `requires { K % 32 == 0 }`, discharges it, so there are no bounds checks.
- The loop ranges are bounded by const generics, so the termination measure is trivial.
- The postcondition compares against a spec-level dot product with f32 accumulation. Rounding differences between SIMD and scalar order are allowed only if the contract says so. Here the spec fixes the accumulation order per block.
- `N % 16 == 0` is also needed. The compiler reports it as an open goal if the caller can't prove it, which is intended: the example shows the diagnostic.

A hand-written kernel can replace the body with verified assembly:

~~~rust
#[kernel(target = "x86_64+avx512bf16")]
asm fn matmul_bf16_avx512bf16<const M: usize, const K: usize, const N: usize>(...)
    implements matmul_bf16   // proved equivalent to the reference body
{ ... }
~~~

The kernel is checked against the reference body for all inputs that meet `requires`, as in Rattle's `asm fn`. Unlike Rattle, kernels stay enabled in library builds and across FFI, because the equivalence proof is attached to the kernel, not to the final executable.

### 3.6 Example (b): proved Python/C cdylib export with checked preconditions

A library that foreign code calls cannot assume the caller proved anything. Krait therefore splits each export into:

- a **proved inner function** with contracts
- a **boundary wrapper** that checks the preconditions at run time and converts failures into errors

~~~rust
// crate-type = "cdylib"
use krait::ffi::{BoundaryError, Slice};

/// Proved inner function: no runtime checks.
#[total]
pub fn scale_bf16<const N: usize>(x: &mut [bf16; N], s: f32)
    requires { s.is_finite() }
    ensures  { forall i in 0..N { x.new[i] == spec::round_bf16(x.old[i].to_f32() * s) } }
{ ... }

/// Boundary export: checks the precondition, validates the raw pointer and length,
/// and never lets a panic unwind into C or Python.
#[export(c, name = "krait_scale_bf16")]
pub extern "C" fn scale_bf16_boundary(ptr: *mut bf16, len: usize, s: f32) -> i32 {
    boundary! {
        check ptr_valid(ptr, len, align_of::<bf16>()), else BoundaryError::BadPointer;
        check s.is_finite(),                          else BoundaryError::Precondition;
        let x: &mut [bf16] = unsafe_boundary::slice_mut(ptr, len);
        scale_bf16_dyn(x, s);          // dynamic-length wrapper of the proved kernel
        Ok(0)
    }
}
~~~

Rules:

1. `#[export]` generates the wrapper. The wrapper is verified to check every `requires` of the inner function, and to validate pointer, length, alignment and aliasing assumptions that C or Python cannot express.
2. A panic inside an export becomes an error code (C) or an exception (Python). It never unwinds across the boundary.
3. The boundary's `unsafe_boundary` block is part of the trusted boundary code. It is small, reviewed, and listed in the build report.
4. Python buffers arrive through the buffer protocol or DLPack. The wrapper checks dtype, shape, strides and device, and the proved inner function receives a typed `View` or `ViewMut`.
5. The library keeps its proofs. There is no forced unproved mode for cdylibs.
6. The exported surface is a stable C ABI (`extern "C"`, fixed calling convention, versioned symbol names). Python uses a thin wrapper package that loads the shared library and calls that C ABI, for example through `ctypes` or `cffi`. Krait does not generate CPython extension modules.

**Python side (thin wrapper package over the stable C ABI)**

~~~python
import krait_kernels
krait_kernels.scale_bf16(weights_bf16_numpy_array, 0.5)   # raises KraitBoundaryError on bad dtype/shape
~~~

### 3.7 Example (c): safe mmap weight loading with a fault-aware contract

Rattle leaves `mmap` out of its model because another process can truncate a mapped file, after which touching the mapping raises SIGBUS. Krait models this explicitly instead of banning it.

~~~rust
use krait::fs::{MappedFile, MappedSlice, MapError};
use krait::tensor::{TensorHeader, DType};

/// A read-only mapping of a safetensors file.
pub fn load_weights(path: &Path) -> Result<MappedFile, MapError>
    effects(io)
{
    MappedFile::open_read_only(path)   // maps with PROT_READ, MAP_PRIVATE
}

pub fn tensor_bytes<'a>(m: &'a MappedFile, name: &str)
    -> Result<MappedSlice<'a, u8>, MapError>
{
    let h: TensorHeader = m.safetensors_header()?;
    let range = h.entry(name)?.byte_range();
    m.slice(range)                    // bounds checked against the mapped length
}

/// Reading from a mapping may fault if the file was truncated by someone else.
/// The contract says so: the result is Ok, or a defined Fault error.
pub fn copy_tensor(src: MappedSlice<'_, u8>, dst: &mut [u8]) -> Result<(), MapError>
    requires { dst.len() == src.len() }
    ensures  { result == Ok(()) ==> dst.new[..] == spec::file_bytes(src) }
    ensures  { result == Err(MapError::Fault) ==> spec::mapping_invalidated(src) }
{
    src.try_copy_to(dst)              // installs a scoped fault handler for the copy
}
~~~

**Fault model**

1. A `MappedSlice` may only be read through fault-aware accessors (`try_copy_to`, `try_read`, `try_iter`), or inside a `with_fault_handler` scope. Plain indexing on a `MappedSlice` is a compile error unless the mapping is **sealed**.
2. **Sealed mappings** are mappings that cannot be truncated:
   - a Linux `memfd` sealed with `F_SEAL_SHRINK | F_SEAL_WRITE`, optionally after copying the file into it
   - a file opened with a mandatory or advisory lock that the platform enforces, where available
   - a private copy

   For sealed mappings, `MappedSlice` implements normal indexing, because SIGBUS from truncation is impossible.
3. For unsealed mappings, the runtime installs a signal handler for SIGBUS (Linux) and for the Mach exception or SIGBUS on macOS. A fault inside a fault-aware scope sets a thread-local flag, and the accessor returns `Err(MapError::Fault)`. A fault outside any scope aborts with a diagnostic that names the mapping.
4. The semantics treats a faulting access as a defined event with two outcomes, normal or fault, so contracts can state both, as above.
5. `mlock`, `madvise` (prefetch, huge pages) and `O_DIRECT` reads are available as ordinary IO operations with their own contracts.

### 3.8 Other language features carried over from Rattle

- `async`/futures with pinning. The self-hosted compiler currently accepts an `async fn` with up to four integer, `bool`, float, enum, unit, raw pointer, ref, struct, array, SIMD, mapped slice, `str`, or `Buf` parameters and an integer, `bool`, float, enum, unit, raw pointer, struct, array, SIMD, mapped slice, `str`, or `Buf` result. A captured reference keeps its borrow for the rest of the caller. Fixed-length array references, SIMD references, tensor references, slice references, and const-generic array values and references are accepted as parameters. A slice reference carries its length. An `async fn` may take a by-value `Tensor` and return a by-value `Tensor`, a const-generic array, or a reference to an integer, `bool`, float, enum, unit, struct, `str`, `Buf`, fixed-length array, const-generic array, SIMD value, tensor, slice, or DeviceTensor. A returned slice carries the length of the first slice parameter. By-value slices `[T]` are accepted as parameters and results. A by-value slice carries its length, and a fixed-length array or a slice reference may be passed to it. Raw pointers to arrays, SIMD, tensors, and slices are accepted as parameters and results. Calling it returns a `Future` and captures the arguments. `pin` returns a linear `PinnedFuture`, and `block_on` runs that pinned future and returns the result. Other parameter and result types are still planned.
- leveled locks for deadlock freedom (optional)
- trait contracts
- termination measures for loops and recursion
- a verified kernel form (`asm fn` / `#[kernel]`)

---

## 4. Verification architecture

### 4.1 Two-tier model

| Tier | Engine | Purpose | Target latency |
|---|---|---|---|
| Tier 1a | Decidable fragment: linear integer arithmetic, shape arithmetic, bounds, simple congruence | Most bounds, overflow and shape goals | Milliseconds per function |
| Tier 1b | SMT: Z3 (default) and CVC5 behind one solver port (QF_LIA, QF_BV, arrays, floating-point theory, quantifiers with patterns) | Remaining obligations, loop invariants supplied by annotations | Sub-second per function for typical code |
| Tier 2 | Deep verification: the Krait-native proof checker, a small auditable kernel of Krait's own that checks explicit proof terms, used for separation-logic proofs of unsafe code and hard functional specs | Optional, per function or crate | Unbounded; run in CI, not in the edit loop |

- Every goal goes to Tier 1 first.
- If Tier 1 cannot prove a goal, the diagnostic says whether the goal is **false** (with a counterexample) or **unknown** (with the reason: quantifiers, nonlinear arithmetic, missing invariant).
- Unknown goals can be annotated with hints (`prove!`, loop invariants, lemmas) or sent to Tier 2.
- Proof results are cached per function, keyed by a hash of the function body, its contracts, and the contracts of its callees. Editing one function rechecks only that function and the callers whose assumptions changed.

### 4.2 VC generation

1. **Borrow check and type check** produce typed HIR.
2. **Lower to MIR** in SSA-like form with explicit places.
3. **Ownership and permission facts** from the borrow checker become assumptions (for example, non-aliasing of `&mut`).
4. **Weakest-precondition generation** walks each MIR function backwards from its `ensures` and from each implicit obligation, producing VCs.
5. **Loop invariants:** inferred for simple counted loops (bounds, monotonic indices), otherwise annotated.
6. **Shape solver:** normalizes shape expressions to polynomials over const generics and decides linear equalities and inequalities. Broadcast and matmul rules are built-in lemmas.
7. **SMT encoding:** integers as mathematical integers with range constraints, bit-vectors for wrapping arithmetic, arrays for slices and tensors, and the floating-point theory for float goals.

### 4.3 Agent-friendly diagnostics

Every failed or unknown goal produces a JSON record:

~~~json
{
  "code": "K0301",
  "kind": "bounds",
  "status": "false",
  "function": "matmul_bf16",
  "span": {"file": "src/kernels/matmul.kr", "line": 24, "col": 31},
  "obligation": "kk + 32 <= K",
  "assumptions": ["K % 32 == 0", "kk < K", "kk % 32 == 0"],
  "counterexample": {"K": 48, "kk": 32, "note": "loop step 32 with K = 48 leaves kk = 32, kk + 32 = 64 > 48"},
  "suggested_fixes": [
    "add requires { K % 32 == 0 } and clamp the tail with a scalar loop",
    "change step to a divisor implied by requires"
  ],
  "trust": []
}
~~~

- The schema is versioned.
- Counterexamples give concrete values for parameters and inputs.
- Suggested fixes are hints, never applied automatically.
- Mutation check: as Rattle's skill recommends, the tool can break a body on purpose (`krait mutate`) and confirm that the build then fails. This catches contracts that are too weak.

### 4.4 Trust boundaries and axioms

- `unsafe { ... }` marks code the borrow checker cannot verify. It must be proved in the logic (Tier 1 with permission facts, or Tier 2 separation logic).
- `unsafe_axiom("reason") { ... }` marks an assumption the checker accepts without proof. Each use is recorded.
- Foreign functions declare contracts. Those contracts are axioms.
- **Axiom manifest:** every build writes `<artifact>.axioms.json`, listing each axiom, its source (foreign contract, `unsafe_axiom`, hardware model), and the functions that rely on it. CI can fail on new axioms through an allowlist.

### 4.5 Proved cdylib, Python extensions and C/CUDA FFI

**Exports (Krait called from outside)**

- Generated boundary wrappers (§3.6) check preconditions and validate memory.
- The inner functions keep their proofs.
- The exported library's report lists the boundary wrappers as reviewed trusted code.

**Imports (Krait calling outside)**

- `extern "C"` declarations carry contracts. Calls either prove the precondition or, with `#[boundary_check]`, check it at run time.
- Callbacks from C into Krait go through generated trampolines that check the callback's preconditions and catch panics.
- Verified kernels (`#[kernel]`) may be used in programs that call foreign code, because the kernel's equivalence proof is independent of the link.

**CUDA and GPU libraries**

- GPU driver and library calls (CUDA driver API, cuBLAS, Metal) are foreign calls with contracts, for example that a device pointer is valid for `n` elements of dtype `T`.
- Device buffers are typed as `DeviceTensor<T, S, D>`, where `D` is the device. Host and device tensors cannot be mixed without an explicit copy.
- GPU kernels written in Krait are compiled from MIR (§5.4) and verified with the same contracts. The GPU execution model is assumed, and that assumption is listed in the manifest.

### 4.6 Backend trust

In v0 the code generators are trusted. Optional **translation validation** in deep mode checks, per function, that the generated machine code refines the MIR. It does this with SMT over a model of the emitted instructions, similar in spirit to Alive2. A verified backend can be a later project.

---

## 5. Compiler and runtime architecture

### 5.1 Pipeline

~~~
.kr source
  │  lexer, parser, name resolution, macro expansion (declarative only in v0)
  ▼
AST ──► HIR (type check, const-generic evaluation, shape normalization)
  │
  ▼
Borrow check (Polonius-style loans) + linearity check
  │
  ▼
Typed MIR  (native ops: simd_cast, simd_dot, tensor_matmul, fp8/bf16 convert,
  │         float_mode_switch, fault_scope, atomic with explicit ordering)
  │
  ├──► VC generation ──► shape solver ──► SMT (Z3/CVC5) ──► [Tier 2 deep proofs]
  │         │                                   │
  │         └── diagnostics (JSON + counterexamples) ◄┘
  ▼
Codegen
  ├── Dev: LLVM O0/O1, compile-once generics + witness tables, incremental object cache
  └── Release: LLVM O3, selective monomorphization of hot generic kernels
                (MLIR optional later for tensor/GPU lowering)
  │
  ▼
Object files ──► linker ──► executable / cdylib (stable C ABI; Python via thin wrapper) / GPU module
~~~

### 5.2 MIR

MIR is a typed control-flow graph of basic blocks with explicit places, as in Rust. Krait adds ML-oriented operations so that lowering does not lose information:

- `simd_cast<Src, Dst, N>`: vector conversions, including int↔float, bf16↔f32 and fp8↔f16/f32
- `simd_dot` and `simd_dot_i8`: dot products, lowered to VNNI, BF16 dot, NEON dotprod/I8MM or SVE2
- `tensor_*`: shape-checked tensor primitives that lower to loops, BLAS calls or GPU kernels
- `float_mode_switch`: save, set and restore MXCSR/FPCR
- `fault_scope_begin` / `fault_scope_end`: mapped-memory fault handling
- atomics with explicit orderings, including `Relaxed`

MIR semantics define:

- integer overflow as undefined unless wrapping, so it must be proved absent
- float results per float mode
- memory faults on mappings
- atomics under the C11 model

### 5.3 Generics and compile speed

- **Compile-once generics:** a generic function is compiled once. It receives a **witness table** that describes the sizes, alignments, drop glue and trait methods of its type arguments. This is Swift's approach, and Rattle's.
- **One backend, LLVM, from Phase 1:** LLVM handles both fast dev builds (O0/O1) and release builds (O3).
- **Dev builds:** LLVM at O0/O1 with compile-once generics and witness tables. Incremental mode caches per-function machine code keyed by content hash, and re-links changed objects.
- **Release builds:** LLVM O3 with selective monomorphization, which specializes hot generic kernels, chosen by profile or by `#[specialize]`, while cold generic code stays shared.
- **Target:** under 100 ms from edit to binary for incremental dev builds on medium crates. This is to be measured with a benchmark suite in CI.

### 5.4 Backends and targets

| Target | Phase | Dev builds | Release builds | Vector / matrix ISA |
|---|---|---|---|---|
| x86-64 Linux (`x86_64-unknown-linux-gnu`) | Phase 1 | LLVM O0/O1 | LLVM O3 | AVX2 baseline; AVX-512, AVX-VNNI, AVX-512-BF16, AMX optional via target features |
| aarch64 Linux (`aarch64-unknown-linux-gnu`) | Phase 1 | LLVM O0/O1 | LLVM O3 | NEON, dotprod, I8MM, BF16, SVE2 |
| aarch64 macOS (`aarch64-apple-darwin`) | Phase 1 | LLVM O0/O1 | LLVM O3 | NEON, BF16 where available |
| x86-64 Linux musl (`x86_64-unknown-linux-musl`) | Release | LLVM O0/O1 | LLVM O3, static | AVX2 baseline |
| aarch64 Linux musl (`aarch64-unknown-linux-musl`) | Release | LLVM O0/O1 | LLVM O3, static | NEON |
| x86-64 macOS | Later (best effort) | LLVM O0/O1 | LLVM O3 | AVX2 |
| NVIDIA GPU | Phase 3 | n/a | MIR → NVVM/PTX (via LLVM NVPTX) or CUDA C emission | Tensor cores through vendor libraries first |
| Apple GPU | Phase 3 | n/a | MIR → Metal Shading Language or AIR | MPS for library kernels |

**Go-style static cross-compilation**

- `krait build --target` accepts `linux-amd64` / `linux-x86_64`, `linux-arm64` / `linux-aarch64`, and `darwin-arm64` / `macos-arm64` in addition to the LLVM triples above.
- `--static` requests a static link. Standalone Linux executables default to static linking when a static libc/CRT or `lld` static path is available, and otherwise fall back with a diagnostic.
- A successful static Linux link has no `NEEDED` dynamic entries (`ldd` reports `not a dynamic executable`).
- Release packaging writes `dist/krait-<version>-<go-target>.tar.gz` containing the standalone compiler, `libkrait_runtime.a`, `LICENSE`, and `README.md`, plus `dist/SHA256SUMS`. The self-hosted `krait release` command writes those archives and `SHA256SUMS` without invoking `crates/`; its archive links the Krait runtime into `krait` instead of shipping `libkrait_runtime.a`. See `docs/RETIRING_RUST.md`.

**GPU lowering**

- A function marked `#[gpu_kernel]` is checked for GPU-legal MIR: no heap allocation, no host IO, bounded loops or explicit grid/block mapping.
- Its contracts include launch-shape obligations, such as `thread_id < n`, which remove bounds checks in the kernel.
- Host-side launch wrappers are proved to pass buffers of the right size and dtype.

### 5.5 Systems runtime

**Allocator**

- Thread-caching, segment-based design (mimalloc-style).
- One huge-page policy per segment class, so adjacent mappings have matching flags and the kernel can merge them. Large tensor arenas reserve contiguous address ranges with `PROT_NONE` and commit on demand.
- No fixed cap from mapping fragmentation. Limits come from the OS address space and memory.
- Optional arena and pooling allocators for per-step ML scratch memory.

**IO and memory**

- `mmap`, `munmap`, `mprotect`, `madvise`, `mlock`/`munlock`, `O_DIRECT`, and io_uring on Linux.
- `MappedSlice` with the fault model in §3.7.

**Parallelism and placement**

- Thread pools with affinity (`sched_setaffinity` on Linux, affinity hints on macOS).
- NUMA placement (`mbind`, `set_mempolicy`) on Linux.
- Shared-memory segments for inter-process tensor exchange, with ownership contracts.
- Process spawning and pipes.

**Atomics**

- True `Relaxed`, `Acquire`, `Release`, `AcqRel` and `SeqCst` orderings, lowered to the target's instructions with the C11 memory model.

**Float control**

- Save and restore of MXCSR/FPCR around foreign calls and at mode-switch boundaries.

**Foreign boundaries**

- Panic-to-error conversion at exports.
- Signal handling for mapping faults.

### 5.6 Tooling

- `krait build`, `krait check` (verify only), `krait test`, `krait prove --deep`, `krait mutate`, `krait axioms`.
- Package lockfile: `krait pkg` reads `krait.toml` and writes `krait.lock`. A package version is the git tag. Path dependencies and git modules are resolved at an exact tag or a SemVer version range (`MAJOR.MINOR.PATCH` with optional `-rc.N`, caret/tilde, and comma-separated bounds; for example `"github.com/example/core" = "^1.2.0"`), including transitive dependencies, and recorded in the lock with the tag, commit, and SHA-256 of the tagged files. Stable constraints that do not name a `-rc.N` bound never select prerelease tags; opt in with an exact pin or a bound such as `>=1.0.0-rc.1, <1.0.0`. A path dependency may be edited locally. `krait pkg --warn` turns a git package checksum mismatch into a warning. Release tags for the compiler are SemVer `vMAJOR.MINOR.PATCH` with optional `-rc.N` (marked prerelease on GitHub Releases).
- Language server: `krait lsp` answers `initialize` and publishes diagnostics with inline goal status. `textDocument/didChange` rechecks the full document, and `textDocument/didClose` clears the diagnostic. The server stays alive on a stdio pipe. Hover returns the `fn` signature line. Definition, references, implementation, document symbols, and workspace symbols use a reduced identifier scan. `textDocument/diagnostic` returns a pull report. `textDocument/completion` returns the function names in the open document.
- Agent skill describing the diagnostic schema and the proof-repair loop. The skill ships in `plugins/krait/skills/krait-diagnostics/` and in the project skill directories Grok Build scans. Grok Build starts the server from `.grok/lsp.json` or from the plugin `.lsp.json`. `krait` must be on `PATH`.

### 5.7 Implementation architecture (compiler codebase)

- **Host language:** Krait, in `selfhost/`.
- **Clean architecture:**
  - `domain`: syntax, types, MIR semantics
  - `application`: use cases such as check, build and prove
  - `ports`: traits for solver, backend, file system
  - `adapters`: Z3/CVC5 bindings, LLVM, the Krait-native Tier 2 checker, OS runtime
- Dependencies point inward. Solver and backend are replaceable behind ports.
- Unit tests use in-memory fakes. Integration tests run the real solvers and backends.

---

## 6. Phased roadmap and locked-in decisions

### 6.1 Roadmap

All phases use strict TDD (a failing test before production code), clean architecture, and merge commits only, with no force pushes.

**Phase 1: core language and fast dev loop**

- Lexer, parser, name resolution for the core language.
- Type checker, const generics with arithmetic, shape normalization.
- Ownership, Polonius-style borrow checker, linearity.
- Contracts, VC generation, shape solver, SMT Tier 1 with Z3 (default) and CVC5 behind one solver port.
- Structured JSON diagnostics with counterexamples.
- `f16`, `bf16`, `fp8_e4m3`, `fp8_e5m2`, `f32`, `f64` scalar types with conversions; NaN allowed by default, `forbid_nan` / `#[forbid_nan]` opt-in.
- LLVM backend from the start: O0/O1 dev builds with compile-once generics, witness tables and an incremental cache, and O3 release builds.
- Targets: x86-64 Linux (`x86_64-unknown-linux-gnu`), aarch64 Linux (`aarch64-unknown-linux-gnu`), and aarch64 macOS (`aarch64-apple-darwin`).
- Repository `BillSchumacher/krait`, licensed MITNC-1.0 (`LicenseRef-MITNC-1.0`, MIT No Claude). The license is source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5).
- Exit criteria: bounds-check-free proved builds for sample kernels; debug and unproved builds memory-safe; edit-to-binary latency measured.

**Phase 2: systems and interop for ML**

- SIMD types with native vector casts and dot products; AVX-512/VNNI, NEON dotprod/I8MM, SVE2 lowering.
- Scoped float modes and foreign-call float-state save/restore.
- Proved `cdylib` with a stable C ABI, generated boundary wrappers and axiom manifests, plus the thin Python wrapper package over that ABI.
- C FFI with callbacks through checked trampolines.
- Mapped files: `map_open`, `map_try_u8`, `map_lock`, `map_advise`, `read_direct`, and `map_seal`. `map_u8` reads a sealed mapping. `MappedSlice` is read with `slice_try_u8`. Indexing a `MappedSlice` is a compile error. `slice_seal` returns a `SealedSlice`, which allows indexing. `slice_try_copy` copies a slice into a `Buf` and returns `-1` on a fault. `fault_enter` and `fault_leave` bound a fault scope for `slice_u8`. A fault outside that scope aborts with `mapped file fault`. `slice_iter` starts a fault-aware walk, and `slice_next` returns the next byte, `-2` at the end, or `-1` on a fault.
- Scalable allocator, NUMA, affinity, shared memory, true relaxed atomics.
- Exit criteria: a Python-callable bf16 kernel library with proofs kept; loading a multi-GB safetensors file by mmap.

**Self-hosting (required before release)**

- The previous release's static `krait` binary is the bootstrap compiler.
- Stage 0: `str`, unit `enum`/`match`, file IO and print builtins, and a lexer written in Krait (`selfhost/lexer.kr`) compiled by the host.
- Later stages: structs, growable buffers, modules, then parser, type checker, and codegen in Krait.
- Stage 1 implementation notes: named structs support field access and literals; `Buf` is a linear growable byte buffer with `buf_new`, `buf_push`, `buf_len`, and `buf_byte`; `mod name;` loads `name.kr` beside the current file, inline `mod name { ... }` is also accepted, and `use name::item;` brings a module item into scope. Qualified calls use `name::item(...)`. The accepted multi-file module and grouped/glob import design (directory-as-module, `use mod::{…}` / `use mod::*`, `K0103` ambiguity) is in [docs/specs/modules-and-imports.md](specs/modules-and-imports.md); the self-hosted tree adopts that syntax only after the `v0.1.12` bootstrap pin.
- Stage 2 start: `selfhost/parser.kr` tokenizes and parses `examples/add.kr` and prints the function count. Mutable references are affine so a `&mut Buf` parameter can be used more than once; the borrow checker still rejects overlapping mutable loans.
- Stage 2: `selfhost/lex.kr` records token kinds with source spans, and `selfhost/parser.kr` recursively parses functions, parameters, lets, ifs, and calls in `examples/add.kr`.
- Stage 3: `selfhost/typeck.kr` checks `examples/add.kr` and rejects `examples/type_error.kr`.
- Stage 4: `selfhost/codegen.kr` emits C for `examples/add.kr`. `buf_str` turns a `Buf` into `str` so the generated C can be written with `write_file`. Integer `as` casts use trunc/zext/sext, `!` is boolean not, and module-prefixed struct names keep their fields.
- Stage 5: `arg_count` and `arg` expose process arguments. The host wraps Krait `main` so the runtime can read `argv`.
- Stage 6: `selfhost/krait.kr` is a compiler written in Krait. It accepts `krait check`, `krait build`, `krait test`, `krait axioms`, and `krait release`, and the link flags `--target`, `--static`, `--dynamic`, `--unproved`, `--runtime libkrait_runtime.a`, `--emit-c`, and `-o`.
  - `check` and `build` print the host diagnostic text for the errors this subset catches. `axioms` prints the JSON manifest, emitting `foreign contract` entries for `extern "C"` declarations (and `foreign contract: gpu vendor library` for `cublas`, `cuda`, `metal`, or `mps` names), plus `float_mode:<fn>`, `gpu_kernel:<fn>`, and `callback:<fn>` entries.
  - `-o` links the emitted C with `clang`. `--static` passes `-static -fuse-ld=lld`. `--dynamic` keeps a shared libc. The emitted C declares the subset runtime ABI.
  - The driver compiles `selfhost/runtime.kr` and links `selfhost/rt_amd64.s` or `selfhost/rt_arm64.s`, so `--runtime` is an optional extra archive rather than a required `libkrait_runtime.a`.
  - `--target` accepts the host's Go-style aliases and triples, and any other value is forwarded to `clang`.
  - A proved build drops an overflow, division, or bounds check whose bounds were discharged, and rejects the rest with `K0302`, `K0303`, or `K0301`. A name assigned in a loop loses its initializer bounds. A `while` comparison against a literal restores that bound for the loop body, so `step = step + 1` inside `while step < 40` discharges. `--unproved` and `--debug` keep those checks as calls to `krait_panic_overflow` or `krait_panic_bounds`. An `--unproved` array index is an lvalue, so a store through that index compiles.
  - A parse error (`expect` mismatch) is `K0001`, a missing `mod name;` file is `K0002`, duplicate function definitions are `K0101`, and unresolved names are `K0102`. Inline `mod name { ... }` modules are accepted, including a struct, enum, or function declared in the module. Two live named borrows of one place conflict with `K0402` when either is mutable, and an assignment to a borrowed place is `K0403`. Temporary borrows check those loans and do not create new ones. Unused owned linear values (`Buf`, `Tensor`, `DeviceTensor`, excluding `_`) are rejected with `K0502`, and using or consuming a moved linear value is rejected with `K0501`.
  - The unit type `()` is accepted on function returns, parameters, and `let` bindings. A unit value is emitted as a discarded C expression, and a unit `main` returns 0. The never type `!` is accepted on function returns (lowered to C `void`) and coerces to any expected type.
  - `exec(path, args)` runs the linker; `args` is a `Buf` of NUL-separated arguments.
  - The host builds that compiler; the resulting binary compiles `selfhost/krait.kr` again, and the second-generation compiler compiles the same sources.
- Arrays: the self-hosted compiler accepts arrays of `bool` and the host scalar types, including `[i64; N]`, `[f64; N]`, `[f16; N]`, and `[bf16; N]`, plus array literals, indexing, references to those arrays and to array literals, by-value array parameters, array returns, and whole-array assignment. Struct fields may hold those arrays, an array element may itself be a fixed-length array, and arrays may hold `str`, `Buf`, a struct, or a unit enum. A by-value `[T; N]` parameter copies the argument, so a store in the callee leaves the caller unchanged. A literal `N` is from 1 to 255. An annotated array literal may use integer literals for an integer element type and float literals for a float element type. A by-value array is emitted as a C wrapper struct so the value can be passed, returned, and assigned.
  - A function may declare generic type parameters (`<T>`, lowered as opaque `void*` / `void**`) as well as several `const` parameters and use those names as array lengths or `Tensor` dimensions. Lengths may be const expressions such as `N+1`, `2+1`, and `N+M`, as well as `min(a, b)`, `max(a, b)`, and `ceil_div(a, b)` (evaluated on literals, name-validated when symbolic). A length that names several const parameters passes each of them as the argument's length. The call infers each length from the argument. Slice parameters `&[T]` and `&mut [T]` accept a reference to a fixed-length array. A by-value slice `[T]` accepts a fixed-length array or a slice reference and carries that length. `forall` is a bool expression whose value is its body. A block is an expression, so `{ let x: i32 = 4; x }` can be the value of a function or a `let`.
  - A constant index outside a literal length is `K0301` (`5 < 4`). A proved build rejects a dynamic index that `requires` or a `for i in 0..N` loop does not show to be in range, with `K0301`. The constant index `0` is proved for `[T; N]`. `requires` may wrap that fact in `forall`, and `requires` and `ensures` may repeat in either order. A conjunction keeps the tighter bound (`i < 4 && i < 5`). A disjunction such as `i < 4 || i < 1` leaves the index unproved. Assigning `xs[i] = ...` keeps the bounds of `i`. Arrays may hold references such as `[&i32; 1]`.
  - `pub` on an item is accepted and does not change the emitted C. `examples/at.kr` is the const-generic accessor. `examples/failing_bounds.kr` is the missing bounds proof.
- Numerics: the self-hosted compiler accepts the host integer widths, `f16`, `bf16`, `fp8_e4m3`, `fp8_e5m2`, `f32`, `f64`, float literals, `for` loops over `0..N`, `to::<T>()` for those scalar types and `bool`, `is_finite()` / `is_nan()` on float types, borrowed `Tensor` values with multi-index access, raw pointers `*const T` / `*mut T`, `Simd<T, N>` (supporting `.cast::<T>()`), and `DeviceTensor<T, S, D>` (rejecting cross-device and host-vs-device mismatches with `K0201`). An `f64` value is emitted as C `double`, and an `i64` value is emitted as C `long long`. A float literal may initialize any of those float types; a named value of a different float type may not. `to::<T>()` converts by numeric value, so `3.9.to::<i32>()` is `3`. Proved builds reject unproved float binary operations inside `#[forbid_nan]` with `K0304` unless `requires` mentions `is_finite`. Calls to host IO builtins inside `#[gpu_kernel]` are rejected with `K0340`. `examples/forbid_nan_scale.kr`, `examples/dot_bf16.kr`, and `examples/matmul_bf16.kr` compile and their `main` functions return 0.
- Enums and foreign calls: the self-hosted compiler accepts unit `enum` declarations, `Enum::Variant` literals, `match` arms with a variant or `_`, and `extern "C"` blocks. An extern function is emitted as a C prototype, and a call uses that symbol. `examples/gpu_dot.kr` checks.
- Exit criteria: a Krait compiler written in Krait compiles itself, and that compiler can compile the same sources. Release does not ship until this loop works.
- Bootstrap verification: `scripts/verify-selfhost-bootstrap.sh` runs stage0 → stage1 → stage2 → stage3. Stage 0 is `KRAIT_BIN`, the previous release compiler.
  - CI passes the previous static self-hosted release (`v0.1.10`) via `scripts/ci-bootstrap.sh` and does not invoke cargo.
  - Each stage after stage 0 is linked by the self-hosted driver, not by the shell script.
  - The check requires that stage2 and stage3 emit identical C for `selfhost/krait.kr`, then runs stage3 on `examples/add.kr` and `examples/type_error.kr`.
- Rust retirement: the parity checklist in `docs/RETIRING_RUST.md` is complete (12/12). `crates/` is removed. The previous static `krait` release binary (`v0.1.10`) is the bootstrap compiler. Implicit generic calls, SMT contract checks, `#[specialize]` clones, `#[grad]` scalar derivatives, `cdylib` exports, and GPU PTX/Metal files are implemented in `selfhost/`.
- Remaining planned work, and the order for doing it, is in `docs/REMAINING.md`.

**Phase 3: autodiff, GPU and release optimization**

- MIR-level reverse-mode autodiff: a tape or graph built from MIR ops, with shape and definedness proofs for backward ops.
- CUDA PTX and Metal kernel lowering; typed device tensors; vendor-library bindings with contracts.
- Selective monomorphization for hot kernels in LLVM O3 release builds; optional MLIR for tensor/GPU lowering.
- Optional translation validation and the Krait-native Tier 2 proof checker.
- Exit criteria: train a small transformer end to end on CPU and GPU from Krait, with proved shapes and memory safety; release performance compared with Rust/LLVM and PyTorch baselines.
- Phase 3 implementation notes: reverse-mode scalar gradients are built from MIR; matmul backward shapes are checked with the shape solver.
  - `#[gpu_kernel]` rejects host IO and lowers to NVPTX/PTX and Metal. `DeviceTensor` cannot mix with host `Tensor`. Vendor GPU calls appear in the axiom manifest.
  - Release O3 emits `*_specialized` clones for `#[specialize]`. The Tier 2 kernel checks explicit proof terms. Translation validation checks MIR adds against LLVM.
  - `examples/tiny_transformer.kr` trains on CPU and the GPU path emits PTX/Metal before the same training math. Hosts without an NVIDIA GPU or PyTorch still emit PTX/Metal and record PyTorch as unavailable.

### 6.2 Locked-in decisions

Bill locked these decisions on Dec 20, 2026. They are final for v1.

| # | Decision | Locked choice |
|---|---|---|
| 1 | Language name | Krait |
| 2 | Host implementation language | The released compiler is written in Krait and compiles itself; the previous release binary bootstraps the next one |
| 3 | Phase 1 codegen backend | LLVM from the start, for both fast O0/O1 dev builds and O3 release builds, with compile-once generics and witness tables for fast incremental dev builds and selective monomorphization for hot kernels in release |
| 4 | Tier 1 SMT solver | Both Z3 and CVC5 behind one solver port, Z3 as default |
| 5 | Tier 2 deep proof engine | Krait-native proof checker: Krait's own small, auditable kernel |
| 6 | Default float NaN policy | NaN allowed by default for ML ergonomics; `forbid_nan` / `#[forbid_nan]` opt-in |
| 7 | Reduced precision (fp8) | Phase 1: `fp8_e4m3` and `fp8_e5m2` scalar types and conversions, alongside `f16`, `bf16`, `f32` and `f64` |
| 8 | Python interop | Stable C ABI plus a thin Python wrapper package |
| 9 | Phase 1 target platforms | x86-64 Linux (`x86_64-unknown-linux-gnu`), aarch64 Linux (`aarch64-unknown-linux-gnu`), and aarch64 macOS (`aarch64-apple-darwin`) |
| 10 | Repository | Public GitHub repository `BillSchumacher/krait` (https://github.com/BillSchumacher/krait) |
| — | License | MITNC-1.0 (`LicenseRef-MITNC-1.0`, MIT No Claude); source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5) |
| 11 | Modules / imports | Single-file `mod name;` remains; directory-as-module and grouped/glob `use` per [docs/specs/modules-and-imports.md](specs/modules-and-imports.md) |
| 12 | Versioning | SemVer `vMAJOR.MINOR.PATCH` with optional `-rc.N` prereleases (marked prerelease on GitHub Releases) |

---

## Appendix A. Glossary

- **VC:** verification condition, a logical formula that must be proved for a program point to be safe or correct.
- **Witness table:** run-time table of type layout and methods passed to compile-once generic code.
- **FTZ/DAZ:** flush-to-zero and denormals-are-zero, CPU modes that replace subnormal floats with zero.
- **Sealed mapping:** a memory mapping that cannot be truncated, so reading it cannot raise SIGBUS from truncation.
- **Axiom manifest:** the list of assumptions a build relied on.
- **MITNC:** MIT No Claude. Canonical text: MIT + NO CLAUDE License (MITNC-1.0), SPDX `LicenseRef-MITNC-1.0`. Source-available (not OSI-approved open source, as the Anthropic/Claude exclusion does not satisfy OSD Clause 5).
- **`forbid_nan`:** opt-in mark that makes float operations prove they do not produce NaN.

## Appendix B. Sources

- Modules and imports (multi-file, grouped/glob): [docs/specs/modules-and-imports.md](specs/modules-and-imports.md)
- Related work and full citations: [docs/RELATED_WORK.md](RELATED_WORK.md)
- Rattle repository: https://github.com/anthropics/rattle (commit 3237c1496)
- Rattle related work: https://github.com/anthropics/rattle/blob/main/rattle/RELATED_WORK.md
- Rattle notices: https://github.com/anthropics/rattle/blob/main/NOTICE
- Third-party ML audit of Rattle: https://macintog.github.io/rattle-ml-audit/
- Community ML library in Rattle: https://github.com/ZW471/ml-with-rattle
- Krait repository: https://github.com/BillSchumacher/krait
