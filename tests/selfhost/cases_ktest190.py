"""Round 2 krait test regressions: worker .done files and telemetry collisions.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import time

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS, write_file

SLOW_UNIT = """extern "C" {
    fn usleep(usec: u32) -> i32
        requires { true }
}
#[test]
fn slow_unit() -> i32 {
    usleep(2000000)
}
"""


def _unit(name: str) -> str:
    return f"#[test]\nfn {name}() -> i32 {{ 0 }}\n"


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


def _find_run_dir(scratch: pathlib.Path, marker: str) -> pathlib.Path | None:
    if not scratch.is_dir():
        return None
    for units in scratch.glob("krait-test-run-*/units.txt"):
        try:
            text = units.read_text(encoding="utf-8")
        except OSError:
            continue
        if marker in text:
            return units.parent
    return None


def _corrupt_worker_done(tmp: pathlib.Path, payload: str, label: str) -> None:
    tree = tmp / f"suite-{label}"
    tree.mkdir()
    write_file(tree / "a_fast.kr", _unit("fast_unit"))
    write_file(tree / "z_slow.kr", SLOW_UNIT)
    scratch = tmp / f"scratch-{label}"
    scratch.mkdir()
    env = os.environ.copy()
    env["TMPDIR"] = str(scratch)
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
    marker = str(tree)
    corrupted = False
    deadline = time.time() + 12
    try:
        while time.time() < deadline and proc.poll() is None:
            run_dir = _find_run_dir(scratch, marker)
            if run_dir is not None:
                done = run_dir / "w-0.done"
                try:
                    raw = done.read_text(encoding="utf-8")
                except OSError:
                    raw = ""
                if raw.strip().isdigit():
                    done.write_text(payload, encoding="utf-8")
                    corrupted = True
                    break
            time.sleep(0.02)
        stdout, stderr = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise AssertionError(f"{label}: krait test hung\n{stdout}{stderr}") from exc
    if not corrupted:
        raise AssertionError(
            f"{label}: did not observe a numeric w-0.done before the pool exited\n"
            f"exit={proc.returncode}\nstdout={stdout}\nstderr={stderr}"
        )
    if proc.returncode == 0:
        raise AssertionError(
            f"{label}: corrupt worker done file must fail closed\n"
            f"stdout={stdout}\nstderr={stderr}"
        )
    blob = stdout + stderr
    if '"status": "error"' not in stdout and "done" not in blob.lower():
        raise AssertionError(
            f"{label}: expected an error row or done-file diagnostic\n{blob}"
        )


def test_krait_empty_or_corrupt_worker_done_fails_closed(tmp: pathlib.Path) -> None:
    _corrupt_worker_done(tmp, "", "empty")
    _corrupt_worker_done(tmp, "   \n", "whitespace")
    _corrupt_worker_done(tmp, "nope\n", "nondigit")
    _corrupt_worker_done(tmp, "999999999999999999999\n", "overflow")


def _assert_telemetry_collision(
    proc: subprocess.CompletedProcess[str],
    victim: pathlib.Path,
    original: str,
    label: str,
) -> None:
    if proc.returncode != 2:
        raise AssertionError(
            f"{label}: telemetry collision should exit 2, got {proc.returncode}\n"
            f"{proc.stdout}{proc.stderr}"
        )
    got = victim.read_text(encoding="utf-8")
    if got != original:
        raise AssertionError(f"{label}: telemetry-out modified {victim}\n{got}")


def test_krait_telemetry_out_collides_with_discovered_unit(tmp: pathlib.Path) -> None:
    original = (
        "#[test]\n"
        "fn failing_unit() -> i32 { 1 }\n"
    )
    for jobs in ("1", "2"):
        tree = tmp / f"suite-jobs-{jobs}"
        tree.mkdir()
        victim = tree / "unit.kr"
        write_file(victim, original)
        write_file(tree / "other.kr", _unit("other_unit"))
        proc = _run_test(
            str(tree),
            "--json",
            "--jobs",
            jobs,
            "--telemetry-out",
            str(victim),
            timeout=30,
        )
        _assert_telemetry_collision(proc, victim, original, f"directory --jobs {jobs}")
        dotted = str(tree / ".." / tree.name / "unit.kr")
        proc = _run_test(
            str(tree),
            "--json",
            "--jobs",
            jobs,
            "--telemetry-out",
            dotted,
            timeout=30,
        )
        _assert_telemetry_collision(
            proc, victim, original, f"directory --jobs {jobs} dotted path"
        )
    single = tmp / "single"
    single.mkdir()
    victim = single / "unit.kr"
    write_file(victim, original)
    proc = _run_test(
        str(victim),
        "--json",
        "--telemetry-out",
        str(victim),
        timeout=20,
    )
    _assert_telemetry_collision(proc, victim, original, "single-file")
