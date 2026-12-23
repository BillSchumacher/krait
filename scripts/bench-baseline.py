#!/usr/bin/env python3
"""Capture compile, runtime, and prove baselines into append-only JSONL.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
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
from bench_compare import (
    DEFAULT_DISK_FLOOR_BYTES,
    DEFAULT_DISK_PCT,
    DEFAULT_RSS_PCT,
    DEFAULT_WALL_FLOOR_MS,
    DEFAULT_WALL_PCT,
    CompareThresholds,
    compare_rows,
    filter_rows_by_target,
    format_compare_report,
    require_semver_tag,
    resolve_target_os_arch,
    run_compare,
)

SCHEMA = "krait.baseline.v1"
RSS_METHOD = "c-wait4-launcher"
COMPILE_TIMEOUT_S = 900.0
# Cap so timeout_ms = int(timeout * 1000) in rss_measure cannot overflow.
MAX_COMPILE_TIMEOUT_S = 86400.0
PROVE_TIMEOUT_S = 180.0
RUNTIME_TIMEOUT_S = 600.0
TARGET_INCREMENTAL_MS = 100
DEFAULT_BASELINES = HERE.parent / "docs" / "perf" / "baselines.jsonl"
ENV_COMPILE_TIMEOUT = "KRAIT_BASELINE_COMPILE_TIMEOUT_S"


_active_compile_timeout_s: float | None = None


def resolve_compile_timeout(
    cli_value: float | None = None,
    environ: dict[str, str] | None = None,
) -> float:
    """CLI overrides env overrides default; require a finite positive float."""
    env_map = os.environ if environ is None else environ
    raw: object
    if cli_value is not None:
        raw = cli_value
    else:
        env_text = str(env_map.get(ENV_COMPILE_TIMEOUT, "")).strip()
        if not env_text:
            return float(COMPILE_TIMEOUT_S)
        raw = env_text
    def _shown(value: object) -> str:
        try:
            text = repr(value)
        except Exception:  # noqa: BLE001
            return f"<unreprable {type(value).__name__}>"
        if len(text) <= 64:
            return text
        return f"{text[:32]}...<{len(text)} chars>"

    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise SystemExit(f"compile timeout must be a positive float, got {_shown(raw)}")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise SystemExit(
            f"compile timeout must be a positive float, got {_shown(raw)}"
        ) from exc
    if not math.isfinite(value) or value <= 0:
        raise SystemExit(
            f"compile timeout must be a finite positive float, got {_shown(raw)}"
        )
    if value > MAX_COMPILE_TIMEOUT_S:
        raise SystemExit(
            f"compile timeout must be <= {MAX_COMPILE_TIMEOUT_S:g}s, got {_shown(value)}"
        )
    return value


def _compile_timeout_or_default(override: float | None = None) -> float:
    if override is not None:
        return float(override)
    if _active_compile_timeout_s is not None:
        return float(_active_compile_timeout_s)
    return float(COMPILE_TIMEOUT_S)

# Re-export compare helpers for tests that load this module.
__all__ = (
    "DEFAULT_DISK_FLOOR_BYTES",
    "DEFAULT_DISK_PCT",
    "DEFAULT_RSS_PCT",
    "DEFAULT_WALL_FLOOR_MS",
    "DEFAULT_WALL_PCT",
    "CompareThresholds",
    "compare_rows",
    "filter_rows_by_target",
    "format_compare_report",
    "require_semver_tag",
    "resolve_compile_timeout",
    "resolve_target_os_arch",
    "run_compare",
)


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
    lines = (probed.stdout or probed.stderr or cc).splitlines()
    return lines[0].strip() if lines else cc


def utc_now() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def dir_bytes(path: pathlib.Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            total += item.stat().st_size
    return total


def sibling_temp_bytes(out: pathlib.Path) -> int:
    total = 0
    parent = out.parent
    prefix = out.name
    if not parent.is_dir():
        return 0
    for item in parent.iterdir():
        if item.is_file() and item.name.startswith(prefix) and item != out:
            total += item.stat().st_size
    return total


def parse_telemetry(text: str) -> dict:
    phases: dict[str, int] = {}
    hits = 0
    misses = 0
    total_ms = 0
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("telemetry phase=") and " ms=" in line:
            body = line[len("telemetry ") :]
            parts = dict(piece.split("=", 1) for piece in body.split() if "=" in piece)
            name = parts.get("phase", "")
            if name:
                phases[name] = int(parts.get("ms", "0"))
        elif line.startswith("telemetry hits="):
            parts = dict(piece.split("=", 1) for piece in line.split() if "=" in piece)
            hits = int(parts.get("hits", "0"))
            misses = int(parts.get("misses", "0"))
            total_ms = int(parts.get("total_ms", "0"))
    return {"phases": phases, "hits": hits, "misses": misses, "total_ms": total_ms}


def crate_source(functions: int, bump: int) -> str:
    lines = [f"fn f0(x: i32) -> i32 {{ x + {1 + bump} }}"]
    for i in range(1, functions):
        lines.append(f"fn f{i}(x: i32) -> i32 {{ x + {i % 7} }}")
    lines.append("fn main() -> i32 { f0(1) }")
    return "\n".join(lines) + "\n"


def median(values: list[float]) -> float:
    if not values:
        raise SystemExit("no samples to median")
    return float(statistics.median(values))


def measure_cmd(
    cmd: list[str],
    cwd: pathlib.Path,
    stderr_path: pathlib.Path,
    timeout: float,
) -> tuple[float, int]:
    try:
        wall_ms, maxrss_kb, _rc = rss_measure.run_measured(
            cmd,
            cwd=cwd,
            timeout=timeout,
            capture_stderr_path=str(stderr_path),
            check=True,
        )
    except rss_measure.RssMeasureError as exc:
        detail = ""
        if stderr_path.is_file():
            detail = stderr_path.read_text(encoding="utf-8", errors="replace")
        raise SystemExit(f"{exc}\n{detail}") from exc
    return wall_ms, maxrss_kb


def build_cmd(
    krait: str,
    src: pathlib.Path,
    out: pathlib.Path,
    cache: pathlib.Path,
    tel: pathlib.Path,
    mode: str,
) -> list[str]:
    cmd = [
        krait,
        "build",
        str(src),
        "--unproved",
        link_flag(),
        "--cache-dir",
        str(cache),
        "--telemetry",
        "--telemetry-out",
        str(tel),
        "-o",
        str(out),
    ]
    if mode == "--debug":
        cmd.append("--debug")
    elif mode == "--release":
        cmd.append("--release")
    cmd.extend(target_args())
    return cmd


def disk_snapshot(out: pathlib.Path, cache: pathlib.Path) -> dict[str, int]:
    binary = out.stat().st_size if out.is_file() else 0
    return {
        "temp_bytes": sibling_temp_bytes(out),
        "cache_bytes": dir_bytes(cache),
        "binary_bytes": binary,
        "total_bytes": sibling_temp_bytes(out) + dir_bytes(cache) + binary,
    }


def measure_build(
    krait: str,
    src: pathlib.Path,
    work: pathlib.Path,
    cache: pathlib.Path,
    cwd: pathlib.Path,
    mode: str,
    repeats: int,
    label: str,
    compile_timeout_s: float | None = None,
) -> dict:
    out = work / f"{label}-bin"
    tel = work / f"{label}-telemetry.txt"
    err = work / f"{label}-stderr.txt"
    walls: list[float] = []
    rss = 0
    last_tel = ""
    timeout_s = _compile_timeout_or_default(compile_timeout_s)
    for i in range(max(1, repeats)):
        if out.exists():
            out.unlink()
        cmd = build_cmd(krait, src, out, cache, tel, mode)
        wall_ms, maxrss_kb = measure_cmd(cmd, cwd, err, timeout_s)
        if not out.is_file():
            raise SystemExit(f"{label} build produced no binary")
        walls.append(wall_ms)
        rss = max(rss, maxrss_kb)
        if tel.is_file():
            last_tel = tel.read_text(encoding="utf-8")
        elif err.is_file():
            last_tel = err.read_text(encoding="utf-8")
        if i == 0 and repeats > 1:
            continue
    telemetry = parse_telemetry(last_tel)
    if not telemetry["phases"] and telemetry["total_ms"] == 0:
        raise SystemExit(f"{label} telemetry was empty:\n{last_tel}")
    return {
        "target": label,
        "mode": mode,
        "wall_ms": round(median(walls), 3),
        "maxrss_kb": rss,
        "disk_bytes": disk_snapshot(out, cache),
        "telemetry": telemetry,
        "repeats": repeats,
    }


def prime_build(
    krait: str,
    src: pathlib.Path,
    work: pathlib.Path,
    cache: pathlib.Path,
    cwd: pathlib.Path,
    mode: str,
    label: str,
) -> None:
    measure_build(krait, src, work, cache, cwd, mode, 1, f"{label}-prime")


def copy_selfhost(source_root: pathlib.Path, dest: pathlib.Path) -> pathlib.Path:
    target = dest / "selfhost"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source_root / "selfhost", target)
    return target / "krait.kr"


def seed_cache_dir(primed: pathlib.Path, dest: pathlib.Path) -> None:
    """Copy a primed --cache-dir into dest using regular files/dirs only.

    Object-cache keys are SHA-256 of unit .c contents (opt + target + preamble +
    body); they do not embed absolute paths, cwd, or mtimes. Copying a primed
    cache between isolated TemporaryDirectory trees therefore preserves warm
    hits. Symlinks are skipped so sections never share mutable link targets.
    """
    if not primed.is_dir():
        raise SystemExit(f"primed cache missing: {primed}")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(primed, followlinks=False):
        root_path = pathlib.Path(root)
        # Do not descend into symlinked directories.
        dirs[:] = [name for name in dirs if not (root_path / name).is_symlink()]
        rel = root_path.relative_to(primed)
        target_dir = dest / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in files:
            src_file = root_path / name
            if src_file.is_symlink() or not src_file.is_file():
                continue
            shutil.copy2(src_file, target_dir / name)


def touch_one_selfhost_file(tree: pathlib.Path) -> pathlib.Path:
    victim = tree / "util.kr"
    if not victim.is_file():
        raise SystemExit(f"missing {victim} for incremental selfhost edit")
    text = victim.read_text(encoding="utf-8")
    old = "    b0 + b1 * 256 + b2 * 65536 + b3 * 16777216\n"
    new = "    b0 + b1 * 256 + b2 * 65536 + b3 * 16777216 + 0\n"
    if old not in text:
        raise SystemExit("util.kr read_u32 return not found for incremental edit")
    victim.write_text(text.replace(old, new, 1), encoding="utf-8")
    return victim


def measure_incremental_crate(
    krait: str,
    source_root: pathlib.Path,
    work: pathlib.Path,
    cache: pathlib.Path,
    functions: int,
    repeats: int,
    warm: bool,
) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    src = work / "medium.kr"
    src.write_text(crate_source(functions, 0), encoding="utf-8")
    if warm:
        prime_build(krait, src, work, cache, source_root, "--debug", "crate-cold")
    else:
        measure_build(krait, src, work, cache, source_root, "--debug", 1, "crate-cold")
    src.write_text(crate_source(functions, 1), encoding="utf-8")
    rebuilt = measure_build(
        krait, src, work, cache, source_root, "--debug", repeats, "crate-edit"
    )
    rebuilt["functions"] = functions
    rebuilt["target_ms"] = TARGET_INCREMENTAL_MS
    rebuilt["target_met"] = rebuilt["wall_ms"] < TARGET_INCREMENTAL_MS
    rebuilt["kind"] = "medium-crate-1fn-edit"
    return rebuilt


def measure_incremental_selfhost(
    krait: str,
    source_root: pathlib.Path,
    work: pathlib.Path,
    cache: pathlib.Path,
    repeats: int,
    warm: bool,
    primed: bool = False,
) -> dict:
    tree_root = work / "selfhost-edit"
    tree_root.mkdir(parents=True, exist_ok=True)
    src = copy_selfhost(source_root, tree_root)
    # When `primed`, `cache` was seeded from a prior selfhost/krait.kr build —
    # skip the discarded cold/warm prime that previously doubled compile cost.
    if not primed:
        if warm:
            prime_build(krait, src, work, cache, tree_root, "--unproved", "selfhost-prime")
        else:
            measure_build(krait, src, work, cache, tree_root, "--unproved", 1, "selfhost-cold")
    touch_one_selfhost_file(tree_root / "selfhost")
    rebuilt = measure_build(
        krait, src, work, cache, tree_root, "--unproved", repeats, "selfhost-edit"
    )
    rebuilt["kind"] = "selfhost-1file-edit"
    rebuilt["edited"] = "selfhost/util.kr"
    return rebuilt


def pick_examples(source_root: pathlib.Path, quick: bool) -> list[pathlib.Path]:
    names = ["add.kr"] if quick else ["add.kr", "at.kr", "array.kr"]
    found: list[pathlib.Path] = []
    for name in names:
        path = source_root / "examples" / name
        if not path.is_file():
            raise SystemExit(f"missing example {path}")
        found.append(path)
    return found


def measure_examples(
    krait: str,
    source_root: pathlib.Path,
    work: pathlib.Path,
    cache_root: pathlib.Path,
    repeats: int,
    quick: bool,
    warm: bool,
) -> list[dict]:
    rows: list[dict] = []
    for src in pick_examples(source_root, quick):
        for mode in ("--debug", "--release"):
            work.mkdir(parents=True, exist_ok=True)
            cache_root.mkdir(parents=True, exist_ok=True)
            cache = cache_root / f"ex-{src.stem}-{mode.strip('-')}"
            cache.mkdir(parents=True, exist_ok=True)
            label = f"example-{src.stem}-{mode.strip('-')}"
            if warm:
                prime_build(krait, src, work, cache, source_root, mode, label)
            row = measure_build(
                krait, src, work, cache, source_root, mode, repeats, label
            )
            row["example"] = src.name
            rows.append(row)
    return rows


def solver_available() -> str | None:
    for name in ("z3", "cvc5"):
        if shutil.which(name):
            return name
    return None


def measure_prove(
    krait: str,
    source_root: pathlib.Path,
    work: pathlib.Path,
    skip: bool,
) -> dict:
    if skip:
        return {"skipped": True, "reason": "prove skipped by --skip-prove"}
    solver = solver_available()
    if solver is None:
        return {"skipped": True, "reason": "z3 and cvc5 not found on PATH"}
    example = source_root / "examples" / "add.kr"
    if not example.is_file():
        return {"skipped": True, "reason": f"missing proved example {example}"}
    cache = work / "proof-cache"
    cache.mkdir(parents=True, exist_ok=True)
    err = work / "prove-stderr.txt"
    cmd = [
        krait,
        "prove",
        str(example),
        "--cache-dir",
        str(cache),
        "--solver",
        solver,
    ]
    wall_ms, maxrss_kb = measure_cmd(cmd, source_root, err, PROVE_TIMEOUT_S)
    return {
        "skipped": False,
        "example": "examples/add.kr",
        "solver": solver,
        "wall_ms": round(wall_ms, 3),
        "maxrss_kb": maxrss_kb,
        "proof_cache_bytes": dir_bytes(cache),
    }


def measure_runtime(
    krait: str,
    source_root: pathlib.Path,
    work: pathlib.Path,
    skip: bool,
    quick: bool,
    repeats: int,
) -> dict:
    if skip:
        return {"skipped": True, "reason": "runtime skipped by --skip-runtime"}
    out_dir = work / "runtime"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(HERE / "bench-runtime.py"),
        "--json",
        "--out-dir",
        str(out_dir),
        "--source-root",
        str(source_root),
        "--repeats",
        str(repeats),
    ]
    if quick:
        cmd.append("--quick")
    env = os.environ.copy()
    env["KRAIT_BIN"] = krait
    try:
        ran = subprocess.run(
            cmd,
            cwd=source_root,
            env=env,
            text=True,
            capture_output=True,
            check=False,
            timeout=RUNTIME_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"bench-runtime failed: {exc}") from exc
    if ran.returncode != 0:
        raise SystemExit(f"bench-runtime exited {ran.returncode}\n{ran.stderr or ran.stdout}")
    try:
        report = json.loads(ran.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"bench-runtime JSON was malformed: {ran.stdout}") from exc
    if not report.get("results"):
        raise SystemExit("bench-runtime produced empty results")
    return {
        "skipped": False,
        "quick": bool(report.get("quick")),
        "repeats": report.get("repeats"),
        "n": report.get("n"),
        "results": report.get("results"),
        "skipped_runtimes": report.get("skipped", []),
        "rss_method": report.get("rss_method"),
        "rss_floor_kb": report.get("rss_floor_kb"),
    }


def measure_compile_block(
    krait: str,
    source_root: pathlib.Path,
    work: pathlib.Path,
    cache_state: str,
    repeats: int,
    quick: bool,
    seed_cache: pathlib.Path | None = None,
) -> tuple[dict, pathlib.Path | None]:
    """Measure one cache_state compile block.

    Returns (compile_block, primed_selfhost_cache). The primed cache path is
    suitable for seeding later states (or selfhost-edit); None in --quick mode.

    For non-quick runs, selfhost/krait.kr is cold-built at most once per
    bench-baseline invocation: cold measures into a fresh cache; warm alone
    primes into a dedicated dir then copies; subsequent sections seed via
    seed_cache_dir copies (never mutating the primed tree).
    """
    work.mkdir(parents=True, exist_ok=True)
    warm = cache_state == "warm"
    selfhost_cache = work / f"cache-selfhost-{cache_state}"
    primed_out: pathlib.Path | None = None

    if quick:
        # --quick keeps the historical add.kr path (no selfhost-edit reuse).
        selfhost_cache.mkdir(parents=True, exist_ok=True)
        src = source_root / "examples" / "add.kr"
        cwd = source_root
        label = "quick-add"
        mode = "--unproved"
        if not src.is_file():
            raise SystemExit(f"missing compile target {src}")
        if warm:
            prime_build(krait, src, work, selfhost_cache, cwd, mode, label)
        selfhost = measure_build(
            krait, src, work, selfhost_cache, cwd, mode, repeats, label
        )
        selfhost["source"] = str(src.relative_to(source_root))
    else:
        src = source_root / "selfhost" / "krait.kr"
        cwd = source_root
        label = "selfhost-krait"
        mode = "--unproved"
        if not src.is_file():
            raise SystemExit(f"missing compile target {src}")
        if seed_cache is not None:
            seed_cache_dir(seed_cache, selfhost_cache)
            selfhost = measure_build(
                krait, src, work, selfhost_cache, cwd, mode, repeats, label
            )
            primed_out = seed_cache
        elif warm:
            # Warm-only: one empty-cache prime, then copy into the measured dir.
            prime_dir = work / "cache-selfhost-prime"
            prime_dir.mkdir(parents=True, exist_ok=True)
            prime_build(krait, src, work, prime_dir, cwd, mode, label)
            seed_cache_dir(prime_dir, selfhost_cache)
            selfhost = measure_build(
                krait, src, work, selfhost_cache, cwd, mode, repeats, label
            )
            primed_out = prime_dir
        else:
            # Cold: the measured build is the single empty-cache selfhost compile.
            selfhost_cache.mkdir(parents=True, exist_ok=True)
            selfhost = measure_build(
                krait, src, work, selfhost_cache, cwd, mode, repeats, label
            )
            primed_out = selfhost_cache
        selfhost["source"] = str(src.relative_to(source_root))

    crate_cache = work / f"cache-crate-{cache_state}"
    crate_cache.mkdir(parents=True, exist_ok=True)
    functions = 8 if quick else 200
    crate = measure_incremental_crate(
        krait,
        source_root,
        work / f"crate-{cache_state}",
        crate_cache,
        functions,
        repeats,
        warm,
    )

    incremental: dict = {"crate": crate}
    if not quick:
        host_cache = work / f"cache-selfhost-edit-{cache_state}"
        if primed_out is not None:
            seed_cache_dir(primed_out, host_cache)
            edit_primed = True
        else:
            host_cache.mkdir(parents=True, exist_ok=True)
            edit_primed = False
        incremental["selfhost_edit"] = measure_incremental_selfhost(
            krait,
            source_root,
            work / f"host-edit-{cache_state}",
            host_cache,
            repeats,
            warm,
            primed=edit_primed,
        )

    examples = measure_examples(
        krait,
        source_root,
        work / f"examples-{cache_state}",
        work / f"cache-examples-{cache_state}",
        repeats,
        quick,
        warm,
    )
    return (
        {"selfhost": selfhost, "incremental": incremental, "examples": examples},
        primed_out,
    )


def append_jsonl(path: pathlib.Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(row, sort_keys=True, separators=(",", ":"))
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--krait-bin", default=os.environ.get("KRAIT_BIN", ""))
    parser.add_argument("--source-root", default="")
    parser.add_argument("--release-tag", default="")
    parser.add_argument("--commit-sha", default="")
    parser.add_argument("--bootstrap-tag", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--cache-state", choices=("cold", "warm", "both"), default="both")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--skip-runtime", action="store_true")
    parser.add_argument("--skip-prove", action="store_true")
    parser.add_argument("--quick", action="store_true", help="smaller smoke measurement")
    parser.add_argument(
        "--compare",
        default="",
        help="previous release_tag to compare against (report-only by default)",
    )
    parser.add_argument(
        "--baselines",
        default=str(DEFAULT_BASELINES),
        help="append-only baselines JSONL (default: docs/perf/baselines.jsonl)",
    )
    parser.add_argument(
        "--candidate",
        default="",
        help="candidate JSONL path or release_tag to compare",
    )
    parser.add_argument(
        "--markdown",
        action="store_true",
        help="emit a markdown compare table (also used for GITHUB_STEP_SUMMARY)",
    )
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help=(
            "exit 1 when compare finds REGRESSION, INCOMPLETE, or NO_MATCH; "
            "also honored when KRAIT_BASELINE_FAIL_ON_REGRESSION=1"
        ),
    )
    parser.add_argument(
        "--target",
        default="",
        help=(
            "optional CI matrix target (linux-amd64, linux-arm64, darwin-arm64) "
            "to scope --compare to one (os, arch); omit to flag all unmatched "
            "previous keys across every target as INCOMPLETE"
        ),
    )
    parser.add_argument("--rss-pct", type=float, default=DEFAULT_RSS_PCT)
    parser.add_argument("--disk-pct", type=float, default=DEFAULT_DISK_PCT)
    parser.add_argument("--wall-pct", type=float, default=DEFAULT_WALL_PCT)
    parser.add_argument("--wall-floor-ms", type=float, default=DEFAULT_WALL_FLOOR_MS)
    parser.add_argument(
        "--compile-timeout",
        type=float,
        default=None,
        help=(
            f"seconds for each cold/warm compile measurement "
            f"(default {COMPILE_TIMEOUT_S:g}; overrides "
            f"{ENV_COMPILE_TIMEOUT})"
        ),
    )
    return parser.parse_args()


def main() -> int:
    global _active_compile_timeout_s
    args = parse_args()
    if args.compare:
        return run_compare(args)

    _active_compile_timeout_s = resolve_compile_timeout(cli_value=args.compile_timeout)

    krait = args.krait_bin
    if not krait or not os.access(krait, os.X_OK):
        raise SystemExit("--krait-bin must point to an executable krait compiler")
    if not args.source_root:
        raise SystemExit("--source-root is required unless --compare is set")
    if not args.release_tag or not args.commit_sha or not args.bootstrap_tag:
        raise SystemExit(
            "--release-tag, --commit-sha, and --bootstrap-tag are required "
            "unless --compare is set"
        )
    if not args.out:
        raise SystemExit("--out is required unless --compare is set")
    source_root = pathlib.Path(args.source_root).resolve()
    if not (source_root / "selfhost" / "krait.kr").is_file():
        raise SystemExit(f"--source-root missing selfhost/krait.kr: {source_root}")
    if args.repeats < 1:
        raise SystemExit("--repeats must be at least 1")
    out = pathlib.Path(args.out)
    if out.resolve() == source_root.resolve():
        raise SystemExit("--out collides with --source-root")

    rss_holder = tempfile.TemporaryDirectory(prefix="krait-baseline-rss-")
    launcher = rss_measure.compile_launcher(rss_holder.name)
    rss_floor_kb = rss_measure.measure_floor_kb(launcher)
    rss_measure.default_launcher()

    states = ["cold", "warm"] if args.cache_state == "both" else [args.cache_state]
    runtime_repeats = 1 if args.quick else (5 if args.repeats == 1 else args.repeats)
    if not args.quick and args.repeats == 1:
        runtime_repeats = 5

    with tempfile.TemporaryDirectory(prefix="krait-baseline-") as td:
        work = pathlib.Path(td)
        # Cold and warm rows both use isolated TemporaryDirectory caches under
        # `work` — never the checkout .krait-cache restored by CI.
        # One cold selfhost/krait.kr build is reused via seed_cache_dir copies.
        runtime = measure_runtime(
            krait, source_root, work, args.skip_runtime, args.quick, runtime_repeats
        )
        prove = measure_prove(krait, source_root, work, args.skip_prove)
        meta_os = platform.system().lower()
        meta_arch = platform.machine()
        meta_cc = cc_version()
        meta_date = utc_now()
        meta_link = link_flag()
        seed_cache: pathlib.Path | None = None
        for state in states:
            compile_block, produced_seed = measure_compile_block(
                krait,
                source_root,
                work / state,
                state,
                args.repeats,
                args.quick,
                seed_cache=seed_cache,
            )
            if seed_cache is None and produced_seed is not None:
                seed_cache = produced_seed
            row = {
                "schema_version": SCHEMA,
                "release_tag": args.release_tag,
                "commit_sha": args.commit_sha,
                "bootstrap_tag": args.bootstrap_tag,
                "os": meta_os,
                "arch": meta_arch,
                "cc": meta_cc,
                "date_utc": meta_date,
                "link": meta_link,
                "cache_state": state,
                "rss_method": RSS_METHOD,
                "rss_floor_kb": rss_floor_kb,
                "compile": compile_block,
                "runtime": runtime,
                "prove": prove,
                "quick": bool(args.quick),
                "notes": (
                    "maxrss_kb is wait4 ru_maxrss of the measured child "
                    "(krait or the runtime binary), normalized to KiB; "
                    "isolated TemporaryDirectory caches; not the checkout .krait-cache. "
                    "Z3-backed prove fixtures wait on #183 moving SMT sidecars "
                    "out of source dirs."
                ),
            }
            append_jsonl(out, row)
    rss_holder.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
