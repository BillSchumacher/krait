#!/usr/bin/env python3
"""Measure edit-to-binary latency for an incremental --debug build.

The Phase 1 target is under 100 ms on a medium crate. This script reports
the measurement. Missing the target does not fail the run.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys
import tempfile
import time

TARGET_MS = 100
DEFAULT_FUNCTIONS = 200


def crate_source(functions: int, bump: int) -> str:
    lines = [f"fn f0(x: i32) -> i32 {{ x + {1 + bump} }}"]
    for i in range(1, functions):
        lines.append(f"fn f{i}(x: i32) -> i32 {{ x + {i % 7} }}")
    lines.append("fn main() -> i32 { f0(1) }")
    return "\n".join(lines) + "\n"


def build(krait: str, src: pathlib.Path, out: pathlib.Path, cache: pathlib.Path) -> None:
    cmd = [
        krait,
        "build",
        str(src),
        "--debug",
        os.environ.get("KRAIT_TEST_LINK", "--static"),
        "--cache-dir",
        str(cache),
        "-o",
        str(out),
    ]
    target = os.environ.get("KRAIT_TARGET", "")
    if target:
        cmd.extend(["--target", target])
    built = subprocess.run(cmd, text=True, capture_output=True, check=False)
    if built.returncode != 0:
        raise SystemExit(
            f"build failed (exit {built.returncode})\n{built.stderr or built.stdout}"
        )


def run_bin(out: pathlib.Path, expect: int) -> None:
    ran = subprocess.run([str(out)], capture_output=True, text=True, check=False)
    if ran.returncode != expect:
        raise SystemExit(f"binary exited {ran.returncode}, expected {expect}\n{ran.stderr}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--functions", type=int, default=DEFAULT_FUNCTIONS)
    args = parser.parse_args()
    if args.functions < 1:
        raise SystemExit("--functions must be at least 1")
    krait = os.environ.get("KRAIT_BIN", "")
    if not krait or not os.access(krait, os.X_OK):
        raise SystemExit("KRAIT_BIN must point to an executable krait compiler")

    with tempfile.TemporaryDirectory(prefix="krait-edit-latency-") as td:
        root = pathlib.Path(td)
        src = root / "medium.kr"
        out = root / "medium-bin"
        cache = root / "cache"
        src.write_text(crate_source(args.functions, 0), encoding="utf-8")
        t0 = time.perf_counter()
        build(krait, src, out, cache)
        cold_ms = (time.perf_counter() - t0) * 1000
        run_bin(out, 2)

        src.write_text(crate_source(args.functions, 1), encoding="utf-8")
        t0 = time.perf_counter()
        build(krait, src, out, cache)
        incremental_ms = (time.perf_counter() - t0) * 1000
        run_bin(out, 3)

    met = "yes" if incremental_ms < TARGET_MS else "no"
    print(
        "edit-to-binary"
        f" functions={args.functions}"
        f" cold_ms={cold_ms:.1f}"
        f" incremental_ms={incremental_ms:.1f}"
        f" target_ms={TARGET_MS}"
        f" target_met={met}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
