"""Issue #210: parallel worker pool races, KRAIT_JOBS capture, and temp dirs.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import stat
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS, write_file

PAR_KR = ROOT / "selfhost" / "test_par.kr"
RUN_KR = ROOT / "selfhost" / "test_run.kr"
OS_KR = ROOT / "selfhost" / "test_os.kr"
CASE_KR = ROOT / "selfhost" / "test_case.kr"

EXPECT_ERROR = (
    "// expect-error K0201\n"
    "fn add(a: i32, b: i32) -> i32 { a + b }\n"
    "fn main() -> i32 { let s: bool = add(1, 3); if s { 0 } else { 1 } }\n"
)

UNIT_HANG = """#[test]
fn never_returns() -> i32 {
    let n: i32 = 0;
    while n < 1 {
    }
    0
}
"""


def _unit(name: str, body: str = "0") -> str:
    return f"#[test]\nfn {name}() -> i32 {{ {body} }}\n"


def _run_test(
    *args: str,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [KRAIT, "test", *args, LINK_FLAG, *TARGET_ARGS],
        cwd=str(ROOT),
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


def _fn_body(source: str, name: str) -> str:
    needle = f"fn {name}("
    start = source.find(needle)
    if start < 0:
        raise AssertionError(f"missing function {name}")
    rest = source[start:]
    nxt = rest.find("\nfn ", 1)
    return rest if nxt < 0 else rest[:nxt]


def _sh_quote(path: pathlib.Path | str) -> str:
    return "'" + str(path).replace("'", "'\\''") + "'"


def _chmod_exec(path: pathlib.Path) -> None:
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _present(path: pathlib.Path) -> bool:
    return path.exists() or path.is_symlink()


def _real_printenv() -> str:
    for cand in ("/usr/bin/printenv", "/bin/printenv"):
        path = pathlib.Path(cand)
        if _present(path):
            return cand
    raise AssertionError("printenv is required for the PATH shim tests")


def _dir_entries(root: pathlib.Path) -> set[str]:
    if not root.is_dir():
        return set()
    return {path.name for path in root.iterdir()}


def _chmod_run_dir_unwritable(scratch: pathlib.Path, proc: subprocess.Popen[str]) -> pathlib.Path | None:
    deadline = time.time() + 5
    while time.time() < deadline and proc.poll() is None:
        found = list(scratch.glob("krait-test-run-*"))
        if found:
            found[0].chmod(0o555)
            return found[0]
        time.sleep(0.0005)
    return None


def test_krait_pool_helper_atomic_done_and_readonly_running_count(tmp: pathlib.Path) -> None:
    del tmp
    source = PAR_KR.read_text(encoding="utf-8")
    if "python3" in source:
        raise AssertionError("pool helper must not require python3")
    running = _fn_body(source, "pool_head")
    if "running_count()" not in running:
        raise AssertionError("pool_head must define running_count")
    if "wait " in running or "wait\t" in running:
        raise AssertionError("running_count must not wait on worker PIDs")
    count_body = running.split("running_count()", 1)[1].split("note_fail", 1)[0]
    if "echo $rc" in count_body or "publish " in count_body:
        raise AssertionError("running_count must not write worker done files")
    if "mv -f" not in source:
        raise AssertionError("worker pid/done files must be published with atomic mv -f")
    if "exit $rc" not in source:
        raise AssertionError("workers must exit $rc inside the background subshell")
    tail = _fn_body(source, "pool_tail")
    if "wait" not in tail:
        raise AssertionError("pool_tail must wait on worker PIDs")
    if ".done" not in tail:
        raise AssertionError("pool_tail must backfill missing done files")
    if "! -f" not in tail and "[ ! -f" not in tail:
        raise AssertionError("pool_tail must backfill a done file only when it is still absent")
    if "exit 130" not in source or "INT" not in source:
        raise AssertionError("pool helper must trap INT and exit 130")
    if "exit 143" not in source or "TERM" not in source:
        raise AssertionError("pool helper must trap TERM and exit 143")


def test_krait_invalid_krait_jobs_boundaries_still_exit_2(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    env = os.environ.copy()
    for value in ("", "0", "-2", "257", "abc", "1x", "2\n", "9223372036854775808"):
        env["KRAIT_JOBS"] = value
        proc = _run_test(src, env=env, timeout=20)
        blob = proc.stdout + proc.stderr
        if proc.returncode != 2:
            raise AssertionError(
                f"KRAIT_JOBS={value!r} should exit 2, got {proc.returncode}\n{blob}"
            )
        if "invalid KRAIT_JOBS" not in blob:
            raise AssertionError(f"KRAIT_JOBS={value!r} must report invalid KRAIT_JOBS\n{blob}")


def test_krait_jobs_capture_failure_is_not_invalid_jobs(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    scratch = tmp / "scratch"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env["KRAIT_JOBS"] = "1"
    proc = subprocess.Popen(
        [KRAIT, "test", src, LINK_FLAG, *TARGET_ARGS],
        cwd=str(ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    locked = _chmod_run_dir_unwritable(scratch, proc)
    try:
        stdout, stderr = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"capture-failure probe hung\n{stdout}{stderr}") from exc
    finally:
        if locked is not None:
            try:
                locked.chmod(0o755)
            except OSError:
                pass
    blob = stdout + stderr
    if locked is None:
        raise AssertionError("did not observe a krait-test-run directory to lock\n" + blob)
    if proc.returncode == 0:
        raise AssertionError("capture/exec failure must not exit 0\n" + blob)
    if proc.returncode == 2 or "invalid KRAIT_JOBS" in blob:
        raise AssertionError(
            "capture/exec failure must not be reported as invalid KRAIT_JOBS\n" + blob
        )
    if proc.returncode != 1:
        raise AssertionError(
            f"capture/exec failure should exit 1, got {proc.returncode}\n{blob}"
        )
    if "KRAIT_JOBS capture failed" not in blob:
        raise AssertionError("capture/exec failure must report KRAIT_JOBS capture failed\n" + blob)


def test_krait_failing_printenv_does_not_hide_invalid_jobs(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    bindir = tmp / "bin"
    bindir.mkdir()
    ran = tmp / "printenv.ran"
    shim = bindir / "printenv"
    real = _real_printenv()
    shim.write_text(
        "#!/bin/sh\n"
        f"echo ran >> {_sh_quote(ran)}\n"
        'if [ "$1" = "KRAIT_JOBS" ]; then\n'
        "  exit 127\n"
        "fi\n"
        f'exec {_sh_quote(real)} "$@"\n',
        encoding="utf-8",
    )
    _chmod_exec(shim)
    if not _present(shim):
        raise AssertionError("printenv shim was not installed")
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["KRAIT_JOBS"] = "abc"
    proc = _run_test(src, env=env, timeout=20)
    blob = proc.stdout + proc.stderr
    if not ran.is_file():
        raise AssertionError("printenv shim did not run\n" + blob)
    if proc.returncode != 2 or "invalid KRAIT_JOBS" not in blob:
        raise AssertionError(
            f"failing printenv must not treat KRAIT_JOBS=abc as unset\n{blob}"
        )
    env["KRAIT_JOBS"] = ""
    empty = _run_test(src, env=env, timeout=20)
    empty_blob = empty.stdout + empty.stderr
    if empty.returncode != 2 or "invalid KRAIT_JOBS" not in empty_blob:
        raise AssertionError(f'KRAIT_JOBS="" must still exit 2\n{empty_blob}')


def test_krait_parallel_workers_keep_valid_done_files(tmp: pathlib.Path) -> None:
    tree = tmp / "suite"
    tree.mkdir()
    for i in range(8):
        write_file(tree / f"u{i}.kr", _unit(f"t_{i}"))
    scratch = tmp / "scratch"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)
    proc = subprocess.Popen(
        [KRAIT, "test", str(tree), "--json", "--jobs", "4", LINK_FLAG, *TARGET_ARGS],
        cwd=str(ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    seen_done = 0
    deadline = time.time() + 20
    try:
        while time.time() < deadline and proc.poll() is None:
            for done in scratch.glob("**/w-*.done"):
                raw = done.read_text(encoding="utf-8")
                stripped = raw.strip()
                if stripped == "":
                    proc.kill()
                    stdout, stderr = proc.communicate()
                    raise AssertionError(
                        f"observed empty worker done file {done}\n{stdout}{stderr}"
                    )
                if not stripped.isdigit():
                    proc.kill()
                    stdout, stderr = proc.communicate()
                    raise AssertionError(
                        f"observed non-digit worker done file {done}: {raw!r}\n{stdout}{stderr}"
                    )
                seen_done += 1
            time.sleep(0.01)
        stdout, stderr = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"parallel done-file probe hung\n{stdout}{stderr}") from exc
    if proc.returncode != 0:
        raise AssertionError(stdout + stderr)
    if seen_done < 1:
        raise AssertionError("did not observe any worker .done files during the parallel run")
    if "worker done file invalid" in (stdout + stderr):
        raise AssertionError(stdout + stderr)
    if "File exists" in stderr:
        raise AssertionError("mkdir File exists noise during parallel workers\n" + stderr)


def test_krait_concurrent_invocations_have_no_mkdir_file_exists(tmp: pathlib.Path) -> None:
    trees = []
    for i in range(4):
        tree = tmp / f"suite-{i}"
        tree.mkdir()
        write_file(tree / "ok.kr", _unit(f"ok_{i}"))
        write_file(tree / "bad.kr", EXPECT_ERROR)
        trees.append(tree)
    scratch = tmp / "scratch"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)

    def one(tree: pathlib.Path) -> subprocess.CompletedProcess[str]:
        return _run_test(str(tree), "--json", "--jobs", "2", env=env, timeout=40)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, trees))
    blobs = []
    for proc in results:
        blobs.append(proc.stderr)
        if proc.returncode != 0:
            raise AssertionError(proc.stdout + proc.stderr)
        report = _json_report(proc)
        rows = report.get("tests") or []
        if any(row.get("status") != "passed" for row in rows):
            raise AssertionError(report)
        for row in rows:
            if str(row.get("id", "")).endswith("bad.kr"):
                diags = row.get("diagnostics") or []
                if not diags:
                    raise AssertionError(f"expect-error lost diagnostics: {row}")
    joined = "\n".join(blobs)
    if "File exists" in joined:
        raise AssertionError("concurrent krait test emitted mkdir File exists\n" + joined)


def test_krait_tmp_root_honors_tmpdir_without_printenv_per_unit(tmp: pathlib.Path) -> None:
    tree = tmp / "suite"
    tree.mkdir()
    for i in range(6):
        write_file(tree / f"u{i}.kr", _unit(f"t_{i}"))
    scratch = tmp / "custom-tmp"
    scratch.mkdir()
    bindir = tmp / "bin"
    bindir.mkdir()
    log = tmp / "printenv.log"
    ran = tmp / "printenv.ran"
    shim = bindir / "printenv"
    real = _real_printenv()
    shim.write_text(
        "#!/bin/sh\n"
        f"echo ran > {_sh_quote(ran)}\n"
        f"printf '%s\\n' \"$1\" >> {_sh_quote(log)}\n"
        f'exec {_sh_quote(real)} "$@"\n',
        encoding="utf-8",
    )
    _chmod_exec(shim)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)
    before = _dir_entries(scratch)
    proc = subprocess.Popen(
        [KRAIT, "test", str(tree), "--json", "--jobs", "1", LINK_FLAG, *TARGET_ARGS],
        cwd=str(ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    saw_under_tmp = False
    deadline = time.time() + 20
    try:
        while time.time() < deadline and proc.poll() is None:
            if _dir_entries(scratch) - before:
                saw_under_tmp = True
                break
            time.sleep(0.01)
        stdout, stderr = proc.communicate(timeout=30)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"tmpdir honor probe hung\n{stdout}{stderr}") from exc
    if proc.returncode != 0:
        raise AssertionError(stdout + stderr)
    if not saw_under_tmp:
        raise AssertionError("krait test did not create scratch entries under TMPDIR")
    if not ran.is_file():
        raise AssertionError("printenv shim did not run")
    tmpdir_hits = 0
    if log.is_file():
        tmpdir_hits = sum(1 for line in log.read_text(encoding="utf-8").splitlines() if line == "TMPDIR")
    if tmpdir_hits != 1:
        raise AssertionError(
            f"tmp_root must resolve TMPDIR once per invocation, saw {tmpdir_hits} printenv TMPDIR calls"
        )
    leftover = _dir_entries(scratch) - before
    if leftover:
        raise AssertionError(f"temp dir leak under TMPDIR: {sorted(leftover)}")


def test_krait_readonly_tmpdir_fails_fast(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", _unit("ro_ok"))
    readonly = tmp / "readonly-tmp"
    readonly.mkdir()
    readonly.chmod(0o555)
    env = os.environ.copy()
    env["TMPDIR"] = str(readonly)
    env.pop("KRAIT_JOBS", None)
    started = time.monotonic()
    try:
        proc = _run_test(src, env=env, timeout=8)
    finally:
        readonly.chmod(0o755)
    elapsed = time.monotonic() - started
    blob = proc.stdout + proc.stderr
    if proc.returncode == 0:
        raise AssertionError("read-only TMPDIR must fail closed\n" + blob)
    if elapsed > 1.5:
        raise AssertionError(f"read-only TMPDIR took {elapsed:.2f}s; expected a fast failure\n{blob}")
    lines = [line for line in proc.stderr.splitlines() if line.strip()]
    if len(lines) > 20:
        raise AssertionError(
            f"read-only TMPDIR emitted {len(lines)} stderr lines\n{proc.stderr}"
        )


def test_krait_temp_cleanup_uses_directory_entry_diff(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "ok.kr", _unit("clean_ok"))
    scratch = tmp / "tmpdir"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    before = _dir_entries(scratch)
    proc = _run_test(src, env=env, timeout=20)
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    after = _dir_entries(scratch)
    leaked = after - before
    if leaked:
        raise AssertionError(f"directory-entry leak after passing test: {sorted(leaked)}")
    fail_src = write_file(tmp / "bad.kr", _unit("clean_fail", "1"))
    failed = _run_test(fail_src, env=env, timeout=20)
    if failed.returncode != 1:
        raise AssertionError(failed.stdout + failed.stderr)
    leaked = _dir_entries(scratch) - before
    if leaked:
        raise AssertionError(f"directory-entry leak after failing test: {sorted(leaked)}")


def test_krait_expect_error_diagnostics_survive_parallel_and_serial(tmp: pathlib.Path) -> None:
    tree = tmp / "parallel"
    tree.mkdir()
    for i in range(4):
        write_file(
            tree / f"f{i}.kr",
            "// expect-error K0201\n"
            "fn add(a: i32, b: i32) -> i32 { a + b }\n"
            f"fn main() -> i32 {{ let s: bool = add({i}, 3); if s {{ 0 }} else {{ 1 }} }}\n",
        )
    env = os.environ.copy()
    env.pop("KRAIT_JOBS", None)
    for jobs in ("1", "4"):
        proc = _run_test(str(tree), "--json", "--jobs", jobs, env=env, timeout=40)
        if proc.returncode != 0:
            raise AssertionError(
                f"--jobs {jobs} expect-error suite failed\n{proc.stdout}{proc.stderr}"
            )
        rows = _json_report(proc).get("tests") or []
        if len(rows) != 4:
            raise AssertionError(rows)
        for row in rows:
            if row.get("status") != "passed":
                raise AssertionError(row)
            diags = row.get("diagnostics") or []
            blob = json.dumps(diags)
            if "K0201" not in blob:
                raise AssertionError(f"--jobs {jobs} missing K0201 diagnostics: {row}")
            if row.get("message") == "expected K0201, got []":
                raise AssertionError(row)


def _run_with_check_stub(tmp: pathlib.Path, stub_body: str) -> subprocess.CompletedProcess[str]:
    src = write_file(tmp / "bad.kr", EXPECT_ERROR)
    stub = tmp / "stub-check"
    stub.write_text("#!/bin/sh\n" + stub_body, encoding="utf-8")
    _chmod_exec(stub)
    if not _present(stub):
        raise AssertionError("check stub was not installed")
    scratch = tmp / "scratch"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    return subprocess.run(
        [str(stub), "test", src, "--json", LINK_FLAG, *TARGET_ARGS],
        executable=KRAIT,
        cwd=str(ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )


def _assert_empty_check_is_error(proc: subprocess.CompletedProcess[str], label: str) -> None:
    blob = proc.stdout + proc.stderr
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"{label}: expected JSON report\n{blob}") from exc
    rows = report.get("tests") or []
    if len(rows) != 1:
        raise AssertionError(report)
    row = rows[0]
    if row.get("status") != "error":
        raise AssertionError(f"{label}: empty check diagnostics must be status error: {row}")
    if row.get("diagnostics") not in ([], None):
        raise AssertionError(row)
    if row.get("message") == "expected K0201, got []":
        raise AssertionError(row)
    if proc.returncode != 1:
        raise AssertionError(f"{label}: empty diagnostics should exit 1, got {proc.returncode}\n{blob}")


def test_krait_check_empty_diagnostics_are_error(tmp: pathlib.Path) -> None:
    empty = tmp / "empty"
    empty.mkdir()
    proc = _run_with_check_stub(empty, "exit 1\n")
    _assert_empty_check_is_error(proc, "empty stdout")
    printed = tmp / "printed"
    printed.mkdir()
    proc = _run_with_check_stub(printed, "printf '%s\\n' '[]'\nexit 1\n")
    _assert_empty_check_is_error(proc, "printed []")


def test_krait_selfhost_test_helpers_have_no_python3(tmp: pathlib.Path) -> None:
    del tmp
    for path in (PAR_KR, RUN_KR, OS_KR, CASE_KR):
        text = path.read_text(encoding="utf-8")
        if "python3" in text:
            raise AssertionError(f"{path.name} must not require python3")
