"""Release-mode runtime benchmark harness tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import inspect
import json
import os
import pathlib
import subprocess
import sys

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS

SCRIPT = ROOT / "scripts" / "bench-runtime.py"
AUDIT = ROOT / "docs" / "audits" / "runtime-audit.md"
EXAMPLE = ROOT / "examples" / "runtime_buf.kr"


def example_link_flag() -> str:
    if os.environ.get("KRAIT_TEST_LINK"):
        return LINK_FLAG
    if sys.platform == "darwin":
        return "--dynamic"
    return LINK_FLAG


def _run_bench(tmp: pathlib.Path, extra: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["KRAIT_BIN"] = KRAIT
    cmd = [sys.executable, str(SCRIPT), "--quick", "--json", "--out-dir", str(tmp)]
    if extra:
        cmd.extend(extra)
    return subprocess.run(
        cmd,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )


def test_bench_script_help(tmp: pathlib.Path) -> None:
    _ = tmp
    if not SCRIPT.is_file():
        raise AssertionError(f"missing benchmark harness {SCRIPT}")
    ran = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    text = ran.stdout + ran.stderr
    for needle in ["wall", "maxrss", "binary", "release"]:
        if needle not in text.lower():
            raise AssertionError(f"--help should mention {needle}:\n{text}")


def test_bench_quick_json_metrics(tmp: pathlib.Path) -> None:
    ran = _run_bench(tmp)
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    data = json.loads(ran.stdout)
    if data.get("mode") != "release":
        raise AssertionError(f"expected release mode, got {data.get('mode')}")
    rows = data.get("results")
    if not isinstance(rows, list) or not rows:
        raise AssertionError(f"missing results: {data}")
    krait_rows = [row for row in rows if row.get("runtime") == "krait"]
    if not krait_rows:
        raise AssertionError("expected at least one krait result")
    for row in krait_rows:
        for key in ("kernel", "wall_ms", "maxrss_kb", "binary_bytes"):
            if key not in row:
                raise AssertionError(f"krait row missing {key}: {row}")
        if row["wall_ms"] <= 0 or row["maxrss_kb"] <= 0 or row["binary_bytes"] <= 0:
            raise AssertionError(f"krait metrics must be positive: {row}")


def test_bench_skips_missing_baselines(tmp: pathlib.Path) -> None:
    env = os.environ.copy()
    env["KRAIT_BIN"] = KRAIT
    env["KRAIT_BENCH_FORCE_SKIP_RUST"] = "1"
    env["KRAIT_BENCH_FORCE_SKIP_TORCH"] = "1"
    ran = subprocess.run(
        [sys.executable, str(SCRIPT), "--quick", "--json", "--out-dir", str(tmp)],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    data = json.loads(ran.stdout)
    skipped = {item["runtime"]: item["reason"] for item in data.get("skipped", [])}
    if "rust-llvm" not in skipped:
        raise AssertionError(f"missing rustc should skip rust-llvm: {data}")
    if "pytorch" not in skipped:
        raise AssertionError(f"forced skip should skip pytorch: {data}")
    if "skip" not in skipped["rust-llvm"].lower() and "not found" not in skipped["rust-llvm"].lower():
        raise AssertionError(skipped["rust-llvm"])
    combined = (ran.stderr + json.dumps(data)).lower()
    if "skip" not in combined:
        raise AssertionError("skip path should print a clear skip message")


def test_bench_skips_unusable_rustc_shim(tmp: pathlib.Path) -> None:
    fake_bin = tmp / "fake-bin"
    fake_bin.mkdir()
    rustc = fake_bin / "rustc"
    rustc.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    rustc.chmod(0o755)
    env = os.environ.copy()
    env["KRAIT_BIN"] = KRAIT
    env.pop("KRAIT_BENCH_FORCE_SKIP_RUST", None)
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    ran = subprocess.run(
        [sys.executable, str(SCRIPT), "--quick", "--json", "--out-dir", str(tmp / "out")],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    data = json.loads(ran.stdout)
    skipped = {item["runtime"]: item["reason"] for item in data.get("skipped", [])}
    if "rust-llvm" not in skipped:
        raise AssertionError(f"unusable rustc shim should skip rust-llvm: {data}")
    reason = skipped["rust-llvm"].lower()
    if "skip" not in reason and "rustc" not in reason:
        raise AssertionError(skipped["rust-llvm"])
    if any(row.get("runtime") == "rust-llvm" for row in data.get("results", [])):
        raise AssertionError(f"unusable rustc should not produce rust-llvm rows: {data}")


def test_runtime_audit_report_and_example(tmp: pathlib.Path) -> None:
    _ = tmp
    if not AUDIT.is_file():
        raise AssertionError(f"missing audit report {AUDIT}")
    text = AUDIT.read_text(encoding="utf-8")
    for needle in [
        "selfhost/runtime.kr",
        "rt_amd64.s",
        "rt_arm64.s",
        "rt_map.c",
        "python/krait_runtime",
        "wall_ms",
        "maxrss_kb",
        "binary_bytes",
        "Phase 2",
        "native SIMD",
        "allocator",
        "C11 atomics",
        "runtime.kr:137",
        "kernel script size",
    ]:
        if needle not in text:
            raise AssertionError(f"audit report missing {needle!r}")
    if not EXAMPLE.is_file():
        raise AssertionError(f"missing runtime example {EXAMPLE}")
    src = EXAMPLE.read_text(encoding="utf-8")
    if "buf_new" not in src or "buf_push" not in src:
        raise AssertionError("runtime example should use Buf")
    checked = subprocess.run(
        [KRAIT, "check", str(EXAMPLE)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if checked.returncode != 0:
        raise AssertionError(checked.stderr or checked.stdout)
    built = tmp / "runtime_buf"
    build = subprocess.run(
        [KRAIT, "build", str(EXAMPLE), "--release", example_link_flag(), *TARGET_ARGS, "-o", str(built)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if build.returncode != 0:
        raise AssertionError(build.stderr or build.stdout)
    ran = subprocess.run([str(built)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"runtime_buf exited {ran.returncode}\n{ran.stderr}")


def test_bench_host_dispatch_matches_harness(tmp: pathlib.Path) -> None:
    _ = tmp
    example_src = inspect.getsource(test_runtime_audit_report_and_example)
    bench = SCRIPT.read_text(encoding="utf-8")
    if "example_link_flag()" not in example_src or "TARGET_ARGS" not in example_src:
        raise AssertionError("example build must pass host link and TARGET_ARGS")
    if "def target_args" not in bench:
        raise AssertionError("bench-runtime.py must dispatch --target by host OS/arch")
    if 'sys.platform == "darwin"' not in bench:
        raise AssertionError("bench-runtime.py must avoid --static on Darwin")
    if "linux-arm64" not in bench or "darwin-arm64" not in bench:
        raise AssertionError("bench-runtime.py must name linux-arm64 and darwin-arm64 targets")


def test_runtime_abi_comments(tmp: pathlib.Path) -> None:
    _ = tmp
    runtime = (ROOT / "selfhost" / "runtime.kr").read_text(encoding="utf-8")
    amd64 = (ROOT / "selfhost" / "rt_amd64.s").read_text(encoding="utf-8")
    arm64 = (ROOT / "selfhost" / "rt_arm64.s").read_text(encoding="utf-8")
    mapped = (ROOT / "selfhost" / "rt_map.c").read_text(encoding="utf-8")
    py = (ROOT / "python" / "krait_runtime" / "__init__.py").read_text(encoding="utf-8")
    if "ABI:" not in runtime:
        raise AssertionError("runtime.kr should document the bump-allocator ABI")
    if "ABI:" not in amd64 or "ABI:" not in arm64:
        raise AssertionError("assembly runtimes should document the syscall ABI")
    if "ABI:" not in mapped:
        raise AssertionError("rt_map.c should document the mapped-file ABI")
    if "ABI:" not in py:
        raise AssertionError("python wrapper should document the cdylib ABI")
