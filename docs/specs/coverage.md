# Combinable code coverage (`--coverage`, `krait.coverage.v1`, merge)

**Status:** accepted for review (issue [#185](https://github.com/BillSchumacher/krait/issues/185)). Spec-only; this document lands with zero `selfhost/` edits. Implementation waits for a later `selfhost/` WIP slot.

**License:** MITNC-1.0 (`LicenseRef-MITNC-1.0`), source-available, not OSI-approved.

**Grounding commit:** `1a9d8b57` (`1a9d8b57db7f7d16ff97a77bf40c91a9a247f5e4`). Style follows [modules-and-imports.md](modules-and-imports.md) and [krait-test.md](krait-test.md). Parallel `krait test --jobs` and `--shard K/N` shipped in #184 / PR #190 (`47a70a19`).

---

## 1. Goals

- Uniform coverage on `linux-amd64`, `linux-arm64`, and `darwin-arm64` from a compiler-native counter table. Builds stay independent of `libclang_rt.profile` and `llvm-profdata`.
- Zero overhead when `--coverage` is off: no emitted counter tables, no runtime flush hooks, no coverage files.
- One instrumentation and flush contract for both the C backend and the LLVM backend.
- MVP reports **line** coverage, writes lossless `krait.coverage.v1` JSON, and exports LCOV. Branch, function, and region counters are reserved non-MVP extensions (`kind` values other than `"line"`).
- Combinable results: parallel `--jobs` workers and `--shard K/N` jobs write unique raw files that `krait coverage merge` sums deterministically.

## 2. Non-goals (MVP)

- Standalone `krait run --coverage` and `krait build --coverage` (follow-up; same raw-file contract as §6).
- Branch / function / region coverage, HTML reports, and coverage thresholds that fail the test run.
- In-process threaded coverage. `krait test` parallelism stays a child-process worker pool (`docs/specs/krait-test.md` §6).
- Routing counter dumps through `selfhost/runtime.kr` bump-heap helpers.

---

## 3. Today's baseline (must stay compatible)

Verified on `1a9d8b57`:

| Fact | Location |
|---|---|
| No coverage module, flag, or `krait.coverage` schema exists under `selfhost/`. | tree search of `selfhost/` |
| `krait` commands are `check`, `build`, `test`, `axioms`, `release`, `prove`, `mutate`, `lsp`, `pkg`. There is no `coverage` or `run` command. | `selfhost/cli.kr:48-66` |
| `krait test` parses `--json`, `--list`, `--fail-fast`, `--prove`, `--unproved`, `--jobs`, `--shard`, `--timeout-ms`, `--telemetry-out`. Unknown flags exit `2`. | `selfhost/test_run.kr:90-118`, `:132-167`, `:701-708` |
| `--jobs` / `--shard K/N` are live. `--prove` stays serial until #183. | `selfhost/test_run.kr:132-145`, `:430-433`; `selfhost/test_shard.kr:1-40` |
| Runner diagnostics `K0601`–`K0603`. | `docs/specs/krait-test.md:481-487`; `selfhost/test_disc.kr:365-368` |
| Type / proof codes include `K0201`, `K0301`–`K0304`, `K0310`, `K0320`. Build/link wrapper is `K0901`. Proposed glob skip is `K0104`. No `K07xx` code is in use. | `selfhost/diag.kr:182`, `:425-430`; `selfhost/cli.kr:242-247` |
| Unproved overflow / bounds panics call `krait_panic_overflow` / `krait_panic_bounds`, then `abort()`. | `selfhost/ovf.kr:18-19`; LLVM twins at `selfhost/ll_ops.kr:164-178` |
| Process-group helpers `test_os__krait_*` live in `selfhost/rt_map.c`. #188 plans to extract them into `selfhost/rt_proc.c`. | `selfhost/rt_map.c:528-635` |
| Timeout reaping today sends `SIGTERM` (15), waits `50` ms, then `SIGKILL` (9). `killpg` treats `ESRCH` and `EPERM` as already-gone. | `selfhost/test_os.kr:419-424`; `selfhost/rt_map.c:571-578` |
| `runtime.kr` bump heap: `alloc`, `Buf` (`buf_new`), `read_file`, `write_file`. No `unlink`, `getenv`, or `sha256` builtins. | `selfhost/runtime.kr:3-12`, `:23-42`, `:188-244`, `:290-297` |
| Linux `O_NOFOLLOW` is `0x20000`; Darwin maps that bit onto the host `O_NOFOLLOW`. | `selfhost/rt_darwin.c:59-74` |
| `diag::q` currently writes raw bytes between quotes. JSON escaping of `\`, `"`, and controls is queued in #193. `test_rep::q` already escapes via `test_os::json_escape`, which currently replaces other controls with space. | `selfhost/diag.kr:484-488`; `selfhost/test_rep.kr:14-18`; `selfhost/test_os.kr:471-496` |
| Pure-Krait SHA-256 is queued as `selfhost/hash.kr` in #195. Today's hashes shell out to `sha256sum` / `shasum`. | `selfhost/smt_cache.kr:81-92`; `selfhost/hash.kr` is absent |
| `link::link_shared` (cdylib) links the user C only (`-shared -fPIC`) and does not pass `rt_map.c`. | `selfhost/link.kr:207-224`; `selfhost/cli.kr:530-532` |
| Bootstrap pin is `v0.1.11`. | `scripts/ci-bootstrap.sh:11` |

Coverage implementation must keep `v0.1.11` bootstrap: new `selfhost/` syntax that the pin cannot parse is forbidden until a later pin bump.

---

## 4. Instrumentation and static counter table

### 4.1 Tables

When `--coverage` is on, the compiler emits two process-lifetime tables in the instrumented binary:

1. **Hit counters:** a zero-initialized `uint64_t krait_cov_hits[N]`. Slot `i` is the saturating hit count for instrumented site `i`.
2. **Metadata:** an immutable descriptor table `krait_cov_meta[N]` mapping index `i` to `(rel_path, line, kind)`. MVP `kind` is always `"line"`. `rel_path` and `line` are **Krait source** coordinates from the compiler's token/line map (`selfhost/diag.kr:42-56` already walks source bytes to a 1-based line). Generated C line numbers are never written into coverage output.

`N` is the size of the instrumented-site set for that compile unit, including sites that the run never executes. Zero-initialization is the denominator: an unexecuted line still appears with `"hits": 0`, and a file whose sites never run still appears in `files`.

A compile with `--coverage` off emits neither table, neither increment, nor any flush hook.

### 4.2 Instrumented lines (MVP)

A source line is instrumented when it contains at least one executable site:

| Instrumented | Examples |
|---|---|
| Executable statements | `let` bindings with initializers, assignments, calls used as statements |
| Branch arms | `if` / `else` bodies, `match` arms |
| Returns | `return expr`, implicit end-of-function return of a value |
| Loop bodies | `while` / `for` bodies (the body line, not the keyword-only line unless that line also holds a statement) |

Excluded: blank lines, comment-only lines, `mod` / `use` lines, and type / struct / enum / `const`-only declarations that emit no executable code.

Several executable sites on one source line share one `"kind": "line"` counter (the line is hit if any site on it runs). Line numbers are `>= 1`.

Directory modules (`docs/specs/modules-and-imports.md` §3) keep each member file's own `rel_path` (for example `math/add.kr`). Counters never collapse member files onto the module directory name.

### 4.3 Increment mode

**MVP default (normative):** non-atomic `krait_cov_hits[i] += 1` with saturation at `UINT64_MAX` (`18446744073709551615`). On saturation the slot stays at `UINT64_MAX` and the flush records `"saturated": true` for that site.

This matches today's process model: `selfhost/runtime.kr` holds non-atomic process-global state, and `krait test --jobs` runs each case in a child process (`docs/specs/krait-test.md` §6).

If a later in-process worker (threads or async tasks sharing one address space, including `selfhost/rt_async.c`) increments the same table, the implementation MUST switch that binary to atomic saturating increments. The flush format does not change. Until that mode exists, coverage binaries are specified as single-threaded with respect to the counter table.

Proved builds may elide discharged overflow / bounds checks (`selfhost/krait.kr:7-8`). Instrumentation still records the remaining executable source lines. Coverage is independent of `--prove` / `--unproved`.

---

## 5. Direct C/POSIX flush (off the `runtime.kr` bump heap)

The instrumented binary flushes counters with a small C helper compiled into that binary. The helper:

- **MUST NOT** call `runtime.kr` `alloc`, `Buf` / `buf_new`, `read_file`, or `write_file` (`selfhost/runtime.kr:23`, `:188`, `:226`, `:290`). Those helpers bump-allocate and never free (`selfhost/runtime.kr:11`).
- Uses direct C/POSIX: `open`, `write`, optional `fsync` (see below), `close`, `rename`, `unlink`.
- Formats JSON into **bounded static or stack buffers**. A payload that would exceed the bound is a flush failure (non-zero process status contribution and a stderr diagnostic), never a truncated success.
- Loops on partial `write` until every byte is out or a hard error occurs.
- Retries `EINTR` on every blocking syscall (`open`, `write`, `fsync`, `close`, `rename`, `unlink`).
- If the helper installs a signal handler without `SA_RESTART`, that handler MUST save and restore `errno`.
- Pulls `O_CREAT`, `O_EXCL`, and `O_NOFOLLOW` from the host C headers. Hard-coded Linux values such as `0x20000` (`selfhost/rt_darwin.c:59`) are forbidden in the coverage helper.

**`fsync`:** required on the normal-exit flush path before `close` + `rename`. Panic and `SIGTERM` flush paths MAY skip `fsync` (it is not on the POSIX async-signal-safe list) but MUST still complete `write`, check `close`, and `rename`.

**Fail loud:** any I/O error prints an explicit diagnostic on stderr and causes the instrumented process (or the runner that observes a missing/corrupt raw file) to treat coverage as failed. Silent success after a failed flush is forbidden.

**cdylib / `link_shared` boundary:** `krait build --crate-type cdylib` uses `link::link_shared` (`selfhost/link.kr:207-224`), which today links only the user C. Coverage flush code, process-global signal handlers, and `test_os__*` symbols MUST stay out of cdylib links. #196's runtime-object cache must keep `link_c`, `link_objs`, and `link_shared` on one shared source list so a future `rt_proc.c` (#188) cannot leak test-only symbols into shared libraries. MVP `--coverage` applies to `krait test` executables, not to cdylibs.

`v0.1.11` has no `unlink` builtin (`selfhost/runtime.kr`). Temp cleanup therefore lives in the C helper (or a tiny C unlink wrapper), not in a new Krait builtin that the pin cannot compile.

---

## 6. CLI surface

### 6.1 `krait test --coverage`

```text
krait test [path] --coverage [--coverage-dir <dir>] [existing krait test options]
```

| Flag | Rule |
|---|---|
| `--coverage` | Instrument selected `unit` / `main` / `expect-exit` binaries, flush one raw `.cov.json` per started binary invocation, write the §7.5 manifest. |
| `--coverage-dir <dir>` | Directory for raw files, temps, and the manifest. Requires `--coverage`. |
| default directory | When `--coverage` is set and `--coverage-dir` is omitted, the directory is **`./coverage`** relative to the process cwd. |

`--coverage-dir` without `--coverage` exits `2` (`K0701`).

`--coverage-dir` also exits `2` (`K0701` or `K0705`) when `<dir>` is missing after the flag, empty, contains a NUL byte, is an existing non-directory, or is a symlink / contains a symlink component that escapes the intended directory (see §7.3). The runner creates `./coverage` (or the given dir) when the path does not yet exist; creation failure is exit `1` (`K0702`).

**`--list`:** prints matching ids and exits as today (`docs/specs/krait-test.md` §4.2). With `--coverage`, `--list` still compiles nothing, runs nothing, and writes **no** raw files, temps, or manifest.

Interaction with existing flags (all of these keep their current `krait-test.md` meaning):

| Existing flag | Coverage interaction |
|---|---|
| `--jobs <N>` | Each worker writes uniquely named raw files into the same `coverage_dir`. The parent writes the manifest after workers finish. Workers never share a raw filename. |
| `--shard K/N` | This shard records only the compile units it owns. Raw names include shard identity when `--shard` is set so two shards sharing a filesystem cannot collide. Merge across shards is `krait coverage merge`. |
| `--prove` / `--unproved` | Instrumentation is independent of proof mode. `--prove` still forces `--jobs 1` until #183 (`selfhost/test_run.kr:430-433`). `--prove` with `--unproved` remains exit `2`. |
| `--timeout-ms` | §10: `SIGTERM`, `250` ms grace, then `SIGKILL`. A killed run is incomplete coverage, never a silent drop. |
| `--fail-fast` | Cases never started are omitted from the expected-run set (same as omitted from `krait.test.v1` `tests[]`). Already-started cases still flush. |
| `--json` | `krait.test.v1` stdout schema is unchanged in MVP. Coverage artifacts are files under `coverage_dir`. Human coverage diagnostics go to stderr. |
| `--telemetry-out` | Collision checks (`selfhost/telemetry.kr:45-52`; directory walk at `selfhost/test_run.kr:487-502`) MUST also reject a `--telemetry-out` path that equals `coverage_dir`, the manifest, any raw/temp coverage file, or any discovered test file. Collision exits `2`. |

Fixture modes that never run an instrumented binary (`expect-check`, `expect-error`, `expect-prove-fail`) are omitted from the expected-run set. A compile/link failure produces no raw file; the case is already `error` in `krait.test.v1`. A started binary that fails its assertion but flushes cleanly still contributes complete coverage for that invocation.

`krait test` exit codes stay as in `docs/specs/krait-test.md` §4.4, with these additions: coverage usage errors exit `2`; a coverage I/O failure after parse exits `1`; incomplete coverage from timeouts/crashes does **not** by itself change a passing test run to exit `1`, but the manifest records `complete: false` so a later merge fails closed unless `--allow-incomplete`.

### 6.2 `krait coverage merge`

```text
krait coverage merge <inputs...> -o <out> [--format json|lcov] [--allow-incomplete]
```

Today `coverage` is an unknown command (`selfhost/cli.kr:63-65`, exit `2`). Implementation adds this subcommand.

Argument rules (normative):

1. At least one `<input>` is required. Each input is a `.cov.json` file, a raw per-invocation file, or a directory. A directory contributes every `*.cov.json` file **directly** inside it (non-recursive), sorted lexicographically by basename. The manifest is not itself a merge input.
2. `-o <out>` is required. Missing `-o`, missing `<out>`, or `-o` without a value exits `2`.
3. `--format` defaults to `json`. Any other value exits `2`.
4. `--allow-incomplete` is a boolean flag. Unknown options exit `2`.
5. Option parsing accepts `-o` / `--format` / `--allow-incomplete` before or after inputs. `--` ends option parsing.
6. Duplicate inputs: after resolving each input with `realpath` (and `lstat` so a symlink is visible), two arguments that name the same inode/path are a duplicate. Duplicates exit `2` (`K0705`) so hits cannot be double-counted.
7. **Refuse in-place overwrite:** before writing, resolve `-o` and every input (realpath + symlink follow for identity). If `-o` collides with any input path, any expanded directory member, or a symlink to those paths, exit `2` (`K0705`) and write nothing.
8. `-o` whose parent directory does not exist, or whose path escapes via `..` after normalization, exits `2`.

Merge semantics: parse every input as §8, reject schema / `sha256` / duplicate-site / path problems with exit `2`, saturating-sum `hits` per `(rel_path, line, kind)`, union `incomplete_runs`, set `complete` to false if any input is incomplete or any expected run is missing, then write canonical JSON or LCOV to a sibling temp file and atomically `rename` onto `-o` (same directory / same filesystem).

| Exit | When |
|---|---|
| `0` | Merge succeeded and (`complete` is true, or `--allow-incomplete` was passed) |
| `1` | I/O or runtime error while reading/writing; **or** merged `complete` is false and `--allow-incomplete` was omitted (`K0706`) |
| `2` | Usage error; malformed JSON; schema mismatch; `sha256` mismatch; duplicate input; colliding `-o`; path escape; unsafe symlink (`K0701` / `K0703` / `K0704` / `K0705`) |

When exit is `1` because coverage is incomplete, merge still writes the canonical output (with `"complete": false`) so CI can inspect `incomplete_runs`, then exits `1`. `--allow-incomplete` writes the same document and exits `0`.

### 6.3 Follow-up: `krait run --coverage` / `krait build --coverage`

Non-MVP. A later ticket may add these commands. They MUST reuse §4 tables, §5 flush, §7 raw-file naming/atomicity, and §8 schema so `krait coverage merge` stays the single combiner. Until that ticket, passing `--coverage` to `krait build` remains an unknown-option exit `2`.

---

## 7. Raw per-invocation files, security, and atomicity

### 7.1 Unique names

Each started instrumented process writes one final file inside `coverage_dir`:

```text
<coverage_dir>/krait-cov-<pid>-<mono_ns>-<seq>[-s<K>of<N>]-<nonce>.cov.json
```

- `<pid>`: process id of the instrumented child.
- `<mono_ns>`: monotonic timestamp (`CLOCK_MONOTONIC` nanoseconds).
- `<seq>`: per-process sequence counter, starting at `0`.
- `-s<K>of<N>`: present only when `krait test --shard K/N` is set.
- `<nonce>`: 16 bytes of OS CSPRNG hex when available; otherwise the implementation MUST still uniquify with pid + monotonic timestamp + sequence and retry on `EEXIST`.

Predictable names in `/tmp` (or any directory outside `coverage_dir`) are forbidden. Two workers never share a final name.

### 7.2 Create, write, rename

1. Create a sibling temp file in **`coverage_dir`** (same filesystem as the final name) with `O_CREAT | O_EXCL | O_NOFOLLOW` and mode `0600`.
2. Write the complete `krait.coverage.v1` payload (§8), looping on partial writes, retrying `EINTR`.
3. `close` and check the return code. A failed `close` is a flush failure.
4. Atomically `rename` the temp onto the final `.cov.json` name. Cross-mount `rename` is forbidden; temp and final always share `coverage_dir`.
5. On any failure, `unlink` the temp (best-effort, still checking errors for the diagnostic) and fail loud. Stale temps from a previous crash MUST be ignored by merge (merge reads `*.cov.json` only) and SHOULD be removed at the start of a new `--coverage` run in that directory.

`O_NOFOLLOW` makes a symlink at the temp path fail the open (`ELOOP` / `EEXIST`), which is a flush failure.

### 7.3 `rel_path` normalization

Every `rel_path` in raw files, merged JSON, and LCOV `SF:` records is a project-root-relative path with these rules, applied **before** the path is stored:

1. Separators are `/`.
2. Collapse `.` segments and repeated `/`.
3. Reject empty paths, absolute paths, `..` segments, and NUL bytes (exit `2` / `K0705` at merge; flush failure in the instrumented binary).
4. Reject a path that, after joining to the project root, resolves through a symlink to a location outside that root.
5. Do not strip segments that would hide a rejection (validate the raw path first, then normalize). Empty or `.` -only results after normalization are rejected.

`rel_path` never includes the coverage directory or an absolute checkout prefix.

### 7.4 Raw file contents

Each successful flush writes a complete `krait.coverage.v1` document (§8) for that invocation: `complete: true`, `incomplete_runs: []`, and every instrumented file/line for the compile unit (0-hit lines included). `tool_version` is the running compiler's version string (bootstrap pin today: `v0.1.11`).

### 7.5 Expected-vs-received manifest

After a `--coverage` run, `krait test` writes:

```text
<coverage_dir>/krait.coverage.manifest.v1.json
```

using the same temp + `O_EXCL` + `rename` rules. The manifest lists every **expected** invocation (started `unit` / `main` / `expect-exit` cases) and the raw file **received** for it:

```json
{
  "schema": "krait.coverage.manifest.v1",
  "coverage_dir": "coverage",
  "complete": true,
  "expected": [
    {
      "id": "cov/add.kr",
      "raw": "krait-cov-412-123456789-0-aabbccddeeff0011.cov.json",
      "status": "received"
    }
  ]
}
```

`status` is `"received"` or `"missing"`. A killed, crashed, or flush-failed invocation is `"missing"` (or received-but-truncated, treated as incomplete). Parallel workers write raw files only; the parent writes the manifest once. `--shard` manifests list only that shard's expected ids. Merge of several shard directories uses the raw `.cov.json` files; missing expected ids from any shard manifest MUST surface as `incomplete_runs` with reason `"missing_file"` when those manifests are supplied as extra completeness evidence. MVP merge of raw files alone still fails closed when any raw document has `"complete": false`.

---

## 8. Canonical lossless JSON (`krait.coverage.v1`)

### 8.1 Top-level fields (fixed key order)

| Key | Type | Rule |
|---|---|---|
| `schema` | string | Exactly `"krait.coverage.v1"`. Any other value exits `2` (`K0703`). |
| `tool_version` | string | Compiler version that produced the document. |
| `complete` | boolean | `true` only when every expected invocation flushed a well-formed raw file. |
| `incomplete_runs` | array | Empty when `complete` is true. Otherwise objects `{ "id", "reason", "exit_code" }`. |
| `files` | array | Sorted lexicographically by `rel_path` (byte-wise, `/` separators). |

`incomplete_runs[].reason` is one of: `"timeout_sigkill"`, `"signal"`, `"missing_file"`, `"truncated"`, `"io_error"`. `exit_code` is the process exit status, or `128+signal` for signal death (`selfhost/rt_map.c:551-553`), or `-1` when no status was observed. `incomplete_runs` is sorted by `(id, reason, exit_code)`.

Required keys MUST be present. Unknown top-level keys are rejected (exit `2`) so the schema stays closed for v1.

### 8.2 Per-file fields (fixed key order)

| Key | Type | Rule |
|---|---|---|
| `rel_path` | string | §7.3 normalized path. |
| `sha256` | string | Lowercase 64-char hex SHA-256 of the **raw source bytes**. Weak / non-crypto hashes are rejected (`K0704`). Aligns with #195 (`selfhost/hash.kr` must be SHA-256) and #183 (cache identity). |
| `lines` | array | Sorted by `(line, kind)`. |

Each `lines[]` element has fixed key order:

```text
{ "line": <int >= 1>, "kind": "line", "hits": <uint64>, "saturated"?: true }
```

`"saturated": true` is present only when that site (or a merge sum) clamped at `UINT64_MAX`. Omit the key when the value is unsaturated. MVP rejects any `kind` other than `"line"`.

Duplicate `(rel_path, line, kind)` inside one file exits `2` (`K0703`). Two files with the same `rel_path` and different `sha256` exit `2` (`K0704`). Two files with the same `rel_path` and the same `sha256` merge by saturating sum.

### 8.3 Integer parsing

`hits` and `line` are JSON numbers in unsigned decimal integer form. The parser MUST reject booleans, strings, floats, exponents, negatives, leading `+`, and values `> 18446744073709551615`. `line` MUST be `>= 1`.

### 8.4 Saturating sums

Merge computes `hits` as a `uint64` sum. If the mathematical sum exceeds `UINT64_MAX`, the stored value is `18446744073709551615` and `"saturated": true`. Silent wrap is forbidden. Saturation of any site does not by itself set `complete: false`.

### 8.5 Canonical deterministic output

Writers emit:

- UTF-8, LF newlines, two-space indent, no trailing spaces.
- Fixed key order as in §8.1–§8.2.
- `files` sorted by `rel_path`; `lines` sorted by `(line, kind)`; `incomplete_runs` sorted as in §8.1.
- A trailing newline at end of file.

Merging the same inputs in any order MUST produce byte-identical `-o` output.

### 8.6 JSON string escaping

Every JSON string (including `rel_path`, `schema`, `tool_version`, `id`, `reason`) escapes `\`, `"`, and every control character `U+0000`–`U+001F`. Preferred escapes: `\\`, `\"`, `\b`, `\f`, `\n`, `\r`, `\t`; other controls as `\u00xx` with lowercase hex. This is the #193 contract for `diag::q` (`selfhost/diag.kr:484-488`). Coverage emitters MUST NOT copy today's `test_os::json_escape` behavior of replacing controls with space (`selfhost/test_os.kr:488-490`).

### 8.7 Complete example

Source bytes for `cov/add.kr` (SHA-256 `7a9d84a2a3bc54cd706030efd1b03ef2fd8d5fe41713b7cb20b50d3f790f5e82`):

```kr
fn add(a: i32, b: i32) -> i32 {
    a + b
}

fn main() -> i32 {
    if add(2, 3) == 5 { 0 } else { 1 }
}
```

```json
{
  "schema": "krait.coverage.v1",
  "tool_version": "0.1.11",
  "complete": true,
  "incomplete_runs": [],
  "files": [
    {
      "rel_path": "cov/add.kr",
      "sha256": "7a9d84a2a3bc54cd706030efd1b03ef2fd8d5fe41713b7cb20b50d3f790f5e82",
      "lines": [
        { "line": 2, "kind": "line", "hits": 1 },
        { "line": 6, "kind": "line", "hits": 1 }
      ]
    }
  ]
}
```

Line 1 (`fn add`) and line 5 (`fn main`) are signatures; line 3 is blank. Instrumented sites are the body lines.

### 8.8 Incomplete example

Source bytes for `tests/kr/slow/hangs.kr` (SHA-256 `e5003647e32911eab7d0a4684b1c60467fed06089d15aa4f27ac9c31bab95067`):

```kr
fn never() -> i32 {
    1
}
```

```json
{
  "schema": "krait.coverage.v1",
  "tool_version": "0.1.11",
  "complete": false,
  "incomplete_runs": [
    {
      "id": "tests/kr/slow/hangs.kr::never_returns",
      "reason": "timeout_sigkill",
      "exit_code": -1
    }
  ],
  "files": [
    {
      "rel_path": "tests/kr/slow/hangs.kr",
      "sha256": "e5003647e32911eab7d0a4684b1c60467fed06089d15aa4f27ac9c31bab95067",
      "lines": [
        { "line": 2, "kind": "line", "hits": 0 }
      ]
    }
  ]
}
```

The never-executed body line stays in the denominator with `"hits": 0`. `krait coverage merge` of this document exits `1` unless `--allow-incomplete` is set.

---

## 9. LCOV export (`--format lcov`)

`--format lcov` writes one record per `files[]` entry, in the same `rel_path` order as canonical JSON:

```text
TN:
SF:<rel_path>
DA:<line>,<hits>
LF:<instrumented>
LH:<hit>
end_of_record
```

Rules:

- `TN:` is empty (no test name) in MVP.
- `SF:` uses the §7.3 `rel_path`.
- One `DA:` line per instrumented site, sorted by `line`. **0-hit lines are included** (`DA:<line>,0`).
- `LF:` is the count of instrumented lines in that file. `LH:` is the count of those lines whose (possibly saturated) `hits` is `> 0`.
- `end_of_record` terminates each file.
- Records are separated by a single LF. The file ends with a trailing LF after the last `end_of_record`.
- `rel_path` bytes that are not LCOV-safe (control characters) are rejected at export with exit `2`; JSON remains the lossless form.

**32-bit consumers:** some LCOV tools parse `<hits>` as a signed 32-bit integer. When `hits > 2147483647`, the exporter still writes the decimal `uint64` value and prints a stderr note that downstream LCOV consumers may clamp. JSON keeps the full `uint64`.

**Lossiness (normative):** LCOV does not preserve `sha256`, `complete`, `incomplete_runs`, or `saturated`. `krait.coverage.v1` JSON is the canonical merge format. `krait coverage merge --format lcov` still **reads** JSON inputs and still fail-closes on incomplete coverage unless `--allow-incomplete`.

---

## 10. Non-normal exits and timeouts

### 10.1 Panic flush

Before `abort()` in `krait_panic_overflow` and `krait_panic_bounds` (`selfhost/ovf.kr:18-19`; LLVM `selfhost/ll_ops.kr:164-178`) and at every other runtime panic site that terminates the process, an instrumented `--coverage` binary MUST attempt a counter flush.

Panic flush uses async-signal-safe operations only: static buffers, `open` / `write` / `close` / `rename`, no `malloc`, no `runtime.kr` bump heap, no `fsync` requirement. If panic flush fails, the process still panics; the runner then records the invocation as incomplete (`"io_error"` or `"missing_file"`).

When `--coverage` is off, panic helpers stay exactly as today (write the panic message, `abort()`), with zero coverage symbols.

### 10.2 `--timeout-ms`: `SIGTERM`, grace, then `SIGKILL`

Today `reap_group` sends signal 15, sleeps `50` ms, then signal 9 (`selfhost/test_os.kr:419-424`). Coverage needs a longer, explicit grace window so the child can flush.

When `--coverage` is on and a case exceeds `--timeout-ms` (`0` still means no timeout):

1. Send `SIGTERM` to the child **process group** (`test_os__krait_killpg`, `selfhost/rt_map.c:571-578`).
2. Wait a bounded grace window of **`250` ms** (monotonic clock).
3. During that window the child sets an async-signal-safe flag and runs the §10.1 minimal flush.
4. If the child has not exited, send `SIGKILL` to the same process group.
5. `killpg` / wait handling MUST treat `ESRCH` as already-gone. On Darwin, `EPERM` from `killpg` on a zombie-only process group is also already-gone (`selfhost/rt_map.c:528-530`, `:575-577`; #190). Linux MUST NOT mask a real `EPERM` once #188 scopes that tolerance to Darwin.

`--timeout-ms` without `--coverage` may keep the current `50` ms reap until a dedicated runner change unifies the grace window. Coverage implementation MUST use `250` ms.

### 10.3 Never drop a killed or corrupt run

If `SIGKILL` fires, the child dies from `SIGSEGV` / `SIGABRT` / another signal, the raw file is missing, or the raw file is truncated / corrupt:

- Record the invocation in `incomplete_runs` with the matching reason (`timeout_sigkill`, `signal`, `missing_file`, `truncated`, `io_error`).
- Set `"complete": false` on the merged (or runner-produced) document.
- `krait coverage merge` exits `1` (`K0706`) unless `--allow-incomplete` is passed.

A timeout that successfully flushed during the `SIGTERM` grace window MAY still mark the **test** as `status: "timeout"` while coverage for that invocation remains complete, provided the raw file is well-formed. If the grace flush did not produce a well-formed file, coverage is incomplete even when a partial temp exists.

---

## 11. Proposed diagnostic codes

No `K07xx` code exists on `1a9d8b57`. `K0601`–`K0603` belong to the test runner; `K0901` is build/link; `K0104` is proposed for glob reserved names. Coverage takes the dedicated block **`K0701`–`K0706`**, marked *proposed* until implementation lands.

| Code | Status | Meaning | Typical exit |
|---|---|---|---|
| `K0701` | *proposed* | CLI / flag conflict: `--coverage-dir` without `--coverage`; unknown `krait coverage` option; `--format` other than `json`/`lcov`; missing `-o` | `2` |
| `K0702` | *proposed* | Missing or unreadable coverage input, or `coverage_dir` could not be created / read | `1` (I/O) or `2` (bad path at parse) |
| `K0703` | *proposed* | Malformed JSON, unknown `schema`, missing required field, duplicate `(rel_path, line, kind)`, illegal `hits`/`line` type or range | `2` |
| `K0704` | *proposed* | `sha256` mismatch for the same `rel_path`, or `sha256` not 64 lowercase hex chars | `2` |
| `K0705` | *proposed* | Path escape, unsafe symlink, duplicate merge input, or `-o` colliding with an input | `2` |
| `K0706` | *proposed* | Incomplete coverage rejected because `--allow-incomplete` was omitted | `1` |

Human stderr lines use `K070x: <message>`. When `--json` is added to merge in a later revision, diagnostics reuse the existing JSON diagnostic shape (`code`, `kind`, `message`).

---

## 12. Strict TDD test matrix

Each row is a failing test before production code. Prefer `tests/selfhost/` driver style (temp dirs, explicit timeouts, quoted paths). Confirm each new regression fails on `main` before the fix.

| Id | Setup | Expect |
|---|---|---|
| `cov_hit_and_zero` | `--coverage` on a file with one executed line and one unexecuted instrumented line | raw JSON lists both lines; unexecuted `"hits": 0`; denominator includes the 0-hit line |
| `cov_zero_hit_file` | compile unit with instrumented lines, invocation that returns before those lines | file present; all sites `"hits": 0` |
| `cov_rel_path_multifile` | directory module `math/add.kr` + `math/mul.kr` | `rel_path` values `math/add.kr` and `math/mul.kr`; `/` separators |
| `cov_excl_nofollow_rename` | flush path | temp created with `O_CREAT\|O_EXCL\|O_NOFOLLOW` mode `0600`; final appears only after rename; leftover temp cleaned on injected write failure |
| `cov_symlink_reject` | pre-place a symlink at the temp or `--coverage-dir` path pointing outside the tree | flush or CLI fails; no write through the symlink (`K0705`) |
| `cov_jobs_merge_commute` | `--jobs 4` on ≥4 files, merge raw files in two different orders | byte-identical `krait.coverage.v1` output |
| `cov_shard_merge` | `--shard 1/2` and `--shard 2/2`, then merge | union equals a serial `--coverage` run; no clobbered filenames |
| `cov_sha256_mismatch` | two inputs, same `rel_path`, different `sha256` | merge exit `2`, `K0704` |
| `cov_schema_mismatch` | `"schema": "krait.coverage.v0"` | exit `2`, `K0703` |
| `cov_corrupt_json` | truncated / trailing-comma input | exit `2`, `K0703` |
| `cov_missing_file` | merge input path does not exist | exit `2` or `1` per §6.2 (`K0702`) |
| `cov_hits_bool` | `"hits": true` | exit `2`, `K0703` |
| `cov_hits_negative` | `"hits": -1` | exit `2`, `K0703` |
| `cov_hits_overflow` | `"hits": 18446744073709551616` | exit `2`, `K0703` |
| `cov_hits_float` | `"hits": 1.5` | exit `2`, `K0703` |
| `cov_o_collides_input` | `-o` equals an input path, including via symlink | exit `2`, `K0705`; input bytes unchanged |
| `cov_dup_input` | same raw file listed twice | exit `2`, `K0705` |
| `cov_u64_saturate` | merge two inputs whose hits sum past `UINT64_MAX` | stored hits `18446744073709551615`, `"saturated": true` |
| `cov_panic_overflow` | `--unproved` program that calls `krait_panic_overflow` | raw file present with hits up to the panic site |
| `cov_panic_bounds` | `--unproved` out-of-range index (`krait_panic_bounds`) | same flush requirement |
| `cov_sigterm_grace` | `--timeout-ms` with a child that handles `SIGTERM` and flushes | raw file well-formed; coverage complete for that invocation |
| `cov_sigkill_incomplete` | child ignores `SIGTERM` until `SIGKILL` | `incomplete_runs` contains `"timeout_sigkill"`; `complete: false`; run never silently dropped |
| `cov_allow_incomplete` | merge the `cov_sigkill_incomplete` output with `--allow-incomplete` | exit `0`; without the flag, exit `1`, `K0706` |
| `cov_lcov_records` | `--format lcov` | `SF:`, `DA:`, `LF:`, `LH:`, `end_of_record`; 0-hit `DA:<line>,0` |
| `cov_lcov_newline` | `rel_path` / payload edge with escaped JSON strings | LCOV lines stay one record field per line; JSON round-trip preserves the path |
| `cov_list_noop` | `--list --coverage` | ids printed; `coverage_dir` gains no raw files or manifest |
| `cov_dir_without_flag` | `--coverage-dir ./coverage` without `--coverage` | exit `2`, `K0701` |
| `cov_off_zero_overhead` | `krait test` without `--coverage` | emitted C/LLVM has no `krait_cov_hits`; no `coverage/` writes |
| `cov_json_escape` | source path containing `\`, `"`, and a `U+0001` byte | raw JSON parses; escapes match §8.6 |
| `cov_telemetry_clash` | `--coverage --telemetry-out` pointing at `coverage_dir` or a raw file | exit `2` |
| `cov_empty_dir_flag` | `--coverage --coverage-dir ""` | exit `2` |
| `cov_default_dir` | `--coverage` with no `--coverage-dir` | artifacts appear under `./coverage` |

Adversarial parser cases (empty input, leading/trailing junk, duplicate keys) belong in the same red-first suite.

---

## 13. Phased implementation plan and dependencies

Land this spec first. After it is approved and a `selfhost/` WIP slot opens, implement in small independent PRs. Every PR stays compatible with pinned `v0.1.11` (`scripts/ci-bootstrap.sh:11`): no new syntax in `selfhost/` that the pin cannot parse; C helpers are allowed.

| Phase | PR concern | Depends on |
|---|---|---|
| 1 | Reuse pure-Krait SHA-256 (`selfhost/hash.kr`, #195) and `diag::q` JSON escaping (#193). Coverage hashing MUST be SHA-256 of raw source bytes. | #195, #193 |
| 2 | C/POSIX raw writer helper: `open`/`write`/`close`/`rename`, `EINTR` loops, `O_NOFOLLOW` from headers, no bump heap. Keep `test_os__*` / future `rt_proc.c` (#188) and coverage flush out of `link::link_shared` (#196). | #188, #196 coordination |
| 3 | Compiler static counter table and emission (C backend first, LLVM parity next) plus panic flush hooks in `krait_panic_overflow` / `krait_panic_bounds`. `--coverage` off emits nothing. | Phase 2 |
| 4 | `krait test --coverage` / `--coverage-dir`, unique raw files, expected-vs-received manifest, `SIGTERM` + `250` ms + `SIGKILL`, Darwin `EPERM` / `ESRCH` handling. | Phase 3; #190 process-group helpers |
| 5 | `krait coverage merge` + `--format lcov` + saturating sums + fail-closed incomplete runs. | Phases 1 and 4 |

Do not combine these phases into one `selfhost/` PR. Do not edit `docs/REMAINING.md` in the spec PR.

---

## 14. Implementation touchpoints (not this PR)

| Area | Files (indicative) |
|---|---|
| CLI parse | `selfhost/cli.kr`, `selfhost/test_run.kr` |
| Instrumentation | `selfhost/emit.kr`, `selfhost/codegen.kr`, LLVM `selfhost/ll_*.kr` |
| Panic hooks | `selfhost/ovf.kr`, `selfhost/ll_ops.kr`, `selfhost/arr.kr` |
| Flush helper | new C file linked like `selfhost/rt_map.c`, kept off `link_shared` |
| Timeouts | `selfhost/test_os.kr` `reap_group`, `selfhost/rt_map.c` `test_os__krait_killpg` |
| Hash / JSON | `selfhost/hash.kr` (#195), `selfhost/diag.kr` `q` (#193) |
| Tests | new `tests/selfhost/cases_coverage.py` plus `.kr` fixtures |

This spec PR adds only `docs/specs/coverage.md`.

---

## 15. Acceptance checklist (#185)

- [x] Header, license, grounding commit `1a9d8b57`, spec-only scope
- [x] Goals: cross-platform native tables, zero overhead when off, C and LLVM, MVP line + JSON + LCOV
- [x] Static `uint64` counter table, metadata, instrumented-line rules, increment mode
- [x] C/POSIX flush off the bump heap; cdylib / `link_shared` boundary
- [x] `krait test --coverage` / `--coverage-dir` default `./coverage`; merge CLI, exit codes, in-place refusal
- [x] Unique raw files, `O_EXCL|O_NOFOLLOW`, atomic rename, `rel_path` rules, manifest
- [x] `krait.coverage.v1` schema, saturating `uint64`, canonical order, escaping, JSON examples
- [x] LCOV mapping and lossiness
- [x] Panic flush, `SIGTERM` `250` ms grace, `SIGKILL` incomplete records
- [x] Proposed `K0701`–`K0706` with no collision against live `K0xxx` codes
- [x] Strict TDD matrix and phased plan with `v0.1.11` compatibility

This file is the source of truth for combinable coverage until its normative paragraphs are folded into `docs/SPEC.md` by a dedicated docs PR.
