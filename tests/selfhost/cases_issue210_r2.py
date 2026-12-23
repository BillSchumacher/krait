"""Issue #210 R2: keep-artifacts, case.bin signals, and pool trap races.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import random
import signal
import subprocess
import time

from cases_issue210 import UNIT_HANG, _sh_quote, _unit
from cases_issue210_pool import (
    _available_shells,
    _capture_pool_helper,
    _pool_pid,
    _ps_rows,
    _write_stub_krait,
)
from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS, write_file


def _case_bin_pids(marker: str) -> list[int]:
    found: list[int] = []
    for pid, _ppid, command in _ps_rows():
        exe = command.split()[0] if command.split() else ""
        if (exe.endswith("/case.bin") or exe == "case.bin") and marker in command:
            found.append(pid)
    return found


def _kill_pids(pids: list[int]) -> None:
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _kept_case_bins(scratch: pathlib.Path) -> list[pathlib.Path]:
    return sorted(path for path in scratch.glob("**/case.bin") if path.is_file())


def test_krait_parallel_keep_artifacts_retains_case_bins(tmp: pathlib.Path) -> None:
    tree = tmp / "suite"
    tree.mkdir()
    write_file(tree / "u0.kr", _unit("keep0"))
    write_file(tree / "u1.kr", _unit("keep1"))
    for jobs in ("1", "2"):
        scratch = tmp / f"keep-{jobs}"
        scratch.mkdir()
        env = os.environ.copy()
        env["TMPDIR"] = str(scratch)
        env.pop("KRAIT_JOBS", None)
        proc = subprocess.run(
            [
                KRAIT,
                "test",
                str(tree),
                "--json",
                "--jobs",
                jobs,
                "--keep-artifacts",
                LINK_FLAG,
                *TARGET_ARGS,
            ],
            cwd=str(ROOT),
            env=env,
            text=True,
            capture_output=True,
            check=False,
            timeout=40,
        )
        blob = proc.stdout + proc.stderr
        if proc.returncode != 0:
            raise AssertionError(f"--jobs {jobs} --keep-artifacts failed\n{blob}")
        bins = _kept_case_bins(scratch)
        if len(bins) != 2:
            raise AssertionError(
                f"--jobs {jobs} --keep-artifacts kept {len(bins)} case.bin files, expected 2\n{blob}"
            )


def _start_hang_pool(
    tmp: pathlib.Path,
    label: str,
    shell: str | None,
    helper: pathlib.Path | None,
) -> tuple[subprocess.Popen[str], pathlib.Path, pathlib.Path]:
    tree = tmp / f"hang-{label}"
    tree.mkdir()
    write_file(tree / "hang0.kr", UNIT_HANG)
    write_file(tree / "hang1.kr", UNIT_HANG)
    scratch = tmp / f"hang-scratch-{label}"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)
    if shell is None or helper is None:
        proc = subprocess.Popen(
            [
                KRAIT,
                "test",
                str(tree),
                "--json",
                "--jobs",
                "2",
                "--timeout-ms",
                "5000",
                LINK_FLAG,
                *TARGET_ARGS,
            ],
            cwd=str(ROOT),
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        return proc, tree, scratch
    units = tmp / f"units-{label}.txt"
    units.write_text(f"{tree / 'hang0.kr'}\n{tree / 'hang1.kr'}\n", encoding="utf-8")
    proc = subprocess.Popen(
        [
            shell,
            str(helper),
            "2",
            "0",
            str(units),
            str(scratch),
            KRAIT,
            "--json",
            "--timeout-ms",
            "5000",
            LINK_FLAG,
            *TARGET_ARGS,
        ],
        cwd=str(ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    return proc, tree, scratch


def _wait_case_bins(proc: subprocess.Popen[str], marker: str, timeout: float) -> list[int]:
    deadline = time.time() + timeout
    while time.time() < deadline and proc.poll() is None:
        found = _case_bin_pids(marker)
        if len(found) >= 2:
            return found
        time.sleep(0.02)
    return _case_bin_pids(marker)


def _signal_hang_pool(
    tmp: pathlib.Path,
    label: str,
    how: str,
    shell: str | None = None,
    helper: pathlib.Path | None = None,
) -> None:
    proc, tree, scratch = _start_hang_pool(tmp, label, shell, helper)
    marker = str(tmp)
    bins: list[int] = []
    try:
        bins = _wait_case_bins(proc, marker, 25)
        if len(bins) < 2:
            stdout, stderr = proc.communicate(timeout=5)
            raise AssertionError(
                f"{label} did not start both case.bin processes\n{stdout}{stderr}"
            )
        if how == "group-int":
            os.killpg(proc.pid, signal.SIGINT)
        else:
            pool = proc.pid if helper is not None else _pool_pid(proc.pid)
            if pool is None:
                raise AssertionError(f"{label} did not find the pool helper")
            os.kill(pool, signal.SIGTERM if how == "pool-term" else signal.SIGINT)
        try:
            stdout, stderr = proc.communicate(timeout=8)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            stdout, stderr = proc.communicate()
            raise AssertionError(f"{label} hung after {how}\n{stdout}{stderr}") from exc
        time.sleep(0.2)
        alive = []
        for pid in bins:
            try:
                os.kill(pid, 0)
                alive.append(pid)
            except OSError:
                pass
        leftover = _case_bin_pids(marker)
        if alive or leftover:
            raise AssertionError(
                f"{label} {how} left case.bin processes {sorted(set(alive + leftover))}\n"
                f"{stdout}{stderr}"
            )
        del tree, scratch
    finally:
        _kill_pids(bins)
        _kill_pids(_case_bin_pids(marker))
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.communicate()


def test_krait_pool_signal_reaps_case_bin(tmp: pathlib.Path) -> None:
    for how in ("pool-term", "pool-int", "group-int"):
        _signal_hang_pool(tmp, f"real-{how}", how)
    helper = _capture_pool_helper(tmp)
    for shell in _available_shells():
        name = pathlib.Path(shell).name
        for how in ("pool-term", "pool-int", "group-int"):
            _signal_hang_pool(tmp, f"{name}-{how}", how, shell, helper)


def test_krait_parallel_timeout_still_reaps_case_bin(tmp: pathlib.Path) -> None:
    tree = tmp / "timeout-suite"
    tree.mkdir()
    write_file(tree / "hang0.kr", UNIT_HANG)
    write_file(tree / "hang1.kr", UNIT_HANG)
    scratch = tmp / "timeout-scratch"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
    env.pop("KRAIT_JOBS", None)
    proc = subprocess.run(
        [
            KRAIT,
            "test",
            str(tree),
            "--json",
            "--jobs",
            "2",
            "--timeout-ms",
            "800",
            LINK_FLAG,
            *TARGET_ARGS,
        ],
        cwd=str(ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )
    leftover = _case_bin_pids(str(tmp))
    if leftover:
        _kill_pids(leftover)
        raise AssertionError(f"timeout left case.bin processes {leftover}\n{proc.stderr}")
    if proc.returncode == 0:
        raise AssertionError("hanging parallel tests must not exit 0\n" + proc.stdout)


def _early_term_survivors(shell: str, helper: pathlib.Path, tmp: pathlib.Path, attempt: int) -> list[str]:
    work = tmp / f"early-{pathlib.Path(shell).name}-{attempt}"
    work.mkdir()
    stub = work / "stub-krait"
    child_log = work / "children.pids"
    _write_stub_krait(
        stub,
        f"echo $$ >> {_sh_quote(child_log)}\n"
        "exec sleep 20\n",
    )
    units = work / "units.txt"
    write_file(work / "u0.kr", _unit("e0"))
    write_file(work / "u1.kr", _unit("e1"))
    units.write_text(f"{work / 'u0.kr'}\n{work / 'u1.kr'}\n", encoding="utf-8")
    proc = subprocess.Popen(
        [shell, str(helper), "2", "0", str(units), str(work), str(stub)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    # TERM during the first few milliseconds can land before the worker records $!.
    time.sleep(random.random() * 0.02)
    try:
        os.kill(proc.pid, signal.SIGTERM)
    except OSError:
        pass
    try:
        proc.communicate(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
    survivors: list[str] = []
    if child_log.is_file():
        for raw in child_log.read_text(encoding="utf-8").split():
            if not raw.isdigit():
                continue
            try:
                os.kill(int(raw), 0)
                survivors.append(raw)
            except OSError:
                pass
    for raw in survivors:
        try:
            os.kill(int(raw), signal.SIGKILL)
        except OSError:
            pass
    return survivors


def test_krait_pool_early_term_does_not_orphan_workers(tmp: pathlib.Path) -> None:
    helper = _capture_pool_helper(tmp)
    for shell in _available_shells():
        orphans = 0
        for attempt in range(150):
            survivors = _early_term_survivors(shell, helper, tmp, attempt)
            orphans += len(survivors)
        if orphans:
            raise AssertionError(
                f"{shell} early TERM left {orphans} stub workers across 150 attempts"
            )


def test_krait_pool_helper_records_pids_before_publish(tmp: pathlib.Path) -> None:
    helper = _capture_pool_helper(tmp)
    text = helper.read_text(encoding="utf-8")
    spawn = text.find(") &")
    record = text.find("wp=$!")
    publish = text.find('publish "$out/w-$i.pid"')
    if spawn < 0 or record < 0 or publish < 0:
        raise AssertionError("pool helper must background a worker, record $!, and publish its pid")
    if not (spawn < record < publish):
        raise AssertionError("pool helper must record $! in $pids before publishing w-$i.pid")
    if "for cpid in $pids" not in text:
        raise AssertionError("cleanup must scan $pids so a worker published before the index advances is killed")
    wait_at = text.rfind("\nwait\n")
    trap_at = text.find("trap - EXIT INT TERM")
    if wait_at < 0 or trap_at < 0 or trap_at < wait_at:
        raise AssertionError("pool_tail must clear EXIT INT TERM immediately after wait")
    between = text[wait_at:trap_at]
    if "cleanup_workers" in between or "kill " in between:
        raise AssertionError("pool_tail must clear traps before any later cleanup")
