"""Shared helpers for the standalone self-hosted Krait test suite.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import platform
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
KRAIT = os.environ.get("KRAIT_BIN", "/tmp/krait-selfhost-bootstrap/stage3")
LINK_FLAG = os.environ.get("KRAIT_TEST_LINK", "--static")


def _default_target_args() -> list[str]:
    env_target = os.environ.get("KRAIT_TARGET", "")
    if env_target:
        return ["--target", env_target]
    mach = platform.machine()
    if sys.platform == "darwin" and mach in ("arm64", "aarch64"):
        return ["--target", "darwin-arm64"]
    if sys.platform.startswith("linux") and mach in ("arm64", "aarch64"):
        return ["--target", "linux-arm64"]
    return []


TARGET_ARGS = _default_target_args()


def run_krait(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [KRAIT, *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def write_file(path: pathlib.Path, content: str) -> str:
    path.write_text(content, encoding="utf-8")
    return str(path)


def assert_ok(proc: subprocess.CompletedProcess[str], label: str = "") -> None:
    if proc.returncode != 0:
        raise AssertionError(
            f"{label} failed (exit {proc.returncode})\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )


def assert_err_contains(
    proc: subprocess.CompletedProcess[str], code: str, needle: str = "", label: str = ""
) -> None:
    if proc.returncode != 1:
        raise AssertionError(
            f"{label} expected exit 1, got {proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )
    if code not in proc.stderr:
        raise AssertionError(f"{label} expected {code} in stderr:\n{proc.stderr}")
    if needle and needle not in proc.stderr:
        raise AssertionError(f"{label} expected {needle!r} in stderr:\n{proc.stderr}")


def assert_rejected(proc: subprocess.CompletedProcess[str], label: str = "") -> None:
    if proc.returncode == 0:
        raise AssertionError(f"{label} expected a rejection\nstdout={proc.stdout}\nstderr={proc.stderr}")


def build_and_run(
    tmp: pathlib.Path,
    name: str,
    src_path: str,
    needles: list[str] | None = None,
    extra: list[str] | None = None,
) -> None:
    c_path = tmp / f"{name}.c"
    bin_path = tmp / f"{name}-bin"
    args = ["build", src_path, LINK_FLAG, *TARGET_ARGS, "--emit-c", str(c_path), "-o", str(bin_path)]
    if extra:
        args[2:2] = extra
    built = run_krait(*args)
    assert_ok(built, f"build {name}")
    if needles:
        csrc = c_path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in csrc:
                raise AssertionError(f"{name}: missing {needle!r} in emitted C:\n{csrc}")
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(
            f"{name}: binary exited {ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"
        )


def compile_ir_and_run(ll_path: pathlib.Path, bin_path: pathlib.Path, label: str) -> subprocess.CompletedProcess[str]:
    cc = subprocess.run(
        ["clang", "-x", "ir", str(ll_path), "-o", str(bin_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if cc.returncode != 0:
        raise AssertionError(f"clang rejected {label} IR:\n{cc.stderr}")
    return subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
