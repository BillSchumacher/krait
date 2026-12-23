"""Native `krait test` runner: discovery, timing, filters, JSON, fixtures, cleanup.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess

from harness import (
    KRAIT,
    LINK_FLAG,
    ROOT,
    TARGET_ARGS,
    assert_ok,
    write_file,
)


def _run_test(
    *args: str,
    cwd: pathlib.Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [KRAIT, "test", *args, LINK_FLAG, *TARGET_ARGS],
        cwd=str(cwd or ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )


def _json_report(proc: subprocess.CompletedProcess[str]) -> dict:
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"expected JSON report, exit {proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
        ) from exc
    if not isinstance(report, dict):
        raise TypeError(report)
    return report


def _cwd_artifacts(cwd: pathlib.Path) -> set[str]:
    names = set()
    for path in cwd.iterdir():
        if path.name in {"a.out", "a.out.c", "a.out.rt.c"} or path.suffix == ".c":
            names.add(path.name)
    return names


def _assert_timing(row: dict) -> None:
    if "duration_us" not in row or "duration_ms" not in row:
        raise AssertionError(row)
    duration_us = row["duration_us"]
    duration_ms = row["duration_ms"]
    if not isinstance(duration_us, int) or duration_us < 0:
        raise AssertionError(row)
    if duration_ms != duration_us // 1000:
        raise AssertionError(row)


UNIT_TWO = """fn add(a: i32, b: i32) -> i32
    requires { a >= 0 && a <= 1000 && b >= 0 && b <= 1000 }
{
    a + b
}

#[test]
fn adds_two() -> i32 {
    if add(2, 3) == 5 { 0 } else { 1 }
}

#[test]
fn adds_zero() -> i32 {
    if add(0, 0) == 0 { 0 } else { 1 }
}
"""

UNIT_THREE = """#[test]
fn one_name() -> i32 { 0 }

#[test]
fn other_name() -> i32 { 0 }

#[test]
fn third_name() -> i32 { 0 }
"""

UNIT_FAIL_THEN_PASS = """#[test]
fn first_fails() -> i32 { 1 }

#[test]
fn second_passes() -> i32 { 0 }
"""


def test_krait_legacy_main_and_fail(tmp: pathlib.Path) -> None:
    tested = _run_test("examples/add.kr")
    assert_ok(tested, "legacy add")
    blob = tested.stdout + tested.stderr
    if "test ok: examples/add.kr" not in blob:
        raise AssertionError(tested.stdout + tested.stderr)

    fail_src = write_file(tmp / "exit1.kr", "fn main() -> i32 {\n    1\n}\n")
    failed = _run_test(fail_src)
    if failed.returncode != 1:
        raise AssertionError(f"expected test failure, got {failed.returncode}\n{failed.stderr}")
    if "test failed: exit status: 1" not in (failed.stdout + failed.stderr):
        raise AssertionError(failed.stdout + failed.stderr)


def test_krait_unit_discover_filter_and_timing(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "unit.kr", UNIT_TWO)
    proc = _run_test(src, "--json")
    assert_ok(proc, "unit discover")
    report = _json_report(proc)
    if report.get("schema") != "krait.test.v1":
        raise AssertionError(report)
    rows = report.get("tests") or []
    if len(rows) != 2:
        raise AssertionError(report)
    ids = [row.get("id", "") for row in rows]
    if not any(item.endswith("::adds_two") for item in ids):
        raise AssertionError(ids)
    if not any(item.endswith("::adds_zero") for item in ids):
        raise AssertionError(ids)
    for row in rows:
        if row.get("kind") != "unit" or row.get("status") != "passed":
            raise AssertionError(row)
        _assert_timing(row)
    summary = report.get("summary") or {}
    if "timeout" not in summary:
        raise AssertionError(summary)
    _assert_timing(summary)

    filtered = _run_test(src, "--json", "--filter", "adds_two")
    assert_ok(filtered, "unit filter")
    filtered_report = _json_report(filtered)
    filtered_rows = filtered_report.get("tests") or []
    if len(filtered_rows) != 1 or not str(filtered_rows[0].get("id", "")).endswith("::adds_two"):
        raise AssertionError(filtered_report)
    if (filtered_report.get("summary") or {}).get("filtered") != 1:
        raise AssertionError(filtered_report)


def test_krait_unit_continue_fail_fast_and_json_failure(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "mix.kr", UNIT_FAIL_THEN_PASS)
    continued = _run_test(src, "--json")
    if continued.returncode != 1:
        raise AssertionError(continued.stdout + continued.stderr)
    report = _json_report(continued)
    rows = report.get("tests") or []
    if len(rows) != 2:
        raise AssertionError(report)
    if rows[0].get("status") != "failed" or rows[1].get("status") != "passed":
        raise AssertionError(rows)
    if not rows[0].get("message"):
        raise AssertionError(rows[0])
    summary = report.get("summary") or {}
    if summary.get("passed", 0) + summary.get("failed", 0) + summary.get("timeout", 0) != len(rows):
        raise AssertionError(summary)

    stopped = _run_test(src, "--json", "--fail-fast")
    if stopped.returncode != 1:
        raise AssertionError(stopped.stdout + stopped.stderr)
    fast = _json_report(stopped)
    fast_rows = fast.get("tests") or []
    if len(fast_rows) != 1 or fast_rows[0].get("status") != "failed":
        raise AssertionError(fast)
    if (fast.get("summary") or {}).get("filtered") != 2:
        raise AssertionError(fast)


def test_krait_json_schema_dir_walk_list_and_skip(tmp: pathlib.Path) -> None:
    tree = tmp / "suite"
    (tree / "nested").mkdir(parents=True)
    write_file(tree / "unit.kr", UNIT_THREE)
    write_file(tree / "nested" / "lib.kr", "fn helper() -> i32 { 1 }\n")
    write_file(tree / "main.kr", "fn main() -> i32 { 0 }\n")
    proc = _run_test(str(tree), "--json", "--jobs", "1")
    assert_ok(proc, "dir walk")
    report = _json_report(proc)
    if report.get("schema") != "krait.test.v1":
        raise AssertionError(report)
    if "timeout" not in (report.get("summary") or {}):
        raise AssertionError(report)
    rows = report.get("tests") or []
    ids = [row.get("id", "") for row in rows]
    if not any(item.endswith("unit.kr::one_name") for item in ids):
        raise AssertionError(ids)
    if not any(item.endswith("main.kr") for item in ids):
        raise AssertionError(ids)
    if any("lib.kr" in item for item in ids):
        raise AssertionError(ids)
    for row in rows:
        _assert_timing(row)

    listed = _run_test(str(tree), "--list", "--filter", "one_name")
    assert_ok(listed, "list")
    lines = [line for line in listed.stdout.splitlines() if line.strip()]
    if len(lines) != 1 or "one_name" not in lines[0]:
        raise AssertionError(listed.stdout)
    if any(line.startswith(("ok ", "FAIL ", "TIME ", "ERR ")) or "passed" in line for line in lines):
        raise AssertionError(listed.stdout)

    none = _run_test(str(tree), "--filter", "zzz_no_match")
    if none.returncode != 1:
        raise AssertionError(none.stdout + none.stderr)
    if "no tests matched" not in (none.stdout + none.stderr):
        raise AssertionError(none.stdout + none.stderr)


def _isolated_temp_dirs(root: pathlib.Path) -> set[pathlib.Path]:
    if not root.is_dir():
        return set()
    return {path for path in root.glob("krait-test-*") if path.is_dir()}


def test_krait_no_stray_artifacts_and_temp_cleanup(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "clean.kr", "fn main() -> i32 { 0 }\n")
    env_tmp = tmp / "tmpdir"
    env_tmp.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(env_tmp)
    before_cwd = _cwd_artifacts(ROOT)
    proc = _run_test(src, env=env)
    assert_ok(proc, "clean pass")
    leftover_cwd = _cwd_artifacts(ROOT) - before_cwd
    if leftover_cwd:
        raise AssertionError(f"stray cwd artifacts: {sorted(leftover_cwd)}")
    leftover_tmp = _isolated_temp_dirs(env_tmp)
    if leftover_tmp:
        raise AssertionError(f"stray temp dirs: {sorted(str(p) for p in leftover_tmp)}")

    fail_src = write_file(tmp / "clean_fail.kr", "fn main() -> i32 { 1 }\n")
    failed = _run_test(fail_src, env=env)
    if failed.returncode != 1:
        raise AssertionError(failed.stdout + failed.stderr)
    leftover_cwd = _cwd_artifacts(ROOT) - before_cwd
    if leftover_cwd:
        raise AssertionError(f"stray cwd artifacts after fail: {sorted(leftover_cwd)}")
    leftover_tmp = _isolated_temp_dirs(env_tmp)
    if leftover_tmp:
        raise AssertionError(f"stray temp dirs after fail: {sorted(str(p) for p in leftover_tmp)}")

    unit = write_file(tmp / "clean_unit.kr", UNIT_FAIL_THEN_PASS)
    unit_fail = _run_test(unit, env=env)
    if unit_fail.returncode != 1:
        raise AssertionError(unit_fail.stdout + unit_fail.stderr)
    leftover_tmp = _isolated_temp_dirs(env_tmp)
    if leftover_tmp:
        raise AssertionError(f"stray temp dirs after unit fail: {sorted(str(p) for p in leftover_tmp)}")


def test_krait_negative_fixtures(tmp: pathlib.Path) -> None:
    type_src = write_file(
        tmp / "type_error.kr",
        "// expect-error K0201\n"
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    let s: bool = add(2, 3);\n"
        "    if s { 0 } else { 1 }\n"
        "}\n",
    )
    assert_ok(_run_test(type_src), "expect-error K0201")

    wrong = write_file(
        tmp / "wrong_code.kr",
        "// expect-error K0301\n"
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    let s: bool = add(2, 3);\n"
        "    if s { 0 } else { 1 }\n"
        "}\n",
    )
    wrong_proc = _run_test(wrong, "--json")
    if wrong_proc.returncode != 1:
        raise AssertionError(wrong_proc.stdout + wrong_proc.stderr)
    wrong_row = (_json_report(wrong_proc).get("tests") or [None])[0]
    if not wrong_row or wrong_row.get("status") != "failed":
        raise AssertionError(wrong_row)

    bounds = write_file(
        tmp / "failing_bounds.kr",
        "// expect-prove-fail K0301\n"
        "fn get(xs: &[i32; 4], i: usize) -> i32 { xs[i] }\n"
        "fn main() -> i32 {\n"
        "    let xs: [i32; 4] = [1, 2, 3, 4];\n"
        "    get(&xs, 1)\n"
        "}\n",
    )
    assert_ok(_run_test(bounds), "expect-prove-fail K0301")

    exit_one = write_file(tmp / "exit_one.kr", "// expect-exit 1\nfn main() -> i32 { 1 }\n")
    assert_ok(_run_test(exit_one), "expect-exit 1")

    needs_main = write_file(
        tmp / "needs_main.kr",
        "// expect-exit 0\n#[test]\nfn only_unit() -> i32 { 0 }\n",
    )
    conflict = _run_test(needs_main, "--json")
    if conflict.returncode != 1:
        raise AssertionError(conflict.stdout + conflict.stderr)
    conflict_blob = conflict.stdout + conflict.stderr
    if "K0601" not in conflict_blob:
        raise AssertionError(conflict_blob)

    check_ok = write_file(
        tmp / "check_ok.kr",
        "// expect-check\n"
        "fn add(a: i32, b: i32) -> i32\n"
        "    requires { a >= 0 && a <= 1000 && b >= 0 && b <= 1000 }\n"
        "{ a + b }\n"
        "fn main() -> i32 { if add(2, 3) == 5 { 0 } else { 1 } }\n",
    )
    assert_ok(_run_test(check_ok), "expect-check")

    unproved = write_file(
        tmp / "unproved.kr",
        "// unproved\n// expect-check\nfn main() -> i32 {\n    let x: i32 = 2000000000;\n    x + x\n}\n",
    )
    assert_ok(_run_test(unproved), "unproved expect-check")

    mixed = write_file(
        tmp / "mixed.kr",
        "// expect-error K0201\n#[test]\nfn nope() -> i32 { 0 }\n",
    )
    mixed_proc = _run_test(mixed, "--json")
    if mixed_proc.returncode != 1:
        raise AssertionError(mixed_proc.stdout + mixed_proc.stderr)
    if "K0601" not in (mixed_proc.stdout + mixed_proc.stderr):
        raise AssertionError(mixed_proc.stdout + mixed_proc.stderr)


def test_krait_jobs_parallel_and_corpus(tmp: pathlib.Path) -> None:
    tree = tmp / "jobs"
    tree.mkdir()
    for i in range(4):
        write_file(tree / f"u{i}.kr", f"#[test]\nfn t{i}() -> i32 {{ 0 }}\n")
    proc = _run_test(str(tree), "--json", "--jobs", "4")
    assert_ok(proc, "jobs parallel")
    report = _json_report(proc)
    if len(report.get("tests") or []) != 4:
        raise AssertionError(report)

    corpus = ROOT / "tests" / "kr"
    if not corpus.is_dir():
        raise AssertionError("missing tests/kr smoke corpus")
    smoked = _run_test(str(corpus), "--json")
    assert_ok(smoked, "tests/kr corpus")
    corpus_report = _json_report(smoked)
    if corpus_report.get("schema") != "krait.test.v1":
        raise AssertionError(corpus_report)
    if (corpus_report.get("summary") or {}).get("failed", 1) != 0:
        raise AssertionError(corpus_report)


UNIT_UNBOUNDED_ADD = """fn add(a: i32, b: i32) -> i32 { a + b }

#[test]
fn adds_small() -> i32 {
    if add(2, 3) == 5 { 0 } else { 1 }
}
"""

UNIT_HANG = """#[test]
fn never_returns() -> i32 {
    let n: i32 = 0;
    while n < 1 {
    }
    0
}
"""


def test_krait_timeout_kills_and_json(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "hang.kr", UNIT_HANG)
    try:
        timed = _run_test(src, "--json", "--timeout-ms", "50", timeout=8)
    except subprocess.TimeoutExpired as exc:
        raise AssertionError("krait test hung past the --timeout-ms budget") from exc
    if timed.returncode != 1:
        raise AssertionError(timed.stdout + timed.stderr)
    report = _json_report(timed)
    rows = report.get("tests") or []
    if len(rows) != 1 or rows[0].get("status") != "timeout":
        raise AssertionError(report)
    if rows[0].get("exit_code") != -1:
        raise AssertionError(rows[0])
    if (report.get("summary") or {}).get("timeout", 0) < 1:
        raise AssertionError(report)
    human = _run_test(src, "--timeout-ms", "50", timeout=8)
    if human.returncode != 1:
        raise AssertionError(human.stdout + human.stderr)
    if "TIME" not in (human.stdout + human.stderr):
        raise AssertionError(human.stdout + human.stderr)

    bad = _run_test(src, "--timeout-ms", "nope")
    if bad.returncode != 2:
        raise AssertionError(f"invalid --timeout-ms should exit 2, got {bad.returncode}\n{bad.stderr}")
    missing = _run_test(src, "--timeout-ms")
    if missing.returncode != 2:
        raise AssertionError(missing.stdout + missing.stderr)


MAIN_HANG = """// expect-exit 0
fn main() -> i32 {
    let n: i32 = 0;
    while n < 1 {
    }
    0
}
"""

def _slow_fixture(header: str) -> str:
    lines = [header]
    for i in range(200):
        lines.append(
            f"fn f{i}(a: i32, b: i32) -> i32 "
            "requires { a >= 0 } requires { b >= 0 } ensures { result >= 0 } { a + b }"
        )
    lines.append("fn main() -> i32 { 0 }")
    return "\n".join(lines) + "\n"

def _assert_timeout_row(proc: subprocess.CompletedProcess[str], label: str) -> None:
    if proc.returncode != 1:
        raise AssertionError(f"{label} should exit 1\n{proc.stdout}{proc.stderr}")
    report = _json_report(proc)
    rows = report.get("tests") or []
    if len(rows) != 1 or rows[0].get("status") != "timeout":
        raise AssertionError(f"{label}: {report}")
    if rows[0].get("exit_code") != -1:
        raise AssertionError(rows[0])
    if (report.get("summary") or {}).get("timeout", 0) < 1:
        raise AssertionError(report)


def test_krait_expect_exit_timeout(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "hang_exit.kr", MAIN_HANG)
    try:
        timed = _run_test(src, "--json", "--timeout-ms", "50", timeout=8)
    except subprocess.TimeoutExpired as exc:
        raise AssertionError("expect-exit hung past the --timeout-ms budget") from exc
    _assert_timeout_row(timed, "expect-exit timeout")
    human = _run_test(src, "--timeout-ms", "50", timeout=8)
    if human.returncode != 1:
        raise AssertionError(human.stdout + human.stderr)
    if "TIME" not in (human.stdout + human.stderr):
        raise AssertionError(human.stdout + human.stderr)
    blob = human.stdout + human.stderr
    if "expected exit" in blob:
        raise AssertionError(blob)


def test_krait_fixture_check_prove_timeout(tmp: pathlib.Path) -> None:
    check_src = write_file(tmp / "check_slow.kr", _slow_fixture("// expect-check"))
    prove_src = write_file(tmp / "prove_slow.kr", _slow_fixture("// expect-prove-fail"))
    try:
        checked = _run_test(check_src, "--json", "--timeout-ms", "50", timeout=8)
        proved = _run_test(prove_src, "--json", "--timeout-ms", "50", timeout=8)
    except subprocess.TimeoutExpired as exc:
        raise AssertionError("fixture check/prove hung past the --timeout-ms budget") from exc
    _assert_timeout_row(checked, "expect-check timeout")
    _assert_timeout_row(proved, "expect-prove-fail timeout")
    human = _run_test(check_src, "--timeout-ms", "50", timeout=8)
    if human.returncode != 1:
        raise AssertionError(human.stdout + human.stderr)
    if "TIME" not in (human.stdout + human.stderr):
        raise AssertionError(human.stdout + human.stderr)


def test_krait_timeout_ms_overflow_exits_2(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    for value in ("18446744073709551616", "99999999999999999999999"):
        proc = _run_test(src, "--timeout-ms", value)
        if proc.returncode != 2:
            raise AssertionError(
                f"overflow --timeout-ms {value} should exit 2, got {proc.returncode}\n"
                f"{proc.stdout}{proc.stderr}"
            )
        blob = proc.stdout + proc.stderr
        if "overflow panic" in blob:
            raise AssertionError(blob)


def test_krait_default_unproved_and_prove_flag(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "unbounded.kr", UNIT_UNBOUNDED_ADD)
    defaulted = _run_test(src, "--json")
    assert_ok(defaulted, "default unproved unit")
    report = _json_report(defaulted)
    rows = report.get("tests") or []
    if len(rows) != 1 or rows[0].get("status") != "passed":
        raise AssertionError(report)

    proved = _run_test(src, "--json", "--prove")
    if proved.returncode != 1:
        raise AssertionError(proved.stdout + proved.stderr)
    proved_rows = _json_report(proved).get("tests") or []
    if not proved_rows or proved_rows[0].get("status") == "passed":
        raise AssertionError(proved_rows)

    both = _run_test(src, "--prove", "--unproved")
    if both.returncode != 2:
        raise AssertionError(f"--prove with --unproved should exit 2, got {both.returncode}\n{both.stderr}")

    main_src = write_file(
        tmp / "main_unbounded.kr",
        "fn add(a: i32, b: i32) -> i32 { a + b }\nfn main() -> i32 { if add(2, 3) == 5 { 0 } else { 1 } }\n",
    )
    assert_ok(_run_test(main_src), "default unproved main")
    main_proved = _run_test(main_src, "--prove")
    if main_proved.returncode != 1:
        raise AssertionError(main_proved.stdout + main_proved.stderr)


def test_krait_prove_fail_closed_set_and_conflicts(tmp: pathlib.Path) -> None:
    bare = write_file(
        tmp / "bare_bounds.kr",
        "// expect-prove-fail\n"
        "fn get(xs: &[i32; 4], i: usize) -> i32 { xs[i] }\n"
        "fn main() -> i32 {\n"
        "    let xs: [i32; 4] = [1, 2, 3, 4];\n"
        "    get(&xs, 1)\n"
        "}\n",
    )
    assert_ok(_run_test(bare), "bare expect-prove-fail")
    assert_ok(_run_test(bare, "--unproved"), "prove-fail ignores --unproved")

    grad = write_file(
        tmp / "grad_k0330.kr",
        "// expect-prove-fail\n"
        "#[grad]\n"
        "fn bad(x: i32) -> i32 { x + 1 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    grad_proc = _run_test(grad, "--json")
    if grad_proc.returncode != 1:
        raise AssertionError(grad_proc.stdout + grad_proc.stderr)
    grad_row = (_json_report(grad_proc).get("tests") or [None])[0]
    if not grad_row or grad_row.get("status") == "passed":
        raise AssertionError(grad_row)

    typed = write_file(
        tmp / "type_noise.kr",
        "// expect-prove-fail\n"
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    let s: bool = add(2, 3);\n"
        "    if s { 0 } else { 1 }\n"
        "}\n",
    )
    typed_proc = _run_test(typed, "--json")
    if typed_proc.returncode != 1:
        raise AssertionError(typed_proc.stdout + typed_proc.stderr)
    typed_row = (_json_report(typed_proc).get("tests") or [None])[0]
    if not typed_row or typed_row.get("status") == "passed":
        raise AssertionError(typed_row)

    bad_code = write_file(
        tmp / "bad_prove_code.kr",
        "// expect-prove-fail K0201\n"
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    let s: bool = add(2, 3);\n"
        "    if s { 0 } else { 1 }\n"
        "}\n",
    )
    bad_proc = _run_test(bad_code, "--json")
    if bad_proc.returncode != 1:
        raise AssertionError(bad_proc.stdout + bad_proc.stderr)
    bad_blob = bad_proc.stdout + bad_proc.stderr
    if "K0602" not in bad_blob:
        raise AssertionError(bad_blob)
    bad_row = (_json_report(bad_proc).get("tests") or [None])[0]
    if not bad_row or bad_row.get("status") != "error":
        raise AssertionError(bad_row)

    mixed = write_file(
        tmp / "unproved_prove.kr",
        "// unproved\n// expect-prove-fail K0301\n"
        "fn get(xs: &[i32; 4], i: usize) -> i32 { xs[i] }\n"
        "fn main() -> i32 {\n"
        "    let xs: [i32; 4] = [1, 2, 3, 4];\n"
        "    get(&xs, 1)\n"
        "}\n",
    )
    mixed_proc = _run_test(mixed, "--json")
    if mixed_proc.returncode != 1:
        raise AssertionError(mixed_proc.stdout + mixed_proc.stderr)
    if "K0601" not in (mixed_proc.stdout + mixed_proc.stderr):
        raise AssertionError(mixed_proc.stdout + mixed_proc.stderr)

    build_fail = write_file(tmp / "broken.kr", "fn main() -> i32 { missing }\n")
    broken = _run_test(build_fail, "--json")
    if broken.returncode != 1:
        raise AssertionError(broken.stdout + broken.stderr)
    if "ERR" not in broken.stderr:
        raise AssertionError(broken.stdout + broken.stderr)
    broken_row = (_json_report(broken).get("tests") or [None])[0]
    if not broken_row or broken_row.get("status") != "error":
        raise AssertionError(broken_row)
