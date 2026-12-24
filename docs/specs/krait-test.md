# Native `krait test` runner

License: MITNC-1.0 (`LicenseRef-MITNC-1.0`), source-available.

Status: specification for issues [#162](https://github.com/BillSchumacher/krait/issues/162) (this doc) and [#163](https://github.com/BillSchumacher/krait/issues/163) (implementation). Implementation lands in `selfhost/` under a later PR; this file is the contract.

## 1. Goals

Today `krait test <file.kr>` is a single-file stub: compile, link (default `a.out`), run `main`, succeed on exit `0`. Nearly 200 compiler tests live as Python string literals in `tests/selfhost/cases_*.py`. That blocks LSP on fixtures, skips dogfooding `krait test`, and wastes clean `.kr` training data.

This spec upgrades `krait test` so that:

1. `#[test]` marks unit tests inside `.kr` files.
2. `krait test [path]` walks directories and `krait.toml` packages.
3. `--filter`, isolated temp build dirs, parallel runs, and `--fail-fast` are first-class.
4. Each case gets individual pass/fail plus monotonic wall-clock timing; human summaries and `--json` serve coding agents and CI.
5. Comment directives declare compile-fail and proof-fail fixtures as real `.kr` files.
6. Python cases migrate incrementally; a thin outer harness keeps bootstrap parity and cross-target CLI checks.

Non-goals for v1: property-based fuzzing, snapshot golden files beyond diagnostic codes, and rewriting `krait mutate` (it stays a separate contract-strength check).

## 2. Baseline (must stay compatible)

Current `selfhost/cli.kr` `cmd_test()` behavior that v1 preserves when the path is a single `.kr` file with no `#[test]` and no fixture directives:

| Input | Behavior |
|---|---|
| `krait test examples/add.kr` | Compile, link, run `main`, print `test ok: examples/add.kr` on exit `0` |
| Binary exit ≠ 0 | Print `test failed: exit status: N` on stderr, process exit `1` |
| Compile/link failure | Print `test build failed`, process exit `1` |
| Missing path / bad option | Exit `2` (same as other commands) |
| Shared flags | `--static` / `--dynamic`, `--target`, `--unproved`, `--prove`, `--debug`, `--release`, `--runtime`, `-o`, `--cache-dir`, `--solver`, `--timeout-ms` |

v1 change for single-file legacy mode: when `-o` is omitted, artifacts go under a temp build dir (see §6), not `./a.out` / `./a.out.c`. Passing `-o` still honors the user path. The success line stays `test ok: <path>`.

**Proof mode for `krait test` (normative):** `unit` and `main` modes compile and run with `--unproved` by default (fast compile + run; runtime checks stay). Pass `--prove` to discharge proofs for those modes. `// expect-prove-fail` fixtures always invoke `krait prove` (see §7.2), independent of `--prove` / `--unproved`. Passing both `--prove` and `--unproved` is a usage error (exit `2`).

## 3. Language surface: `#[test]`

### 3.1 Attribute

```kr
#[test]
fn adds_two() -> i32 {
    let s: i32 = add(2, 3);
    if s == 5 { 0 } else { 1 }
}
```

Rules:

- `#[test]` is a function attribute, discovered the same way as `#[total]`, `#[forbid_nan]`, and friends (`scan_attr` in `selfhost/cc.kr`).
- A test function takes **zero parameters** and returns **`i32`**. Exit `0` means pass; any other exit means fail.
- `#[test]` may stack with other attrs that are legal on ordinary functions (`#[forbid_nan]`, `#[total]`, …). It must not combine with `#[gpu_kernel]`, `#[grad]`, or `#[export(...)]`.
- A file may contain zero or more `#[test]` functions and may also define helpers and `main`.
- Test ids are `<rel-path>::<fn-name>` using `/` separators from the invocation root (example: `tests/kr/core/add.kr::adds_two`).

### 3.2 Per-file run modes

For each `.kr` file under consideration, choose exactly one mode:

| Priority | Condition | Mode | Action |
|---|---|---|---|
| 1 | Any `// expect-*` directive (§7); `// unproved` alone does not count | `fixture` | Apply §7.2. Never run `#[test]`. `expect-exit` runs `main`; other expects only check/prove (they do not run `main`) |
| 2 | One or more `#[test]` functions | `unit` | Compile once; run each selected `#[test]` as its own timed case (§3.3); do not call `main` |
| 3 | Else, and `main` exists | `main` | Legacy: compile and run `main` (back-compat), one timed case for the file |
| 4 | Else | skip | Not a test file (library/`mod` source). Silent skip unless `--json` lists it under `skipped` when `--list` is set |

A file that mixes any `// expect-*` with `#[test]` is an error: diagnostic `K0601` (`kind: "test"`, message names the conflict). That ban is absolute—there is no `#[test]` fallback for fixtures.

### 3.3 Generated unit harness (per-test execution and timing)

**Requirement:** per-test pass/fail **and** per-test timing are mandatory. §3.3 and §8.2 must agree: every selected `#[test]` produces exactly one `tests[]` row with its own `id`, `status`, `exit_code`, `duration_ms`, and `duration_us`.

**v1 contract:** compile the file **once** into one binary whose private entry dispatches on `argv`:

```kr
fn __krait_test_main() -> i32 {
    // argv[1] is the selected #[test] function name (exact match).
    // Call only that function; return its i32 status.
    // If argv[1] is missing or names no #[test] in this file, return 2.
}
```

For each selected test id `<path>::<fn>` (discovery order = source order; filter §5 may drop some):

1. Start a **monotonic** wall-clock timer (host `clock_gettime(CLOCK_MONOTONIC)` or equivalent; not subject to NTP steps).
2. Invoke the binary once with `argv = [bin, "<fn>"]`, under the per-case wall-clock budget from `--timeout-ms` (§4.2). Default budget is `30000` ms when the flag is omitted.
3. Stop the timer. Set `duration_us` to the elapsed microseconds (integer, rounded up from the native resolution). Set `duration_ms = duration_us / 1000` (integer division).
4. Record one `tests[]` row: `kind: "unit"`, `exit_code` from the process (or `-1` when killed for timeout), and `status`:
   - `"passed"` iff the process exited with `exit_code == 0` within the budget
   - `"timeout"` if the budget elapsed before the process exited (runner MUST kill the child best-effort)
   - `"failed"` for any other non-zero exit
   - `"error"` on runner/IO failure
   Include `duration_us` and `duration_ms`.
5. **Continue** to the next selected `#[test]` even when the previous case was non-`passed`, **unless** `--fail-fast` is set (§4.2). With `--fail-fast`, do not start further cases after the first non-`passed` result (already-running parallel cases may still finish). `timeout` counts as non-`passed`.

If the filtered subset is empty, the file contributes no cases. Shared helpers link into the same binary; only the dispatched `#[test]` runs per invocation. The compile/link for a file shares one build dir (§6); timing covers the **run** of that case, not the shared compile (compile failures are a separate `status: "error"` row for the file before any unit cases run). Compile for `unit` / `main` uses `--unproved` unless `--prove` was passed (§2).

## 4. CLI

```text
krait test [path] [options]
```

### 4.1 Path resolution

| `path` | Meaning |
|---|---|
| omitted | If `./krait.toml` exists, use the package root (`.`); else use `./tests` when that directory exists; else exit `2` with `missing test path` |
| `file.kr` | Single-file modes in §3.2 |
| directory | Recursively collect `*.kr` files; apply §3.2 per file |
| package root (`krait.toml` present) | Walk the package directory tree; skip dependency checkouts under the pkg cache; honor optional `[test]` table (§4.3) |

Hidden directories (name starts with `.`), `target/`, `dist/`, `.krait-cache/`, and `node_modules/` are never walked.

### 4.2 Flags

| Flag | Effect |
|---|---|
| `--filter <substr>` | Keep a case when `<substr>` appears in its test id. Repeatable: keep if **any** substr matches (same as `tests/selfhost/run.py`) |
| `--list` | Print matching test ids (one per line) and exit `0` without running |
| `--jobs <N>` | Max concurrent compile-unit workers. Default: `KRAIT_JOBS` if set, else `min(nproc, 4)` until the #174 allocator fix lands (spec target remains `8`). `1` means serial. Invalid, `0`, negative, overflow, trailing junk, or `N > 256` exits `2`. `--prove` forces serial execution (`jobs = 1`) until #183 lands |
| `--shard <K/N>` | Keep compile units whose post-filter index satisfies `idx % N == K - 1` (`1 <= K <= N`, `N >= 1`). Malformed syntax, missing `/`, extra `/`, whitespace, signs, trailing junk, `0`, `K > N`, or overflow exits `2`. Empty shards exit `0` with 0 tests run |
| `--fail-fast` | After the first non-`passed` case, do not start further cases. Default is to run every selected case and report all failures (§3.3) |
| `--timeout-ms <N>` | Per-case wall-clock budget in milliseconds (monotonic clock). Default: `30000`. `0` means no timeout. `N` must be an integer in `0 ..= 9223372036854775807` (`2^63-1`); larger values, negatives, and non-digits exit `2`. Applies to each `#[test]` invocation, each `main` / `expect-exit` run, and each fixture check/prove invocation. Exceeding the budget yields `status: "timeout"` (§3.3 / §8) |
| `--prove` | Opt `unit` / `main` compiles into proved mode (discharge proofs). Default without this flag is `--unproved` for those modes (§2). Does not change `// expect-prove-fail` (always `krait prove`) |
| `--json` | Write the §8 report to stdout; human lines go to stderr (or are omitted when stdout is not a TTY—implementations may always split this way) |
| `--keep-artifacts` | Retain temp build dirs (default: delete always) |
| existing build flags | Passed through to compile/link of each case: `--static`, `--dynamic`, `--target`, `--unproved`, `--debug`, `--release`, `--runtime`, `--cache-dir`, `--solver` |

`-o` is accepted only for single-file mode (legacy). Directory/package runs reject `-o` with exit `2`. `--prove` together with `--unproved` is exit `2`. `--debug` sets the unproved path, so `--prove --debug` is also exit `2`.

### 4.3 Optional `krait.toml` `[test]` table

```toml
name = "my_pkg"

[test]
# Relative dirs to walk (default: ["tests", "."] but "." only picks #[test]/fixture files)
paths = ["tests"]
# Extra default filter substrings (AND with CLI --filter when both set: must match a CLI filter if any CLI filters exist)
filter = []
```

v1 may ignore unknown `[test]` keys. Missing `[test]` means walk the package root with the skip rules above.

### 4.4 Exit codes

| Code | When |
|---|---|
| `0` | All selected cases passed (or `--list` succeeded) |
| `1` | At least one case `failed`, `timeout`, or `error`, or a runner IO error occurred after parsing |
| `2` | Usage / unknown option / missing path / `--prove` with `--unproved` |

## 5. Filtering and naming

- Test id format: `rel/path.kr` for `main` and fixture modes; `rel/path.kr::fn_name` for unit tests.
- `--filter` is a raw substring, not a regex.
- When filters match nothing, print `no tests matched filters: ...` on stderr and exit `1` (matches `tests/selfhost/run.py`).

## 6. Build-dir isolation and cleanup

Each **compile unit** (one `.kr` file in `unit`/`main`/`expect-exit` modes, or one check invocation for other fixtures) gets a private directory:

```text
$TMPDIR/krait-test-<sanitized-id>-<pid>-<seq>/
```

Inside it: emitted `.c`, `.rt.c`, object cache scratch, and the linked binary. The runner never writes `a.out` into the process cwd. Multiple `#[test]` cases from the same file **reuse** that directory and binary (§3.3); they do not each recompile into a separate tree.

On compile-unit completion (after its last case, pass or fail), delete the directory unless `--keep-artifacts`. Crash-safe best effort: remove on process exit via atexit/signal where the host allows it.

Parallel compile units must not share a build dir. Object cache under `.krait-cache/obj` (or `--cache-dir`) may be shared; that cache is not a temp artifact.

When `--jobs > 1`, set each child compile's inner `KRAIT_JOBS=1` (same rationale as `tests/selfhost/run.py`) so outer parallelism does not multiply into a clang stampede. Parallelism is a child-process worker pool, never in-process threads: `selfhost/runtime.kr` holds non-atomic process-global state. `--prove` and `// expect-prove-fail` fixtures stay serial until #183.

`--shard K/N` filters compile units after `--filter`, keeps them in canonical `LC_ALL=C` sort order (`/`-normalized `rel/path.kr`), then assigns `idx % N == K - 1`. A multi-test file compiles once on one shard. Shards `1..N` are a disjoint complete partition. If `--filter` matches units but none fall on this shard, exit `0`. If `--filter` matches nothing across all shards, exit `1`. `--list` honors `--shard`.

## 7. Declarative negative / diagnostic fixtures

Small `.kr` files carry expectations in `//` line comments. Directives are case-sensitive, one per line, and may appear anywhere in the file; convention is a header block.

### 7.1 Grammar

```text
directive     := '//' ws* directive-token rest? ws*
directive-token := 'expect-error' | 'expect-prove-fail' | 'expect-exit'
              | 'expect-check' | 'unproved'
rest          := ws+ payload
payload       := code (ws* ':' ws* needle)?     ; for expect-error / expect-prove-fail
              | integer                         ; for expect-exit
              | ε                               ; for expect-check / bare expect-prove-fail / unproved
code          := 'K' digit digit digit digit    ; e.g. K0201, K0301, K0320
needle        := non-empty text without newline ; substring matched against human or JSON diagnostics
integer       := '0' | [1-9] digit*
ws            := space | tab
```

Unrecognized `// expect-...` tokens are hard errors (`K0602`) so typos fail loudly. `// unproved` is a recognized modifier (§7.2) and does **not** alone select fixture mode—at least one `expect-*` directive is still required (§3.2).

### 7.2 Semantics

| Directive | Runner action | Pass when |
|---|---|---|
| `// expect-check` | `krait check` (proved unless `// unproved` also set) | Exit `0` |
| `// expect-error K0xxx` | `krait check [--unproved]` with `--json` internally | Exit `1` and at least one diagnostic `code == K0xxx`; if `needle` present, it appears in `message` or `obligation` |
| `// expect-prove-fail` | Always `krait prove` (never `krait check`, never `--unproved`; ignores CLI `--prove` / `--unproved`) with `--json` internally | Exit `1` and at least one diagnostic whose `code` is in the **proof-failure set** (§7.2.1) |
| `// expect-prove-fail K0xxx` | Same (`krait prove`), restricted code | That code is present **and** `K0xxx` is in the proof-failure set (§7.2.1); otherwise the fixture is misconfigured (`K0602` / case `error`) |
| `// expect-exit N` | Compile, link, run **`main` only** (fixture mode). Requires `fn main() -> i32` or `fn main()`. Never falls back to `#[test]` (that would be `K0601` under §3.2) | Process exit status equals `N`. `fn main() -> i32` uses the returned value; unit `fn main()` exits `0` on normal return. Missing `main` is `K0601` |
| `// unproved` | Modifier: pass `--unproved` to check/build for this file | Combined with the expect-* above; alone does not make a fixture. Must not combine with `expect-prove-fail` (`K0601`) |

Multiple `expect-error` lines in one file are **all** required (AND). Mixing `expect-exit` with `expect-error` / `expect-prove-fail` / `expect-check` is `K0601`.

#### 7.2.1 Proof-failure diagnostic set (closed)

Bare `// expect-prove-fail` (no code) passes only when `krait prove` exits `1` **and** at least one emitted diagnostic `code` is in this **closed** set:

| Code | Kind / meaning |
|---|---|
| `K0301` | Bounds |
| `K0302` | Overflow |
| `K0303` | Division |
| `K0304` | NaN under `#[forbid_nan]` |
| `K0305` | `#[total]` termination / IO / recursion proof failure |
| `K0310` | Contract (repeated non-trivial `ensures`) |
| `K0320` | Unproved / false `ensures` (SMT contract) |

No other codes satisfy bare `// expect-prove-fail`. In particular, parse (`K0001`), module (`K0002`/`K0003`), name/type (`K010x`/`K0201`), borrow/linear (`K040x`/`K050x`), runner (`K060x`), and internal errors **must not** make a bare prove-fail fixture pass. An explicit `// expect-prove-fail K0xxx` may only name a code from this same set.

### 7.3 Examples

```kr
// expect-error K0201
fn add(a: i32, b: i32) -> i32 { a + b }
fn main() -> i32 {
    let s: bool = add(2, 3);
    if s { 0 } else { 1 }
}
```

```kr
// expect-prove-fail K0301
fn get(xs: &[i32; 4], i: usize) -> i32 { xs[i] }
fn main() -> i32 {
    let xs: [i32; 4] = [1, 2, 3, 4];
    get(&xs, 1)
}
```

```kr
// expect-exit 1
fn main() -> i32 { 1 }
```

Fixture diagnostics reuse the existing `krait check --json` schema from `docs/SPEC.md` §4.3 / `selfhost/diag.kr` (`code`, `kind`, `status`, `function`, `span`, `obligation`, `assumptions`, `counterexample`, `suggested_fixes`, `trust`, `message`).

## 8. Output

### 8.1 Human (default)

Per case, one line (duration from the same monotonic clock as §3.3 / §8.2):

```text
ok   tests/kr/core/add.kr::adds_two (120ms)
ERR  tests/kr/bounds/oob.kr (80ms)
     check produced no diagnostics
TIME tests/kr/slow/hangs.kr::never_returns (30000ms)
```

Status prefixes: `ok` (`passed`), `FAIL` (`failed`), `TIME` (`timeout`), `ERR` (`error`).

Final summary (wall time for the whole run):

```text
12/13 passed in 1440ms
```

When any case timed out, the summary MAY note it (e.g. `11/13 passed, 1 timed out in 30120ms`); process exit is still `1`.

### 8.2 `--json` schema (`krait.test.v1`)

Stdout is a single JSON object. Every executed case—including each `#[test]`—appears as its own `tests[]` element with per-case timing (§3.3):

```json
{
  "schema": "krait.test.v1",
  "summary": {
    "total": 13,
    "passed": 11,
    "failed": 1,
    "timeout": 1,
    "skipped": 0,
    "filtered": 13,
    "duration_ms": 1440,
    "duration_us": 1440123
  },
  "tests": [
    {
      "id": "tests/kr/core/add.kr::adds_two",
      "kind": "unit",
      "status": "passed",
      "duration_ms": 120,
      "duration_us": 120450,
      "exit_code": 0,
      "message": "",
      "diagnostics": []
    },
    {
      "id": "tests/kr/bounds/oob.kr",
      "kind": "expect-error",
      "status": "error",
      "duration_ms": 80,
      "duration_us": 80110,
      "exit_code": 1,
      "message": "check produced no diagnostics",
      "diagnostics": []
    },
    {
      "id": "tests/kr/slow/hangs.kr::never_returns",
      "kind": "unit",
      "status": "timeout",
      "duration_ms": 30000,
      "duration_us": 30000100,
      "exit_code": -1,
      "message": "exceeded --timeout-ms 30000",
      "diagnostics": []
    }
  ]
}
```

Field rules:

- `kind`: `main` | `unit` | `expect-check` | `expect-error` | `expect-prove-fail` | `expect-exit`
- `status`: `passed` | `failed` | `timeout` | `error` (`timeout` = case exceeded `--timeout-ms`; `error` = runner/IO failure, not an assertion miss). `krait check` / `krait prove` exit `1` with empty or `[]` diagnostics is `error`, not `failed`.
- `summary.timeout`: required count of cases with `status: "timeout"` (may be `0`)
- `duration_us`: required integer microseconds from a monotonic clock for that case (or for `summary`, the whole run)
- `duration_ms`: required integer `duration_us / 1000` (same clock; kept for agents that prefer ms)
- `diagnostics`: copy of the `krait check --json` / `krait prove --json` array when the case invoked check or prove; otherwise `[]`
- Under `--fail-fast`, cases never started are omitted from `tests[]` (they are not `skipped`); `summary.filtered` still counts the filter match set
- Stable key order is preferred but not required; agents must parse as JSON, not line-oriented text
- When `--shard K/N` is given, emit `"shard": {"index": K, "total": N}`. Omit `shard` when `--shard` is absent
- `--json` `tests[]` rows stay in canonical discovery order, not worker completion order
- Schema name is versioned; breaking changes bump `krait.test.vN`

## 9. Boundary: native runner vs outer harness

| Concern | Owner |
|---|---|
| `#[test]`, fixtures, directory walks, `--json`, filters, isolation | Native `krait test` (`selfhost/cli.kr` + helpers) |
| Bootstrap stage2/stage3 fixed-point parity | `scripts/selfcompile.sh` / `scripts/verify-selfhost-bootstrap.sh` + thin Python |
| Cross-target matrix, static/dynamic link, solver install | CI (`scripts/ci-bootstrap.sh`) calling `krait test` plus remaining Python |
| LSP protocol, Pages build, pkg/git sandbox, edit-latency bench | Stay in `tests/selfhost/cases_*.py` until each has a native home |
| Mutating a body to check weak contracts | `krait mutate` (unchanged) |

After migration, `tests/selfhost/run.py` should:

1. Invoke `krait test tests/kr --json` (or package root) for the migrated corpus.
2. Keep only the Python cases that cannot express their oracle in `.kr` yet.
3. Continue setting `KRAIT_JOBS` appropriately around nested parallelism.

## 10. Incremental migration plan

Target layout (domain-organized, LLM-friendly, small files):

```text
tests/kr/
  core/           # parse, resolve, types, examples smoke
  bounds/         # K0301 and proved indexing
  safety/         # overflow K0302, division K0303, NaN K0304
  borrow/         # K0402 / K0403
  linear/         # K0501 / K0502
  contracts/      # ensures, forall, SMT
  attrs/          # #[total], #[specialize], #[grad], #[gpu_kernel]
  async/          # Future / pin / block_on
  llvm/           # emit-llvm smoke via expect-check + separate CLI harness if needed
  fixtures/       # shared negative samples mirrored from examples/learn/
  README.md       # how to add a test
```

Phased moves from `cases_*.py`:

| Phase | Source modules | Destination | Notes |
|---|---|---|---|
| A | `cases_core` negative strings + `examples/type_error.kr` / `failing_bounds.kr` | `tests/kr/core`, `tests/kr/bounds`, `tests/kr/fixtures` | Pure `expect-error` / `expect-prove-fail` |
| B | Positive `build_and_run` snippets with only exit-code oracles | `#[test]` or `main` files under matching domains | Prefer `#[test]` when helpers share a file |
| C | `cases_bounds`, `cases_late` contract rejects | `tests/kr/contracts`, `tests/kr/safety` | Keep solver-specific CLI checks in Python until `--solver` is a fixture modifier |
| D | `cases_async`, attr/GPU rejects | `tests/kr/async`, `tests/kr/attrs` | Host-IO/`K0340` as fixtures |
| E | Leftovers | thin Python | pkg, lsp, pages, llvm IR text needles, object cache, release |

Rules for each move:

1. Add the `.kr` file(s) first; run them with the new runner (TDD: failing runner feature, then green).
2. Delete the Python string literal / case only when the `.kr` file covers the same oracle.
3. Keep files small (one concern per file; prefer under ~80 lines).
4. Do not modify `docs/SPEC.md` in the same PR as large migrations; link this spec from tooling docs/`README` when ready.

## 11. Bootstrap staging (for #163 and releases)

1. **Specify** (this document, issue #162).
2. **Implement** behind stage3 in a developer tree (#163): TDD cases live as `.kr` under `tests/kr/` plus a few Python driver asserts that shell out to `krait test --json`.
3. **CI** keeps using the pinned bootstrap binary until a release includes the new `krait test`. Until then, `tests/selfhost/run.py` remains the default entry; new tests that need the runner feature-detect (`krait test --help` / a probe flag) or stay skipped on old binaries.
4. **Pin**: after a release ships the runner, bump the CI bootstrap tag and switch the suite to `krait test tests/kr` as the primary corpus.
5. **Dogfood**: once pinned, `selfhost/` may gain `#[test]` helpers; compiling the compiler still uses `krait build`, not `krait test`, for the bootstrap stages.

## 12. Canonical examples and TDD matrix (#163)

Implement against these cases first. Each row is a failing test before production code.

### 12.1 Discovery and back-compat

| Id | Setup | Expect |
|---|---|---|
| `tdd_legacy_main` | `examples/add.kr` via `krait test` | exit `0`, stdout/stderr contains `test ok: examples/add.kr` |
| `tdd_legacy_fail` | file with `fn main() -> i32 { 1 }` | exit `1`, message `test failed: exit status: 1` |
| `tdd_unit_discover` | file with two `#[test]` fns, no `main` | both run; ids include `::name`; two `tests[]` rows |
| `tdd_unit_filter` | three tests, `--filter one_name` | only one executed (`summary.filtered` / ran count) |
| `tdd_unit_continue_after_fail` | two `#[test]`s, first returns `1` | both rows present; first `failed`, second still ran |
| `tdd_fail_fast` | same file, `--fail-fast` | first fails; second never started |
| `tdd_per_test_timing` | two `#[test]`s, `--json` | each row has `duration_us` ≥ 0 and `duration_ms == duration_us / 1000` |
| `tdd_timeout_kills` | `#[test]` that loops forever, `--timeout-ms 50` | row `status: "timeout"`; process exit `1`; human prefix `TIME` |
| `tdd_default_unproved` | `#[test]` whose body would fail a proved build (e.g. unbounded `+`) | passes under default `krait test` (compile uses `--unproved`) |
| `tdd_prove_flag` | same file as `tdd_default_unproved`, with `--prove` | compile/prove fails; case non-`passed` |
| `tdd_skip_lib` | file with helpers only, no `main`/`#[test]`/expect | silent skip in directory walk |
| `tdd_conflict_attr` | `// expect-error` + `#[test]` in one file | `K0601`, case `failed` |

### 12.2 Isolation and parallelism

| Id | Setup | Expect |
|---|---|---|
| `tdd_no_stray_aout` | `krait test file.kr` without `-o` from a clean cwd | no new `a.out` / `*.c` in cwd after exit |
| `tdd_temp_cleanup` | run without `--keep-artifacts` | temp dir removed |
| `tdd_jobs_serial` | `--jobs 1` on a small directory | all pass; order may be discovery order |
| `tdd_jobs_parallel` | `--jobs 4` on ≥4 independent unit files | all pass; no cross-talk on artifacts |

### 12.3 JSON report

| Id | Setup | Expect |
|---|---|---|
| `tdd_json_schema` | `krait test <dir> --json` | `schema == "krait.test.v1"`; each `tests[]` row has `duration_us` and `duration_ms`; `summary` has `timeout` |
| `tdd_json_failure` | one deliberate fail | process exit `1`; failed entry has `status: "failed"` and nonempty `message` |
| `tdd_json_timeout` | one timed-out unit case, `--json` | that row has `status: "timeout"`; `summary.timeout >= 1` |
| `tdd_json_summary_counts` | mixed pass/fail/timeout without `--fail-fast` | `summary.passed + summary.failed + summary.timeout` (+ `error` rows if any) equals `tests.length` |

### 12.4 Fixtures

| Id | Setup | Expect |
|---|---|---|
| `tdd_expect_error_type` | mirror `examples/type_error.kr` + `// expect-error K0201` | pass |
| `tdd_expect_error_wrong_code` | same file but `// expect-error K0301` | fail (wrong code) |
| `tdd_expect_prove_fail_bounds` | mirror `examples/failing_bounds.kr` + `// expect-prove-fail K0301` | pass; runner must call `krait prove` |
| `tdd_expect_prove_fail_bare` | proved bounds failure + bare `// expect-prove-fail` (no code) | pass iff a §7.2.1 code is present |
| `tdd_expect_prove_fail_type_noise` | `// expect-prove-fail` on a file that only yields `K0201` (no proof code) | fail (type error must not satisfy bare prove-fail) |
| `tdd_expect_prove_fail_bad_code` | `// expect-prove-fail K0201` | fixture misconfigured (`K0602` / `error`); `K0201` not in §7.2.1 |
| `tdd_expect_exit` | `// expect-exit 1` with `fn main() -> i32 { 1 }` | pass |
| `tdd_expect_exit_needs_main` | `// expect-exit 0` with only a `#[test]` (no `main`) | `K0601` / mode conflict fail |
| `tdd_expect_check_ok` | `// expect-check` on `examples/add.kr` body | pass |
| `tdd_unproved_modifier` | proved-fail program + `// unproved` + `// expect-check` | pass under `--unproved` semantics |

### 12.5 Directory / package

| Id | Setup | Expect |
|---|---|---|
| `tdd_dir_walk` | nested `tests/kr/**/*.kr` | discovers all modes; stable ids |
| `tdd_filter_none` | `--filter zzz_no_match` | exit `1`, `no tests matched` |
| `tdd_list` | `--list --filter add` | prints ids only, exit `0`, no compile |

### 12.6 First migrated corpus (smoke)

Ship these real files in the implementation PR (not only TDD probes):

- `tests/kr/fixtures/type_error.kr` — `expect-error K0201`
- `tests/kr/fixtures/failing_bounds.kr` — `expect-prove-fail K0301`
- `tests/kr/fixtures/exit_one.kr` — `expect-exit 1`
- `tests/kr/core/add_tests.kr` — `#[test]` wrapping `add(2,3) == 5`
- `tests/kr/safety/overflow_reject.kr` — `expect-prove-fail K0302`
- `tests/kr/safety/div0_reject.kr` — `expect-prove-fail K0303`

## 13. Diagnostics owned by the test runner

| Code | Meaning |
|---|---|
| `K0601` | Conflicting test mode: `expect-*` with `#[test]`; incompatible expects together; `expect-prove-fail` with `// unproved`; or `expect-exit` without `main` |
| `K0602` | Unknown `// expect-...` directive token, or `// expect-prove-fail K0xxx` naming a code outside the §7.2.1 proof-failure set |
| `K0603` | `#[test]` function has parameters or a non-`i32` return type |

Emit these through the same JSON diagnostic shape as other `K0xxx` codes when the runner can surface them as case `diagnostics`; otherwise put the text in the case `message`.

## 14. Implementation sketch (non-normative)

Suggested split for #163 (keep functions small):

- `selfhost/cli.kr` — parse new flags; dispatch path kinds
- `selfhost/test_run.kr` (new) — walk, filter, schedule jobs, summarize
- `selfhost/test_disc.kr` (new) — scan `#[test]` and `// expect-*` without full compile when possible
- `selfhost/test_fix.kr` (new) — isolation + cleanup
- Reuse `diag::json_diag`, `cc::compile_path`, and existing link helpers

Strict TDD: land the §12 matrix as failing Python or `.kr` probes first, then the modules above.

## 15. Acceptance checklist (#162)

- [x] CLI flags (including `--fail-fast`, `--timeout-ms`, `--prove`), exit codes, and path rules documented
- [x] `#[test]` discovery and legacy `main` back-compat documented
- [x] Default `--unproved` for `unit`/`main`; `--prove` opt-in; `expect-prove-fail` always `krait prove`
- [x] Per-test execution, pass/fail/timeout, and monotonic timing (`duration_us` / `duration_ms`) aligned with §8.2
- [x] Temp isolation / no stray `a.out` documented (shared build dir per compile unit)
- [x] Parallelism and `KRAIT_JOBS` interaction documented
- [x] `--json` schema `krait.test.v1` documented (including `status: "timeout"` and `summary.timeout`)
- [x] Fixture directive grammar and semantics documented (`expect-exit` is `main`-only; bare prove-fail bound to §7.2.1)
- [x] Boundary vs outer harness documented
- [x] Migration plan from `cases_*.py` documented
- [x] TDD matrix and bootstrap staging for #163 documented

This file is the source of truth for the native test runner until its normative paragraphs are folded into `docs/SPEC.md` by a dedicated docs PR.
