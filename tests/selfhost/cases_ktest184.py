"""Parallel krait test, --shard K/N, jobs/timeout validation, and harness names.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from harness import (
    KRAIT,
    LINK_FLAG,
    ROOT,
    TARGET_ARGS,
    assert_ok,
    write_file,
)

UNIT_HANG = """#[test]
fn never_returns() -> i32 {
    let n: i32 = 0;
    while n < 1 {
    }
    0
}
"""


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


def _ids(report: dict) -> list[str]:
    return [str(row.get("id", "")) for row in (report.get("tests") or [])]


def _unit(name: str, body: str = "0") -> str:
    return f"#[test]\nfn {name}() -> i32 {{ {body} }}\n"


def _env_without_jobs() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("KRAIT_JOBS", None)
    return env


def _write_units(tree: pathlib.Path, names: list[str], body: str = "0") -> None:
    tree.mkdir(parents=True, exist_ok=True)
    for name in names:
        write_file(tree / f"{name}.kr", _unit(f"t_{name}", body))


SLOW_BODY = """
    let n: i32 = 0;
    while n < 1 {
    }
    0
"""


def test_krait_jobs_invalid_and_krait_jobs_env(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    for value in ("0", "-1", "nope", "1x", "01x", "", "18446744073709551616", "999"):
        proc = _run_test(src, "--jobs", value)
        if proc.returncode != 2:
            raise AssertionError(
                f"--jobs {value!r} should exit 2, got {proc.returncode}\n{proc.stdout}{proc.stderr}"
            )
    missing = _run_test(src, "--jobs")
    if missing.returncode != 2:
        raise AssertionError(missing.stdout + missing.stderr)

    env = os.environ.copy()
    for value in ("0", "-2", "abc", "1x"):
        env["KRAIT_JOBS"] = value
        proc = _run_test(src, env=env)
        if proc.returncode != 2:
            raise AssertionError(
                f"KRAIT_JOBS={value!r} should exit 2, got {proc.returncode}\n{proc.stdout}{proc.stderr}"
            )


def test_krait_jobs_parallel_isolation_order_and_child_jobs(tmp: pathlib.Path) -> None:
    tree = tmp / "parallel"
    tree.mkdir()
    for i in range(4):
        write_file(
            tree / f"f{i}.kr",
            "// expect-error K0201\n"
            "fn add(a: i32, b: i32) -> i32 { a + b }\n"
            f"fn main() -> i32 {{ let s: bool = add({i}, 3); if s {{ 0 }} else {{ 1 }} }}\n",
        )
    write_file(tree / "slow.kr", _unit("slow_ok", "let n: i32 = 0; while n < 0 { } 0"))
    write_file(tree / "a_fast.kr", _unit("fast_ok"))
    env = _env_without_jobs()
    proc = _run_test(str(tree), "--json", "--jobs", "4", env=env, timeout=60)
    assert_ok(proc, "parallel isolation")
    report = _json_report(proc)
    rows = report.get("tests") or []
    ids = _ids(report)
    if ids != sorted(ids):
        raise AssertionError(f"JSON rows not in discovery order: {ids}")
    if len(rows) != 6:
        raise AssertionError(report)
    if any(row.get("status") != "passed" for row in rows):
        raise AssertionError(report)

    log = tmp / "clang-jobs.log"
    wrapper_dir = tmp / "bin"
    wrapper_dir.mkdir()
    real_clang = subprocess.check_output(["/bin/sh", "-c", "command -v clang"], text=True).strip()
    wrapper = wrapper_dir / "clang"
    wrapper.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"${{KRAIT_JOBS-}}\" >> '{log}'\n"
        f"exec '{real_clang}' \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    env_wrap = env.copy()
    env_wrap["PATH"] = f"{wrapper_dir}{os.pathsep}{env_wrap.get('PATH', '')}"
    env_wrap["KRAIT_JOBS"] = "8"
    units = tmp / "childjobs"
    _write_units(units, ["u0", "u1", "u2", "u3"])
    child = _run_test(str(units), "--json", "--jobs", "4", env=env_wrap, timeout=60)
    assert_ok(child, "parallel child jobs")
    if not log.is_file():
        raise AssertionError("clang wrapper did not record KRAIT_JOBS")
    seen = [line.strip() for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not seen or any(item != "1" for item in seen):
        raise AssertionError(f"child compiles must see KRAIT_JOBS=1, got {seen}")


def test_krait_fail_fast_parallel_stops_new_workers(tmp: pathlib.Path) -> None:
    tree = tmp / "failfast"
    tree.mkdir()
    write_file(tree / "a_fail.kr", _unit("boom", "1"))
    for name in ("b", "c", "d", "e", "f", "g", "h"):
        write_file(tree / f"{name}.kr", _unit(f"hang_{name}", SLOW_BODY))
    proc = _run_test(str(tree), "--json", "--jobs", "2", "--fail-fast", "--timeout-ms", "300", timeout=20)
    if proc.returncode != 1:
        raise AssertionError(proc.stdout + proc.stderr)
    report = _json_report(proc)
    ids = _ids(report)
    if ids != sorted(ids):
        raise AssertionError(f"fail-fast JSON order: {ids}")
    if not ids or "a_fail.kr" not in ids[0]:
        raise AssertionError(report)
    if len(ids) >= 8:
        raise AssertionError(f"fail-fast launched every unit: {ids}")
    if (report.get("summary") or {}).get("filtered") != 8:
        raise AssertionError(report)


def test_krait_shard_partition_list_empty_and_json(tmp: pathlib.Path) -> None:
    tree = tmp / "shard"
    tree.mkdir()
    write_file(tree / "m_multi.kr", "#[test]\nfn one() -> i32 { 0 }\n#[test]\nfn two() -> i32 { 0 }\n")
    for name in ("a", "b", "c", "d"):
        write_file(tree / f"{name}.kr", _unit(f"t_{name}"))
    env = _env_without_jobs()
    collected: list[str] = []
    for k in (1, 2, 3):
        proc = _run_test(str(tree), "--json", "--jobs", "1", "--shard", f"{k}/3", env=env)
        assert_ok(proc, f"shard {k}/3")
        report = _json_report(proc)
        shard = report.get("shard") or {}
        if shard.get("index") != k or shard.get("total") != 3:
            raise AssertionError(report)
        ids = _ids(report)
        if ids != sorted(ids):
            raise AssertionError(ids)
        collected.extend(ids)
        listed = _run_test(str(tree), "--list", "--shard", f"{k}/3", env=env)
        assert_ok(listed, f"list shard {k}/3")
        list_ids = [line for line in listed.stdout.splitlines() if line.strip()]
        if list_ids != ids:
            raise AssertionError(f"list {list_ids} != json {ids}")
    if len(collected) != len(set(collected)):
        raise AssertionError(f"shards overlapped: {collected}")
    full = _run_test(str(tree), "--json", "--jobs", "1", env=env)
    assert_ok(full, "unsharded")
    full_ids = _ids(_json_report(full))
    if sorted(collected) != sorted(full_ids):
        raise AssertionError(f"union {sorted(collected)} != {sorted(full_ids)}")
    if "shard" in _json_report(full):
        raise AssertionError("unsharded JSON must omit shard metadata")
    multi_owners = [item for item in collected if "m_multi.kr::" in item]
    if len(multi_owners) != 2:
        raise AssertionError(collected)
    shard_hits = []
    for k in (1, 2, 3):
        proc = _run_test(str(tree), "--json", "--jobs", "1", "--shard", f"{k}/3", env=env)
        ids = _ids(_json_report(proc))
        if any("m_multi.kr::" in item for item in ids):
            shard_hits.append(k)
            if sum(1 for item in ids if "m_multi.kr::" in item) != 2:
                raise AssertionError(ids)
    if len(shard_hits) != 1:
        raise AssertionError(f"multi-test file split across shards: {shard_hits}")

    empty = _run_test(str(tree), "--json", "--shard", "6/6", env=env)
    if empty.returncode != 0:
        raise AssertionError(empty.stdout + empty.stderr)
    empty_report = _json_report(empty)
    if (empty_report.get("tests") or []) != []:
        raise AssertionError(empty_report)
    if (empty_report.get("summary") or {}).get("total") != 0:
        raise AssertionError(empty_report)

    filtered_empty = _run_test(str(tree), "--json", "--filter", "t_a", "--shard", "2/2", env=env)
    if filtered_empty.returncode != 0:
        raise AssertionError(
            "filter matched another shard; empty shard must exit 0\n"
            + filtered_empty.stdout
            + filtered_empty.stderr
        )
    none = _run_test(str(tree), "--filter", "zzz_no_match", "--shard", "1/2", env=env)
    if none.returncode != 1:
        raise AssertionError(none.stdout + none.stderr)
    if "no tests matched" not in (none.stdout + none.stderr):
        raise AssertionError(none.stdout + none.stderr)


def test_krait_shard_invalid_exits_2(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    bad = (
        "0/1",
        "1/0",
        "2/1",
        "1/2x",
        "1/",
        "/2",
        "1",
        "1/2/3",
        "1 /2",
        "+1/2",
        "-1/2",
        "1/-2",
        "01/2/",
        "18446744073709551616/2",
        "1/18446744073709551616",
    )
    for value in bad:
        proc = _run_test(src, "--shard", value)
        if proc.returncode != 2:
            raise AssertionError(
                f"--shard {value!r} should exit 2, got {proc.returncode}\n{proc.stdout}{proc.stderr}"
            )
    missing = _run_test(src, "--shard")
    if missing.returncode != 2:
        raise AssertionError(missing.stdout + missing.stderr)


def test_krait_timeout_ms_int64_boundary(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    ok = _run_test(src, "--timeout-ms", "9223372036854775807")
    assert_ok(ok, "timeout INT64_MAX")
    for value in ("9223372036854775808", "-1", "1.5", "9223372036854775807x"):
        proc = _run_test(src, "--timeout-ms", value)
        if proc.returncode != 2:
            raise AssertionError(
                f"--timeout-ms {value!r} should exit 2, got {proc.returncode}\n{proc.stdout}{proc.stderr}"
            )
        blob = proc.stdout + proc.stderr
        if "Illegal number" in blob:
            raise AssertionError(blob)


def _timeout_helper_from_source() -> str:
    text = (ROOT / "selfhost" / "test_os.kr").read_text(encoding="utf-8")
    start = text.find("fn timeout_helper()")
    end = text.find("fn run_timed_cmd(", start)
    if start < 0 or end < 0:
        raise AssertionError("timeout_helper() not found in selfhost/test_os.kr")
    lines: list[str] = []
    for raw in text[start:end].splitlines():
        marker = 'py_line(&mut b, "'
        if marker not in raw:
            continue
        body = raw.split(marker, 1)[1]
        if not body.endswith('");'):
            raise AssertionError(f"unparsed helper line: {raw}")
        lines.append(body[:-3])
    if not lines:
        raise AssertionError("timeout_helper() emitted no Python lines")
    return "\n".join(lines) + "\n"


def _eperm_python_wrapper(bindir: pathlib.Path) -> None:
    wrapper = bindir / "python3"
    wrapper.write_text(
        "#!"
        + sys.executable
        + "\n"
        "import os, runpy, signal, sys\n"
        "real = os.killpg\n"
        "def fake(pid, sig):\n"
        "    if sig == signal.SIGTERM:\n"
        "        try:\n"
        "            real(pid, sig)\n"
        "        except OSError:\n"
        "            pass\n"
        "        return\n"
        "    raise PermissionError(1, 'Operation not permitted')\n"
        "os.killpg = fake\n"
        "script = sys.argv[1]\n"
        "sys.argv = sys.argv[1:]\n"
        "runpy.run_path(script, run_name='__main__')\n",
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)


def test_krait_timeout_helper_eperm_writes_mark(tmp: pathlib.Path) -> None:
    helper = tmp / "timeout_helper.py"
    helper.write_text(_timeout_helper_from_source(), encoding="utf-8")
    mark = tmp / "timeout.mark"
    driver = tmp / "eperm_driver.py"
    driver.write_text(
        "import os, runpy, signal, sys\n"
        "real = os.killpg\n"
        "def fake(pid, sig):\n"
        "    if sig == signal.SIGTERM:\n"
        "        try:\n"
        "            real(pid, sig)\n"
        "        except OSError:\n"
        "            pass\n"
        "        return\n"
        "    raise PermissionError(1, 'Operation not permitted')\n"
        "os.killpg = fake\n"
        f"sys.argv = [{str(helper)!r}, '80', {str(mark)!r}, 'sleep 5']\n"
        f"runpy.run_path({str(helper)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(driver)],
        capture_output=True,
        text=True,
        check=False,
        timeout=8,
    )
    if proc.returncode != 0:
        raise AssertionError(
            "timeout helper must exit 0 after killpg EPERM\n"
            + proc.stdout
            + proc.stderr
        )
    if not mark.is_file() or mark.read_text(encoding="utf-8") != "timeout":
        raise AssertionError("timeout helper must write mark after killpg EPERM")

    bindir = tmp / "bin"
    bindir.mkdir()
    _eperm_python_wrapper(bindir)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    src = write_file(tmp / "hang.kr", UNIT_HANG)
    timed = _run_test(src, "--json", "--timeout-ms", "80", env=env, timeout=8)
    if timed.returncode != 1:
        raise AssertionError(timed.stdout + timed.stderr)
    report = _json_report(timed)
    rows = report.get("tests") or []
    if len(rows) != 1 or rows[0].get("status") != "timeout" or rows[0].get("exit_code") != -1:
        raise AssertionError(report)


def test_krait_timeout_helper_path_is_unique(tmp: pathlib.Path) -> None:
    source = (ROOT / "selfhost" / "test_os.kr").read_text(encoding="utf-8")
    if 'join2(dirname(mark), "krait-timeout.py")' in source:
        raise AssertionError("run_timed_cmd must not write a shared krait-timeout.py helper")
    tree = tmp / "hangs"
    tree.mkdir()
    write_file(tree / "a.kr", UNIT_HANG)
    write_file(tree / "b.kr", UNIT_HANG)

    def one(name: str) -> subprocess.CompletedProcess[str]:
        return _run_test(
            str(tree / name),
            "--json",
            "--timeout-ms",
            "80",
            timeout=8,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(one, ("a.kr", "b.kr")))
    for proc in results:
        report = _json_report(proc)
        rows = report.get("tests") or []
        if len(rows) != 1 or rows[0].get("status") != "timeout":
            raise AssertionError(report)
    leftovers = list(tmp.rglob("krait-timeout.py")) + list(pathlib.Path("/tmp").glob("krait-timeout.py"))
    if leftovers:
        raise AssertionError(f"shared timeout helper remains: {leftovers}")


def test_krait_timeout_reaps_grandchild(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "slow_check.kr",
        "// expect-check\n"
        + "\n".join(
            f"fn f{i}(a: i32, b: i32) -> i32 requires {{ a >= 0 }} requires {{ b >= 0 }} "
            "ensures { result >= 0 } { a + b }"
            for i in range(400)
        )
        + "\nfn main() -> i32 { 0 }\n",
    )
    before = _pids_named("z3")
    try:
        timed = _run_test(src, "--json", "--timeout-ms", "400", timeout=12)
    except subprocess.TimeoutExpired as exc:
        raise AssertionError("fixture check hung past --timeout-ms") from exc
    if timed.returncode != 1:
        raise AssertionError(timed.stdout + timed.stderr)
    report = _json_report(timed)
    rows = report.get("tests") or []
    if len(rows) != 1 or rows[0].get("status") != "timeout":
        raise AssertionError(report)
    time.sleep(0.2)
    leftover = _pids_named("z3") - before
    if leftover:
        raise AssertionError(f"timed-out check leaked z3 pids: {sorted(leftover)}")


def _pids_named(name: str) -> set[int]:
    proc = subprocess.run(
        ["ps", "-eo", "pid=,comm="],
        text=True,
        capture_output=True,
        check=False,
    )
    found: set[int] = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == name:
            found.add(int(parts[0]))
    return found


def test_krait_long_test_name_exact_match(tmp: pathlib.Path) -> None:
    prefix = "n" + ("x" * 255)
    first = prefix + "a"
    second = prefix + "b"
    if len(first) <= 256 or first[:256] != second[:256] or len(first) != len(second):
        raise AssertionError("fixture names must share a 256-byte prefix")
    src = write_file(
        tmp / "long.kr",
        f"#[test]\nfn {first}() -> i32 {{ 1 }}\n\n#[test]\nfn {second}() -> i32 {{ 0 }}\n",
    )
    proc = _run_test(src, "--json", "--filter", second)
    report = _json_report(proc)
    rows = report.get("tests") or []
    if len(rows) != 1 or not str(rows[0].get("id", "")).endswith("::" + second):
        raise AssertionError(report)
    if rows[0].get("status") != "passed" or proc.returncode != 0:
        raise AssertionError(
            "same-length names sharing a 256-byte prefix must dispatch exactly\n"
            + proc.stdout
            + proc.stderr
        )


def test_krait_prove_serial_and_prove_fail_serial(tmp: pathlib.Path) -> None:
    tree = tmp / "prove_mix"
    tree.mkdir()
    write_file(tree / "unit.kr", _unit("ok_unit"))
    write_file(
        tree / "bounds.kr",
        "// expect-prove-fail K0301\n"
        "fn get(xs: &[i32; 4], i: usize) -> i32 { xs[i] }\n"
        "fn main() -> i32 {\n"
        "    let xs: [i32; 4] = [1, 2, 3, 4];\n"
        "    get(&xs, 1)\n"
        "}\n",
    )
    env = _env_without_jobs()
    mixed = _run_test(str(tree), "--json", "--jobs", "4", env=env, timeout=60)
    assert_ok(mixed, "prove-fail mixed parallel")
    mixed_ids = _ids(_json_report(mixed))
    if mixed_ids != sorted(mixed_ids):
        raise AssertionError(mixed_ids)
    proved = _run_test(str(tree / "unit.kr"), "--json", "--prove", "--jobs", "4", env=env)
    assert_ok(proved, "prove serial unit")
    debug = _run_test(str(tree / "unit.kr"), "--prove", "--debug")
    if debug.returncode != 2:
        raise AssertionError(f"--prove --debug should exit 2, got {debug.returncode}\n{debug.stderr}")
