"""Issue #210 follow-up: pool cleanup, fail-fast, signals, and done backfill.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import signal
import subprocess
import time
import unittest.mock

from cases_issue210 import (
    UNIT_HANG,
    _chmod_exec,
    _dir_entries,
    _json_report,
    _present,
    _sh_quote,
    _unit,
)
from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS, write_file

SHELLS = ("/bin/dash", "/bin/bash")


def _kill_bin() -> str:
    for cand in ("/bin/kill", "/usr/bin/kill"):
        path = pathlib.Path(cand)
        if _present(path):
            return cand
    raise AssertionError("kill binary is required to shadow the shell builtin")


def _available_shells() -> list[str]:
    found = [shell for shell in SHELLS if _present(pathlib.Path(shell))]
    if not found:
        raise AssertionError("need dash or bash to run the pool helper")
    return found


def _ps_rows() -> list[tuple[int, int, str]]:
    proc = subprocess.run(
        ["ps", "-eo", "pid=,ppid=,command="],
        text=True,
        capture_output=True,
        check=False,
        timeout=5,
    )
    if proc.returncode != 0:
        raise AssertionError(f"ps failed: {proc.stderr}")
    rows: list[tuple[int, int, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        rows.append((int(parts[0]), int(parts[1]), parts[2]))
    return rows


_CACHED_POOL_HELPER: bytes | None = None


def _capture_pool_helper(tmp: pathlib.Path, *, _force_fresh: bool = False) -> pathlib.Path:
    global _CACHED_POOL_HELPER
    helper_copy = tmp / "krait-pool.sh"
    if not _force_fresh and _CACHED_POOL_HELPER is not None:
        helper_copy.write_bytes(_CACHED_POOL_HELPER)
        return helper_copy

    tree = tmp / "capture-suite"
    tree.mkdir()
    write_file(tree / "slow.kr", UNIT_HANG)
    write_file(tree / "ok.kr", _unit("cap_ok"))
    scratch = tmp / "capture-scratch"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)
    proc = subprocess.Popen(
        [KRAIT, "test", str(tree), "--json", "--jobs", "2", "--timeout-ms", "10000", LINK_FLAG, *TARGET_ARGS],
        cwd=str(ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.time() + 15
    try:
        while time.time() < deadline:
            found = list(scratch.glob("**/krait-pool.sh"))
            if found:
                try:
                    data = found[0].read_bytes()
                    if data:
                        helper_copy.write_bytes(data)
                        _CACHED_POOL_HELPER = data
                        proc.terminate()
                        break
                except OSError:
                    pass
            if proc.poll() is not None:
                break
            time.sleep(0.005)
        stdout, stderr = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"pool helper capture hung\n{stdout}{stderr}") from exc
    if not helper_copy.is_file() or helper_copy.stat().st_size == 0:
        raise AssertionError(f"did not capture krait-pool.sh\n{stdout}{stderr}")
    return helper_copy


def _write_stub_krait(path: pathlib.Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    _chmod_exec(path)


def _shadow_kill(helper: pathlib.Path, log: pathlib.Path) -> pathlib.Path:
    shadowed = helper.with_name(helper.name + ".shadow")
    text = helper.read_text(encoding="utf-8")
    if not text.startswith("#!/bin/sh\n"):
        raise AssertionError("captured pool helper is missing the POSIX shebang")
    wrapper = (
        "#!/bin/sh\n"
        "kill() {\n"
        f"  printf '%s\\n' \"$*\" >> {_sh_quote(log)}\n"
        f"  {_sh_quote(_kill_bin())} \"$@\"\n"
        "}\n"
    )
    shadowed.write_text(wrapper + text[len("#!/bin/sh\n") :], encoding="utf-8")
    _chmod_exec(shadowed)
    return shadowed


def _run_helper(
    shell: str,
    helper: pathlib.Path,
    jobs: int,
    fail_fast: int,
    units: pathlib.Path,
    out: pathlib.Path,
    krait: pathlib.Path,
    timeout: float = 15,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [shell, str(helper), str(jobs), str(fail_fast), str(units), str(out), str(krait)],
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )


def _shadow_kill_live_done_pid(helper: pathlib.Path, log: pathlib.Path, flag: pathlib.Path) -> pathlib.Path:
    shadowed = helper.with_name(helper.name + ".done-shadow")
    text = helper.read_text(encoding="utf-8")
    if not text.startswith("#!/bin/sh\n"):
        raise AssertionError("captured pool helper is missing the POSIX shebang")
    wrapper = (
        "#!/bin/sh\n"
        "kill() {\n"
        f"  printf '%s\\n' \"$*\" >> {_sh_quote(log)}\n"
        f"  if [ -f {_sh_quote(flag)} ] && [ \"$1\" = \"-0\" ]; then\n"
        f"    donepid=\n"
        f"    IFS= read -r donepid < {_sh_quote(flag)} || donepid=\n"
        "    if [ -n \"$donepid\" ] && [ \"$2\" = \"$donepid\" ]; then return 0; fi\n"
        "  fi\n"
        f"  {_sh_quote(_kill_bin())} \"$@\"\n"
        "}\n"
    )
    shadowed.write_text(wrapper + text[len("#!/bin/sh\n") :], encoding="utf-8")
    _chmod_exec(shadowed)
    return shadowed


def _error_exit_signals_done_pid(shell: str, helper: pathlib.Path, tmp: pathlib.Path) -> None:
    work = tmp / f"done-exit-{pathlib.Path(shell).name}"
    work.mkdir()
    stub = work / "stub-krait"
    flag = work / "first.started"
    _write_stub_krait(
        stub,
        f"if [ -f {_sh_quote(flag)} ]; then exec sleep 20; fi\n"
        f"echo 1 > {_sh_quote(flag)}\n"
        "exit 0\n",
    )
    units = work / "units.txt"
    write_file(work / "u0.kr", _unit("done0"))
    write_file(work / "u1.kr", _unit("done1"))
    units.write_text(f"{work / 'u0.kr'}\n{work / 'u1.kr'}\n", encoding="utf-8")
    log = work / "kill.log"
    live = work / "done.pid"
    shadowed = _shadow_kill_live_done_pid(helper, log, live)
    proc = subprocess.Popen(
        [shell, str(shadowed), "1", "0", str(units), str(work), str(stub)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        deadline = time.time() + 5
        while time.time() < deadline and proc.poll() is None and not (work / "w-0.done").is_file():
            time.sleep(0.02)
        pid_file = work / "w-0.pid"
        if not (work / "w-0.done").is_file() or not pid_file.is_file():
            raise AssertionError(f"{shell} did not finish the first worker before the error exit")
        done_pid = pid_file.read_text(encoding="utf-8").strip()
        if not done_pid.isdigit():
            raise AssertionError(f"{shell} published a non-digit worker pid: {done_pid!r}")
        # The completed worker is gone; treat its pid as live so a cleanup that
        # still walks $pids will signal a recycled pid.
        live.write_text(done_pid + "\n", encoding="utf-8")
        os.kill(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired as exc:
            raise AssertionError(f"{shell} error-exit cleanup hung") from exc
        lines = []
        if log.is_file():
            lines = [line.strip() for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
        bad = [
            line
            for line in lines
            if line == done_pid or (line.endswith(" " + done_pid) and not line.startswith("-0 "))
        ]
        if bad:
            raise AssertionError(
                f"{shell} error exit signaled completed worker pid {done_pid}: {bad}"
            )
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.wait(timeout=3)


def test_krait_pool_error_exit_skips_completed_worker_pid(tmp: pathlib.Path) -> None:
    helper = _capture_pool_helper(tmp)
    for shell in _available_shells():
        _error_exit_signals_done_pid(shell, helper, tmp)


def test_krait_pool_normal_exit_only_kill_zero(tmp: pathlib.Path) -> None:
    helper = _capture_pool_helper(tmp)
    stub = tmp / "stub-krait"
    _write_stub_krait(stub, "sleep 0.15\nexit 0\n")
    for shell in _available_shells():
        work = tmp / f"kill0-{pathlib.Path(shell).name}"
        work.mkdir()
        units = work / "units.txt"
        units.write_text(f"{work / 'u0.kr'}\n{work / 'u1.kr'}\n", encoding="utf-8")
        write_file(work / "u0.kr", _unit("k0"))
        write_file(work / "u1.kr", _unit("k1"))
        log = work / "kill.log"
        shadowed = _shadow_kill(helper, log)
        proc = _run_helper(shell, shadowed, 1, 0, units, work, stub, timeout=10)
        blob = proc.stdout + proc.stderr
        if proc.returncode != 0:
            raise AssertionError(f"{shell} pool helper failed\n{blob}")
        if not log.is_file():
            raise AssertionError(f"{shell} kill shadow did not run")
        lines = [line.strip() for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not lines:
            raise AssertionError(f"{shell} recorded no kill calls")
        bad = [line for line in lines if not line.startswith("-0 ")]
        if bad:
            raise AssertionError(
                f"{shell} normal pool exit signaled workers besides kill -0: {bad}"
            )


def _fail_fast_dead_worker(shell: str, helper: pathlib.Path, tmp: pathlib.Path) -> None:
    work = tmp / f"ff-{pathlib.Path(shell).name}"
    work.mkdir()
    stub = work / "stub-krait"
    _write_stub_krait(stub, "sleep 20\nexit 0\n")
    units = work / "units.txt"
    names = []
    for i in range(4):
        unit = work / f"u{i}.kr"
        write_file(unit, _unit(f"ff_{i}"))
        names.append(str(unit))
    units.write_text("\n".join(names) + "\n", encoding="utf-8")
    proc = subprocess.Popen(
        [shell, str(helper), "1", "1", str(units), str(work), str(stub)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    pid_file = work / "w-0.pid"
    deadline = time.time() + 5
    worker_pid = ""
    try:
        while time.time() < deadline and proc.poll() is None:
            if pid_file.is_file():
                worker_pid = pid_file.read_text(encoding="utf-8").strip()
                if worker_pid.isdigit():
                    os.kill(int(worker_pid), signal.SIGKILL)
                    break
            time.sleep(0.01)
        stdout, stderr = proc.communicate(timeout=10)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"{shell} fail-fast dead-worker probe hung\n{stdout}{stderr}") from exc
    if not worker_pid.isdigit():
        raise AssertionError(f"{shell} did not publish w-0.pid\n{stdout}{stderr}")
    launched = [path.name for path in work.glob("w-*.json")]
    skipped = [path.name for path in work.glob("w-*.skip")]
    if len(launched) >= 4:
        raise AssertionError(
            f"{shell} fail-fast launched remaining units after worker 0 died: {launched}"
        )
    if len(skipped) < 3:
        raise AssertionError(
            f"{shell} fail-fast skipped {skipped}; launched {launched}\n{stdout}{stderr}"
        )


def test_krait_fail_fast_skips_after_worker_dies_without_done(tmp: pathlib.Path) -> None:
    helper = _capture_pool_helper(tmp)
    for shell in _available_shells():
        _fail_fast_dead_worker(shell, helper, tmp)

    tree = tmp / "real-suite"
    tree.mkdir()
    write_file(tree / "a_hang.kr", UNIT_HANG)
    for name in ("b", "c", "d"):
        write_file(tree / f"{name}.kr", _unit(f"real_{name}"))
    scratch = tmp / "real-scratch"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)
    proc = subprocess.Popen(
        [
            KRAIT,
            "test",
            str(tree),
            "--json",
            "--jobs",
            "2",
            "--fail-fast",
            "--timeout-ms",
            "8000",
            LINK_FLAG,
            *TARGET_ARGS,
        ],
        cwd=str(ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    worker_pid = ""
    deadline = time.time() + 10
    try:
        while time.time() < deadline and proc.poll() is None:
            found = list(scratch.glob("**/w-0.pid"))
            if found:
                worker_pid = found[0].read_text(encoding="utf-8").strip()
                if worker_pid.isdigit():
                    os.kill(int(worker_pid), signal.SIGKILL)
                    break
            time.sleep(0.01)
        stdout, stderr = proc.communicate(timeout=15)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"real fail-fast dead-worker probe hung\n{stdout}{stderr}") from exc
    if not worker_pid.isdigit():
        raise AssertionError(f"real run did not publish w-0.pid\n{stdout}{stderr}")
    report = _json_report(subprocess.CompletedProcess(proc.args, proc.returncode or 1, stdout, stderr))
    ids = [str(row.get("id", "")) for row in (report.get("tests") or [])]
    launched_rest = [item for item in ids if any(name in item for name in ("c.kr", "d.kr"))]
    if launched_rest:
        raise AssertionError(f"fail-fast launched remaining units after kill -9: {ids}\n{stderr}")


def _descendants(root: int) -> list[tuple[int, str]]:
    rows = _ps_rows()
    kids: dict[int, list[tuple[int, str]]] = {}
    for pid, ppid, command in rows:
        kids.setdefault(ppid, []).append((pid, command))
    found: list[tuple[int, str]] = []
    stack = [root]
    while stack:
        current = stack.pop()
        for pid, command in kids.get(current, []):
            found.append((pid, command))
            stack.append(pid)
    return found


def _pool_pid(parent: int) -> int | None:
    for pid, command in _descendants(parent):
        if "krait-pool.sh" in command and " -c " not in command:
            return pid
    return None


def _matching_workers(marker: str, parent: int) -> list[int]:
    found: list[int] = []
    for pid, command in _descendants(parent):
        if marker in command and "krait" in command and " test " in f" {command} ":
            found.append(pid)
    return found


def _case_bin_pids(marker: str) -> list[int]:
    found: list[int] = []
    for pid, _ppid, command in _ps_rows():
        exe = command.split()[0] if command.split() else ""
        if (exe.endswith("/case.bin") or exe == "case.bin") and marker in command:
            found.append(pid)
    return found


def _signal_pool(sig: signal.Signals, tmp: pathlib.Path) -> None:
    tree = tmp / f"sig-{sig.name}"
    tree.mkdir()
    write_file(tree / "hang0.kr", UNIT_HANG)
    write_file(tree / "hang1.kr", UNIT_HANG)
    scratch = tmp / f"sig-scratch-{sig.name}"
    scratch.mkdir()
    before = _dir_entries(scratch)
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)
    started = time.time()
    proc = subprocess.Popen(
        [
            KRAIT,
            "test",
            str(tree),
            "--json",
            "--jobs",
            "2",
            "--timeout-ms",
            "8000",
            LINK_FLAG,
            *TARGET_ARGS,
        ],
        cwd=str(ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    pool = None
    signaled_at = 0.0
    deadline = time.time() + 20
    try:
        while time.time() < deadline and proc.poll() is None:
            pool = _pool_pid(proc.pid)
            workers = _matching_workers(str(tree), proc.pid)
            bins = _case_bin_pids(str(tmp))
            if pool is not None and len(workers) >= 2 and len(bins) >= 2:
                os.kill(pool, sig)
                signaled_at = time.time()
                break
            time.sleep(0.02)
        stdout, stderr = proc.communicate(timeout=12)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"{sig.name} pool signal probe hung\n{stdout}{stderr}") from exc
    finished = time.time()
    if signaled_at == 0.0:
        raise AssertionError(f"did not signal pool helper for {sig.name}\n{stdout}{stderr}")
    if finished - signaled_at > 3:
        raise AssertionError(
            f"{sig.name} did not stop workers promptly ({finished - signaled_at:.2f}s)\n{stdout}{stderr}"
        )
    del started
    leftover_workers = []
    for pid, _ppid, command in _ps_rows():
        if str(tree) in command and "krait" in command and " test " in f" {command} ":
            leftover_workers.append(pid)
    leftover_bins = _case_bin_pids(str(tmp))
    if leftover_workers or leftover_bins:
        for pid in leftover_workers + leftover_bins:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        raise AssertionError(
            f"{sig.name} left workers {leftover_workers} case.bin {leftover_bins}\n{stdout}{stderr}"
        )
    leftover = _dir_entries(scratch) - before
    if leftover:
        raise AssertionError(f"{sig.name} left TMPDIR entries {sorted(leftover)}\n{stdout}{stderr}")
    if pool is None:
        raise AssertionError(f"did not find pool helper for {sig.name}\n{stdout}{stderr}")


def test_krait_pool_int_term_reaps_children_and_scratch(tmp: pathlib.Path) -> None:
    _signal_pool(signal.SIGINT, tmp)
    _signal_pool(signal.SIGTERM, tmp)


def _helper_signal_survivors(
    shell: str,
    helper: pathlib.Path,
    sig: signal.Signals,
    tmp: pathlib.Path,
    attempt: int = 0,
) -> None:
    work = tmp / f"hsig-{pathlib.Path(shell).name}-{sig.name}-{attempt}"
    work.mkdir()
    stub = work / "stub-krait"
    child_log = work / "children.pids"
    _write_stub_krait(
        stub,
        f"echo $$ >> {_sh_quote(child_log)}\n"
        "exec sleep 20\n",
    )
    units = work / "units.txt"
    write_file(work / "u0.kr", _unit("s0"))
    write_file(work / "u1.kr", _unit("s1"))
    units.write_text(f"{work / 'u0.kr'}\n{work / 'u1.kr'}\n", encoding="utf-8")
    proc = subprocess.Popen(
        [shell, str(helper), "2", "0", str(units), str(work), str(stub)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.time() + 5
    try:
        while time.time() < deadline and proc.poll() is None:
            if child_log.is_file() and len(child_log.read_text(encoding="utf-8").split()) >= 2:
                os.kill(proc.pid, sig)
                break
            time.sleep(0.02)
        stdout, stderr = proc.communicate(timeout=8)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        for pid_path in work.glob("w-*.pid"):
            raw = pid_path.read_text(encoding="utf-8").strip()
            if raw.isdigit():
                try:
                    os.kill(int(raw), signal.SIGKILL)
                except OSError:
                    pass
        raise AssertionError(f"{shell} {sig.name} helper hung\n{stdout}{stderr}") from exc
    survivors = []
    if child_log.is_file():
        for raw in child_log.read_text(encoding="utf-8").split():
            if not raw.isdigit():
                continue
            try:
                os.kill(int(raw), 0)
                survivors.append(raw)
            except OSError:
                pass
    if survivors:
        for raw in survivors:
            try:
                os.kill(int(raw), signal.SIGKILL)
            except OSError:
                pass
        raise AssertionError(f"{shell} {sig.name} left stub workers {survivors}\n{stdout}{stderr}")


def test_krait_pool_helper_int_term_under_dash_and_bash(tmp: pathlib.Path) -> None:
    helper = _capture_pool_helper(tmp)
    # Repeat so a publish-before-index race cannot hide behind one lucky schedule.
    for attempt in range(8):
        for shell in _available_shells():
            _helper_signal_survivors(shell, helper, signal.SIGINT, tmp, attempt)
            _helper_signal_survivors(shell, helper, signal.SIGTERM, tmp, attempt)


def test_krait_pool_tail_backfills_missing_done(tmp: pathlib.Path) -> None:
    helper = _capture_pool_helper(tmp)
    for shell in _available_shells():
        work = tmp / f"backfill-{pathlib.Path(shell).name}"
        work.mkdir()
        stub = work / "stub-krait"
        _write_stub_krait(stub, "sleep 20\nexit 0\n")
        units = work / "units.txt"
        write_file(work / "u0.kr", _unit("bf0"))
        write_file(work / "u1.kr", _unit("bf1"))
        units.write_text(f"{work / 'u0.kr'}\n{work / 'u1.kr'}\n", encoding="utf-8")
        proc = subprocess.Popen(
            [shell, str(helper), "1", "0", str(units), str(work), str(stub)],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        pid_file = work / "w-0.pid"
        worker_pid = ""
        deadline = time.time() + 5
        try:
            while time.time() < deadline and proc.poll() is None:
                if pid_file.is_file():
                    worker_pid = pid_file.read_text(encoding="utf-8").strip()
                    if worker_pid.isdigit():
                        os.kill(int(worker_pid), signal.SIGKILL)
                        break
                time.sleep(0.01)
            stdout, stderr = proc.communicate(timeout=25)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            stdout, stderr = proc.communicate()
            raise AssertionError(f"{shell} backfill probe hung\n{stdout}{stderr}") from exc
        done = work / "w-0.done"
        if not done.is_file():
            raise AssertionError(f"{shell} pool_tail did not backfill missing w-0.done\n{stdout}{stderr}")
        raw = done.read_text(encoding="utf-8").strip()
        if not raw.isdigit():
            raise AssertionError(f"{shell} backfilled done file is not digits: {raw!r}")


def test_krait_pool_capture_helper_tolerates_poll_delay(tmp: pathlib.Path) -> None:
    """Capture must not fail if the initial poll is delayed past 800ms under load."""
    orig_glob = pathlib.Path.glob

    def sleep_then_glob(self: pathlib.Path, pat: str) -> list[pathlib.Path]:
        if not hasattr(sleep_then_glob, "done") and "capture-scratch" in str(self):
            sleep_then_glob.done = True
            time.sleep(2.0)
        return orig_glob(self, pat)

    with unittest.mock.patch.object(pathlib.Path, "glob", sleep_then_glob):
        captured = _capture_pool_helper(tmp, _force_fresh=True)
        if not captured.is_file() or captured.stat().st_size == 0:
            raise AssertionError("delayed capture failed to capture krait-pool.sh")

