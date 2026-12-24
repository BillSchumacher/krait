#!/usr/bin/env python3
"""Standalone self-hosted Krait compiler test suite (no Cargo / Rust required).

Runs against KRAIT_BIN (defaults to /tmp/krait-selfhost-bootstrap/stage3).
Uses KRAIT_TEST_LINK (defaults to --static; set --dynamic on hosts without lld).
Optional positional arguments filter tests by substring.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import concurrent.futures
import importlib
import os
import pathlib
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from harness import KRAIT

CASE_MODULES = [
    "cases_core",
    "cases_llvm",
    "cases_late",
    "cases_audit",
    "cases_cli",
    "cases_ktest",
    "cases_ktest184",
    "cases_ktest190",
    "cases_objcache184",
    "cases_objcache195",
    "cases_objcache_write_unit",
    "cases_telemetry",
    "cases_pkg",
    "cases_restored",
    "cases_bounds",
    "cases_deferred",
    "cases_async",
    "cases_learn",
    "cases_pages",
    "cases_bench",
    "cases_imports",
    "cases_runtime",
    "cases_perf164",
    "cases_baseline186",
    "cases_issue200",
    "cases_issue205",
    "cases_issue210",
    "cases_issue210_pool",
    "cases_issue210_r2",
]


def load_tests() -> list[tuple[str, object]]:
    found: list[tuple[str, object]] = []
    for mod_name in CASE_MODULES:
        mod = importlib.import_module(mod_name)
        for name, fn in vars(mod).items():
            if name.startswith("test_") and callable(fn):
                found.append((name, fn))
    found.sort(key=lambda item: item[0])
    return found


def main() -> int:
    if not (os.path.isfile(KRAIT) and os.access(KRAIT, os.X_OK)):
        print(f"KRAIT_BIN is not executable: {KRAIT}", file=sys.stderr)
        return 1

    # The suite already runs tests together. One clang job per test keeps
    # those workers from each starting a full set of compiler processes.
    os.environ.setdefault("KRAIT_JOBS", "1")

    filters = sys.argv[1:]
    selected = [
        (name, fn)
        for name, fn in load_tests()
        if not filters or any(f in name for f in filters)
    ]
    if not selected:
        print(f"no tests matched filters: {filters}", file=sys.stderr)
        return 1

    start = time.monotonic()
    failures: list[tuple[str, str]] = []

    def run_one(item: tuple[str, object]) -> tuple[str, str | None, float]:
        name, fn = item
        t0 = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix=f"krait-test-{name}-") as td:
                fn(pathlib.Path(td))  # type: ignore[operator]
            return name, None, time.monotonic() - t0
        except Exception as exc:  # noqa: BLE001
            return name, str(exc), time.monotonic() - t0

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(selected))) as ex:
        for name, err, dt in ex.map(run_one, selected):
            if err is None:
                print(f"ok   {name} ({dt:.2f}s)")
            else:
                print(f"FAIL {name} ({dt:.2f}s)\n{err}")
                failures.append((name, err))

    elapsed = time.monotonic() - start
    print(f"\n{len(selected) - len(failures)}/{len(selected)} passed in {elapsed:.2f}s")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
