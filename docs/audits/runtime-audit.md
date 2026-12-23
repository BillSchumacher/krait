# Runtime audit and Phase 2 baselines

Issue #168. This note records the current self-hosted runtime, the measured
release-mode baselines, and small independent Phase 2 slices.

Krait is licensed under MITNC-1.0 (`LicenseRef-MITNC-1.0`). The license is
**source-available (not OSI-approved open source)**.

## Scope

Inspected:

- `selfhost/runtime.kr` — strings, `Buf`, files, args, exec, bump allocator
- `selfhost/rt_amd64.s` and `selfhost/rt_arm64.s` — syscall / Darwin-adjacent host layer
- `selfhost/rt_map.c` — mapped files, fault scopes, `read_direct`
- `selfhost/rt_async.c` — single-slot futures
- `selfhost/rt_darwin.c` — Darwin POSIX shim
- `python/krait_runtime` — ctypes `cdylib` wrapper
- `selfhost/cdylib.kr` — generated C ABI boundary wrappers
- `selfhost/emit_ty.kr` — SIMD lowered as a C struct of lanes

Canonical example: [`examples/runtime_buf.kr`](../../examples/runtime_buf.kr).

## ABI summary

| Object | Layout |
|---|---|
| bump heap | `anchor()` → 64-byte page: `+0` cursor, `+8` end, `+16` argc, `+24` argv, `+32` lock level |
| `str` | pointer to `{ usize len; u8 bytes[len]; u8 0 }` |
| `Buf` | pointer to 24-byte `{ usize data; usize len; usize cap }` |
| `krait_sys_mmap(len)` | writable anonymous mapping, or `0` |
| mapped file | one process-global mapping; `map_try_u8` returns the byte or `-1` |
| `cdylib` bf16 dot | `krait_dot_bf16(uint16*, uint16*) -> float`; boundary form adds `len` and `out` |

`python/krait_runtime` truncates IEEE float32 to bf16 by taking the high 16 bits.

## Findings

### Correctness and memory safety

1. **Bump heap never frees.** `alloc` (`selfhost/runtime.kr:19-37`) maps 64 KiB
   chunks and advances a cursor. There is no `munmap` or reuse. A failed mmap
   returns `0`; `buf_new` (`runtime.kr:214-219`) then stores through that null
   object pointer.

2. **`read_file` growth is quadratic in RSS.** `read_file`
   (`runtime.kr:142-166`) reallocates an exact-size bump block every 1024-byte
   read and abandons the previous block. A 1,000,000-byte file keeps about
   500 MiB of dead payload. The baseline below measured `maxrss_kb=480836`.

3. **`Buf` growth abandons the old payload.** `grow_buf`
   (`runtime.kr:199-211`) doubles capacity from 8 and copies into a fresh bump
   block. `cap * 2` is unchecked. `buf_push` silently returns if growth fails
   (`runtime.kr:222-228`).

4. **`print_i32` allocates on every call.** `runtime.kr:109-133` bump-allocates
   a 16-byte digit buffer. The newline allocation is at `runtime.kr:137`. Both
   blocks leak.

5. **`map_open` leaks the previous mapping.** `krait_map_open`
   (`selfhost/rt_map.c:47-81`) closes the previous fd and overwrites
   `krait_map_addr` without `munmap`.

6. **`map_try_u8` does not check the mapping address.**
   `krait_map_try_u8` (`rt_map.c:219-226`) rejects `addr == 0` and
   `i >= krait_map_n`, then reads `addr + i`. A stale address can read the
   wrong page. `krait_slice_u8` (`rt_map.c:147-153`) does check
   `addr == krait_map_addr`.

7. **Fault handlers are process-global and sticky.** `krait_slice_u8` outside a
   fault scope (`rt_map.c:172-177`) installs SIGBUS/SIGSEGV handlers and never
   restores the previous handlers. `map_try_u8` installs and restores handlers
   on every byte (`rt_map.c:233-248`), which dominates mapped-file scan cost.

8. **Two heaps share one `str` ABI.** Runtime `pack` uses the bump heap.
   `krait_read_direct` (`rt_map.c`) and async boxes (`rt_async.c`) use `malloc`.
   Callers cannot tell which heap owns a `str`.

9. **Locks and futures are single-threaded globals.** `lock_enter` /
   `lock_leave` (`runtime.kr:342-356`) store a level with plain loads and
   stores. `lock_leave` resets the level to `0`, so nesting is not represented.
   `rt_async.c` keeps one thunk and four argument slots for the whole process.

10. **`cdylib` boundary length is hardcoded to 8.** `selfhost/cdylib.kr:152-154`
    emits `if (len != 8) return 2` for every pointer export. That matches
    `examples/dot_bf16.kr` and is wrong for any other kernel shape.

### Allocator / RSS behavior

The bump heap plus abandoned `read_file` / `Buf` blocks make peak RSS track
the sum of every historical allocation, not the live set. Static Linux
binaries stay near 825 KiB; live work of 1 MiB drove Krait `maxrss` to about
480 MiB, while the Rust/LLVM counterpart stayed near 16 MiB.

### ABI gaps

- SIMD is a C lane array (`selfhost/emit_ty.kr:148-160`), not a native ISA
  vector. Phase 2 still needs native SIMD lowering.
- No C11 atomics, no thread-local runtime page, no NUMA or affinity API.
- No C callback trampoline; `extern "C"` is call-out only.
- amd64 `krait_sys_spawn` uses raw `fork`/`wait4`; arm64 uses libc
  `fork`/`waitpid`. Both then call `execvpe`.
- Python `_load` reopens the `cdylib` on every call
  (`python/krait_runtime/__init__.py:22-24`).

## Repeatable harness

```bash
KRAIT_BIN=/path/to/krait python3 scripts/bench-runtime.py
KRAIT_BIN=/path/to/krait python3 scripts/bench-runtime.py --json
```

Each kernel reads `bench_n.bin` so `-O3` cannot fold the work away. Krait
builds with `--release --unproved` (clang `-O3`, runtime checks kept) because
the file length is not a compile-time constant. Rust/LLVM uses
`rustc -C opt-level=3`. Missing `rustc` or PyTorch is skipped with a printed
reason.

`--quick` shrinks `n` for the self-host tests.

## Measured baselines

Host: linux-amd64, 4 CPUs. Compiler: stage3 self-host from this tree. Link:
`--static`. Repeats: 5 after one warmup. Median wall time. Date: 2026-12-23.

PyTorch: skipped (`pytorch not installed (ModuleNotFoundError)`).

| runtime | kernel | n | wall_ms | maxrss_kb | binary_bytes |
|---|---|---:|---:|---:|---:|
| krait | sum_loop | 1000000 | 1490.603 | 480836 | 825648 |
| rust-llvm | sum_loop | 1000000 | 1.709 | 16220 | 3849040 |
| krait | buf_grow | 1000000 | 1522.682 | 482884 | 825600 |
| rust-llvm | buf_grow | 1000000 | 2.613 | 16220 | 3849224 |
| krait | f32_acc | 1000000 | 1290.968 | 480836 | 825592 |
| rust-llvm | f32_acc | 1000000 | 2.181 | 16220 | 3849040 |

Krait wall time is dominated by `read_file` copying through abandoned bump
blocks. Rust/LLVM binary size is larger because those binaries are dynamically
linked against libstd; Krait binaries here are static. PyTorch `binary_bytes`
records the generated `.py` kernel script size, not a compiled binary.

## Issue #187 follow-up

Same host, compiler, link, and harness after `read_file` doubling growth.
Date: 2026-12-23. Baseline `maxrss_kb` was about 480836; after the fix it is
16456, matching the Rust/LLVM peak on this host.

| runtime | kernel | n | wall_ms | maxrss_kb | binary_bytes |
|---|---|---:|---:|---:|---:|
| krait | sum_loop | 1000000 | 8.955 | 16456 | 825816 |
| krait | buf_grow | 1000000 | 17.428 | 16456 | 825704 |
| krait | f32_acc | 1000000 | 6.507 | 16456 | 825768 |

## Phase 2 slices

Land these independently, each with a failing test first:

1. **Scalable allocator.** Replace the bump heap with size-class reuse and
   `munmap` of free chunks. Fix `read_file` and `grow_buf` to reuse or free the
   previous block. This is the largest RSS and wall-time gap in the table.
2. **Mapped-file lifetime.** `munmap` the previous mapping in `map_open`, check
   `addr` in `map_try_u8`, and install fault handlers once per process.
3. **Native SIMD ISA lowering.** Lower `Simd<T, N>` to SSE/AVX or NEON instead
   of `Kv_*` lane structs.
4. **Scoped float modes.** Save and restore rounding / FTZ / DAZ around a
   lexical scope; today float ops use the process default.
5. **C11 atomics.** Replace the plain `lock_enter` word with atomic
   acquire/release, and stop resetting nested levels to zero.
6. **C callback trampolines.** Allow a Krait function pointer to be passed to C
   and called back with the SysV / AAPCS64 ABI.
7. **Shared memory, NUMA, affinity.** Add `shm_open` / `mmap(MAP_SHARED)`,
   `mbind` or `numa`, and `sched_setaffinity` as separate runtime calls.

Do not combine these into one runtime rewrite. The allocator and mapped-file
lifetime slices unblock the others by making RSS and fault cost measurable.
