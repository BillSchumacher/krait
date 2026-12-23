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
    flags = list(extra or [])
    # Unproved test programs keep runtime checks. --debug also selects -O0,
    # which is enough for these binaries and cheaper than the default -O1.
    if "--unproved" in flags and "--debug" not in flags and "--release" not in flags:
        flags.append("--debug")
    args = ["build", src_path, LINK_FLAG, *TARGET_ARGS, "--emit-c", str(c_path), "-o", str(bin_path)]
    if flags:
        args[2:2] = flags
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


def simd_runtime_sources() -> tuple[str, str]:
    runtime = "selfhost/rt_amd64.s"
    if TARGET_ARGS[-1:] == ["darwin-arm64"]:
        runtime = "selfhost/rt_darwin.c"
    elif TARGET_ARGS[-1:] == ["linux-arm64"]:
        runtime = "selfhost/rt_arm64.s"
    stub = (
        "typedef struct { int e[4]; } Kv_1_4;\n"
        "Kv_1_4 seed_simd(void) {\n"
        "    Kv_1_4 v;\n"
        "    v.e[0] = 7;\n"
        "    v.e[1] = 0;\n"
        "    v.e[2] = 0;\n"
        "    v.e[3] = 0;\n"
        "    return v;\n"
        "}\n"
        "int simd_lane0(Kv_1_4 v) { return v.e[0]; }\n"
    )
    return runtime, stub


def build_stub_and_run(tmp: pathlib.Path, name: str, src_path: str, stub: str) -> None:
    c_path = tmp / f"{name}.c"
    built = run_krait(
        "build",
        src_path,
        "--unproved",
        "--debug",
        "--dynamic",
        *TARGET_ARGS,
        "--emit-c",
        str(c_path),
        "-o",
        str(tmp / f"{name}-unused"),
    )
    if not c_path.is_file():
        raise AssertionError(built.stderr or built.stdout or "missing emitted C")
    runtime, _ = simd_runtime_sources()
    stub_path = tmp / f"{name}_stub.c"
    stub_path.write_text(stub, encoding="utf-8")
    rt_path = pathlib.Path(str(c_path) + ".rt.c")
    if not rt_path.is_file():
        raise AssertionError("missing emitted runtime C")
    bin_path = tmp / f"{name}-bin"
    link_cmd = [
        "clang",
        str(c_path),
        str(stub_path),
        str(rt_path),
        runtime,
        "selfhost/rt_map.c",
        "selfhost/rt_async.c",
        "-lpthread",
        "-lm",
        "-o",
        str(bin_path),
    ]
    if sys.platform.startswith("linux"):
        link_cmd[1:1] = ["-static", "-fuse-ld=lld"]
        link_cmd.insert(-2, "-ldl")
    linked = subprocess.run(
        link_cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if linked.returncode != 0:
        raise AssertionError(linked.stderr or linked.stdout)
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(
            f"{name} exited {ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"
        )


def build_simd_and_run(tmp: pathlib.Path, name: str, src_path: str) -> None:
    _, stub = simd_runtime_sources()
    build_stub_and_run(tmp, name, src_path, stub)


def build_tensor_and_run(tmp: pathlib.Path, name: str, src_path: str) -> None:
    stub = (
        "static int cells[2] = {7, 8};\n"
        "int* seed_tensor(void) { return cells; }\n"
        "int* seed_tensor_mut(void) { return cells; }\n"
        "int* seed_owned(void) { return cells; }\n"
    )
    build_stub_and_run(tmp, name, src_path, stub)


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
