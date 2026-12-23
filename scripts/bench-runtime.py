#!/usr/bin/env python3
"""Release-mode runtime baselines: Krait wall time, peak RSS (maxrss), and binary size.

Compares Krait against Rust/LLVM (`rustc -C opt-level=3`) and PyTorch when those
toolchains are installed. Missing external baselines are skipped with a clear
message instead of failing the run.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rss_measure

ROOT = pathlib.Path(__file__).resolve().parents[1]
KERNELS = ("sum_loop", "buf_grow", "f32_acc")
BUILD_TIMEOUT_S = 120.0
RUN_TIMEOUT_S = 120.0


def kernel_n(quick: bool) -> dict[str, int]:
    if quick:
        return {"sum_loop": 8192, "buf_grow": 8192, "f32_acc": 8192}
    return {"sum_loop": 1_000_000, "buf_grow": 1_000_000, "f32_acc": 1_000_000}


def krait_src(kernel: str) -> str:
    head = (
        "fn main() -> i32 {\n"
        "    let s: str = read_file(\"bench_n.bin\");\n"
        "    let n: usize = str_len(s);\n"
        "    let mut i: usize = 0;\n"
    )
    if kernel == "sum_loop":
        body = (
            "    let mut acc: i32 = 0;\n"
            "    while i < n {\n"
            "        acc = acc + (str_byte(s, i) as i32);\n"
            "        i = i + 1;\n"
            "    }\n"
            "    if acc == (n as i32) { 0 } else { 1 }\n"
        )
    elif kernel == "buf_grow":
        body = (
            "    let mut b: Buf = buf_new();\n"
            "    while i < n {\n"
            "        buf_push(&mut b, str_byte(s, i));\n"
            "        i = i + 1;\n"
            "    }\n"
            "    if buf_len(&b) == n && buf_byte(&b, 0) == 1 { 0 } else { 1 }\n"
        )
    else:
        body = (
            "    let mut acc: f32 = 0.0;\n"
            "    while i < n {\n"
            "        acc = acc + (str_byte(s, i) as f32);\n"
            "        i = i + 1;\n"
            "    }\n"
            "    if acc == (n as f32) { 0 } else { 1 }\n"
        )
    return head + body + "}\n"


def rust_src(kernel: str) -> str:
    if kernel == "sum_loop":
        body = (
            "    let data = std::fs::read(\"bench_n.bin\").expect(\"read\");\n"
            "    let mut acc: i32 = 0;\n"
            "    for b in &data { acc += *b as i32; }\n"
            "    if acc != data.len() as i32 { std::process::exit(1); }\n"
        )
    elif kernel == "buf_grow":
        body = (
            "    let data = std::fs::read(\"bench_n.bin\").expect(\"read\");\n"
            "    let mut b: Vec<u8> = Vec::new();\n"
            "    for x in &data { b.push(*x); }\n"
            "    if b.len() != data.len() || b[0] != 1 { std::process::exit(1); }\n"
        )
    else:
        body = (
            "    let data = std::fs::read(\"bench_n.bin\").expect(\"read\");\n"
            "    let mut acc: f32 = 0.0;\n"
            "    for b in &data { acc += *b as f32; }\n"
            "    if acc != data.len() as f32 { std::process::exit(1); }\n"
        )
    return "fn main() {\n" + body + "}\n"


def pytorch_src(kernel: str) -> str:
    load = (
        "import torch\n"
        "data = torch.frombuffer(bytearray(open('bench_n.bin','rb').read()), dtype=torch.uint8)\n"
    )
    if kernel == "sum_loop":
        work = "acc = int(data.to(torch.int32).sum())\nassert acc == int(data.numel())\n"
    elif kernel == "buf_grow":
        work = "b = data.clone()\nassert int(b.numel()) == int(data.numel()) and int(b[0]) == 1\n"
    else:
        work = "acc = float(data.to(torch.float32).sum())\nassert acc == float(data.numel())\n"
    return load + work

def link_flag() -> str:
    env = os.environ.get("KRAIT_TEST_LINK", "")
    if env:
        return env
    if sys.platform == "darwin":
        return "--dynamic"
    return "--static"


def target_args() -> list[str]:
    env_target = os.environ.get("KRAIT_TARGET", "")
    if env_target:
        return ["--target", env_target]
    mach = platform.machine()
    if sys.platform == "darwin" and mach in ("arm64", "aarch64"):
        return ["--target", "darwin-arm64"]
    if sys.platform.startswith("linux") and mach in ("arm64", "aarch64"):
        return ["--target", "linux-arm64"]
    return []


def which_krait() -> str:
    krait = os.environ.get("KRAIT_BIN", "")
    if krait and os.access(krait, os.X_OK):
        return krait
    found = shutil.which("krait")
    if found:
        return found
    raise SystemExit("KRAIT_BIN must point to an executable krait compiler")


def cc_version() -> str:
    cc = rss_measure.cc_bin()
    try:
        probed = subprocess.run(
            [cc, "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return cc
    line = (probed.stdout or probed.stderr or cc).splitlines()
    return line[0].strip() if line else cc


def run_measured(cmd: list[str], cwd: pathlib.Path | None = None) -> tuple[float, int, int]:
    try:
        wall_ms, maxrss, rc = rss_measure.run_measured(
            cmd,
            cwd=cwd,
            timeout=RUN_TIMEOUT_S,
            check=True,
        )
    except rss_measure.RssMeasureError as exc:
        raise SystemExit(str(exc)) from exc
    return wall_ms, maxrss, rc


def median_run(cmd: list[str], repeats: int, cwd: pathlib.Path) -> tuple[float, int]:
    walls: list[float] = []
    rss = 0
    run_measured(cmd, cwd=cwd)
    for _ in range(repeats):
        wall_ms, maxrss, _rc = run_measured(cmd, cwd=cwd)
        walls.append(wall_ms)
        rss = max(rss, maxrss)
    return statistics.median(walls), rss


def write_input(work: pathlib.Path, n: int) -> None:
    (work / "bench_n.bin").write_bytes(bytes([1]) * n)


def build_krait(krait: str, src: pathlib.Path, out: pathlib.Path) -> None:
    cache = out.parent / "krait-cache"
    cache.mkdir(parents=True, exist_ok=True)
    cmd = [
        krait,
        "build",
        str(src),
        "--release",
        "--unproved",
        link_flag(),
        "--cache-dir",
        str(cache),
        "-o",
        str(out),
    ]
    cmd.extend(target_args())
    built = subprocess.run(
        cmd,
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=BUILD_TIMEOUT_S,
    )
    if built.returncode != 0:
        raise SystemExit(f"krait build failed\n{built.stderr or built.stdout}")


def measure_krait(krait: str, work: pathlib.Path, kernel: str, n: int, repeats: int) -> dict:
    src = work / f"{kernel}.kr"
    out = work / f"{kernel}-krait"
    src.write_text(krait_src(kernel), encoding="utf-8")
    write_input(work, n)
    build_krait(krait, src, out)
    wall_ms, maxrss = median_run([str(out)], repeats, work)
    return {
        "runtime": "krait",
        "kernel": kernel,
        "n": n,
        "wall_ms": round(wall_ms, 3),
        "maxrss_kb": maxrss,
        "binary_bytes": out.stat().st_size,
    }


def measure_rust(work: pathlib.Path, kernel: str, n: int, repeats: int) -> dict:
    src = work / f"{kernel}.rs"
    out = work / f"{kernel}-rust"
    src.write_text(rust_src(kernel), encoding="utf-8")
    write_input(work, n)
    built = subprocess.run(
        ["rustc", "-C", "opt-level=3", str(src), "-o", str(out)],
        text=True,
        capture_output=True,
        check=False,
        timeout=BUILD_TIMEOUT_S,
    )
    if built.returncode != 0:
        raise SystemExit(f"rustc failed\n{built.stderr or built.stdout}")
    wall_ms, maxrss = median_run([str(out)], repeats, work)
    return {
        "runtime": "rust-llvm",
        "kernel": kernel,
        "n": n,
        "wall_ms": round(wall_ms, 3),
        "maxrss_kb": maxrss,
        "binary_bytes": out.stat().st_size,
    }


def measure_pytorch(work: pathlib.Path, kernel: str, n: int, repeats: int) -> dict:
    src = work / f"{kernel}_torch.py"
    src.write_text(pytorch_src(kernel), encoding="utf-8")
    write_input(work, n)
    wall_ms, maxrss = median_run([sys.executable, str(src)], repeats, work)
    return {
        "runtime": "pytorch",
        "kernel": kernel,
        "n": n,
        "wall_ms": round(wall_ms, 3),
        "maxrss_kb": maxrss,
        # PyTorch has no compiled binary; record the generated kernel script size.
        "binary_bytes": src.stat().st_size,
    }


def skip_reason_rust() -> str | None:
    if os.environ.get("KRAIT_BENCH_FORCE_SKIP_RUST") == "1":
        return "rust-llvm skipped by KRAIT_BENCH_FORCE_SKIP_RUST"
    rustc = shutil.which("rustc")
    if rustc is None:
        return "rustc not found on PATH"
    try:
        probed = subprocess.run(
            [rustc, "--version"],
            capture_output=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"rustc --version failed ({exc.__class__.__name__})"
    if probed.returncode != 0:
        return "rustc --version exited non-zero; toolchain is not usable"
    return None


def skip_reason_torch() -> str | None:
    if os.environ.get("KRAIT_BENCH_FORCE_SKIP_TORCH") == "1":
        return "pytorch skipped by KRAIT_BENCH_FORCE_SKIP_TORCH"
    try:
        import torch  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return f"pytorch not installed ({exc.__class__.__name__})"
    return None


def emit(report: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return
    print(f"mode={report['mode']} repeats={report['repeats']} quick={report['quick']}")
    for row in report["results"]:
        print(
            f"{row['runtime']} {row['kernel']} n={row['n']}"
            f" wall_ms={row['wall_ms']}"
            f" maxrss_kb={row['maxrss_kb']}"
            f" binary_bytes={row['binary_bytes']}"
        )
    for item in report["skipped"]:
        print(f"skip {item['runtime']}: {item['reason']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="use smaller kernels for tests")
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument("--repeats", type=int, default=0, help="timed runs after one warmup")
    parser.add_argument("--out-dir", default="", help="directory for generated kernels and binaries")
    parser.add_argument(
        "--source-root",
        default="",
        help="compiler tree that provides selfhost/runtime.kr (defaults to this repo)",
    )
    args = parser.parse_args()
    repeats = args.repeats if args.repeats > 0 else (1 if args.quick else 5)
    sizes = kernel_n(args.quick)
    krait = which_krait()
    global ROOT
    if args.source_root:
        ROOT = pathlib.Path(args.source_root).resolve()
        if not (ROOT / "selfhost" / "runtime.kr").is_file():
            raise SystemExit(f"--source-root missing selfhost/runtime.kr: {ROOT}")
    launcher = rss_measure.default_launcher()
    rss_floor_kb = rss_measure.measure_floor_kb(launcher)

    skipped: list[dict[str, str]] = []
    rust_skip = skip_reason_rust()
    torch_skip = skip_reason_torch()
    if rust_skip:
        skipped.append({"runtime": "rust-llvm", "reason": rust_skip})
    if torch_skip:
        skipped.append({"runtime": "pytorch", "reason": torch_skip})

    holder = None
    if args.out_dir:
        work = pathlib.Path(args.out_dir)
        work.mkdir(parents=True, exist_ok=True)
    else:
        holder = tempfile.TemporaryDirectory(prefix="krait-bench-runtime-")
        work = pathlib.Path(holder.name)

    results: list[dict] = []
    try:
        for kernel in KERNELS:
            n = sizes[kernel]
            results.append(measure_krait(krait, work, kernel, n, repeats))
            if rust_skip is None:
                results.append(measure_rust(work, kernel, n, repeats))
            if torch_skip is None:
                results.append(measure_pytorch(work, kernel, n, repeats))
    finally:
        if holder is not None:
            holder.cleanup()

    report = {
        "mode": "release",
        "quick": bool(args.quick),
        "repeats": repeats,
        "results": results,
        "skipped": skipped,
        "os": platform.system().lower(),
        "arch": platform.machine(),
        "cc": cc_version(),
        "date_utc": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "link": link_flag(),
        "rss_method": "c-wait4-launcher",
        "rss_floor_kb": rss_floor_kb,
        "n": sizes,
    }
    emit(report, args.json)
    if args.json:
        for item in skipped:
            print(f"skip {item['runtime']}: {item['reason']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
