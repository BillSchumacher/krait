"""Issue #205: reuse primed selfhost cache in bench-baseline.py (4 cold builds -> 1).

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import stat
import subprocess
import sys
import textwrap

from harness import ROOT

BENCH_BASELINE = ROOT / "scripts" / "bench-baseline.py"

UTIL_SNIPPET = textwrap.dedent(
    """\
    fn read_u32(buf: &Buf, i: usize) -> usize {
        let b0: usize = buf_byte(buf, i * 4) as usize;
        let b1: usize = buf_byte(buf, i * 4 + 1) as usize;
        let b2: usize = buf_byte(buf, i * 4 + 2) as usize;
        let b3: usize = buf_byte(buf, i * 4 + 3) as usize;
        b0 + b1 * 256 + b2 * 65536 + b3 * 16777216
    }
    """
)


def _write_executable(path: pathlib.Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_source_root(tmp: pathlib.Path) -> pathlib.Path:
    """Minimal tree so bench-baseline can copy selfhost and touch util.kr."""
    root = tmp / "source-root"
    selfhost = root / "selfhost"
    examples = root / "examples"
    selfhost.mkdir(parents=True)
    examples.mkdir(parents=True)
    (selfhost / "krait.kr").write_text("fn main() -> i32 { 0 }\n", encoding="utf-8")
    (selfhost / "util.kr").write_text(UTIL_SNIPPET, encoding="utf-8")
    (examples / "add.kr").write_text("fn main() -> i32 { 1 + 1 }\n", encoding="utf-8")
    (examples / "at.kr").write_text("fn main() -> i32 { 0 }\n", encoding="utf-8")
    (examples / "array.kr").write_text("fn main() -> i32 { 0 }\n", encoding="utf-8")
    return root


def _make_fake_krait(tmp: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    """Fake krait that logs cache emptiness for each build and seeds cache files."""
    log_path = tmp / "fake-krait-log.jsonl"
    fake = tmp / "fake-krait"
    # The fake inspects --cache-dir emptiness, writes a marker into empty caches,
    # emits telemetry, and creates the -o binary. It never touches checkout caches.
    body = f"""#!/usr/bin/env python3
import json, os, pathlib, sys

LOG = pathlib.Path({str(log_path)!r})

def _arg(flag: str) -> str | None:
    if flag in sys.argv:
        i = sys.argv.index(flag)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return None

def _cache_nonempty(cache: pathlib.Path) -> bool:
    if not cache.is_dir():
        return False
    for _root, _dirs, files in os.walk(cache):
        if files:
            return True
    return False

def main() -> int:
    if len(sys.argv) < 2:
        return 2
    # prove / other subcommands are skipped by the harness flags.
    if sys.argv[1] != "build":
        print("fake-krait only supports build", file=sys.stderr)
        return 2
    src = pathlib.Path(sys.argv[2]).resolve()
    cache_raw = _arg("--cache-dir")
    out_raw = _arg("-o")
    tel_raw = _arg("--telemetry-out")
    if not cache_raw or not out_raw or not tel_raw:
        print("missing --cache-dir/-o/--telemetry-out", file=sys.stderr)
        return 2
    cache = pathlib.Path(cache_raw)
    out = pathlib.Path(out_raw)
    tel = pathlib.Path(tel_raw)
    cache.mkdir(parents=True, exist_ok=True)
    empty = not _cache_nonempty(cache)
    cwd = pathlib.Path.cwd().resolve()
    # Populate empty caches with a stable marker so seeded copies look warm.
    if empty:
        marker = cache / "obj"
        marker.mkdir(parents=True, exist_ok=True)
        (marker / "primed.o").write_bytes(b"PRIMED-OBJ")
        hits, misses, total = 0, 8, 8
    else:
        # One-file selfhost edit: expect a single miss when util.kr was touched
        # in the temp tree (caller still owns that edit).
        hits, misses, total = 7, 1, 8
        # Warm full selfhost rebuilds should report all hits; detect via label
        # in the -o path (selfhost-krait, not selfhost-edit / crate / example).
        out_name = out.name
        if "selfhost-krait" in out_name and "edit" not in out_name:
            hits, misses, total = 8, 0, 8
        elif "crate" in out_name or out_name.startswith("example-") or "quick-add" in out_name:
            hits, misses, total = 8, 0, 8
        elif "selfhost-edit" in out_name or "selfhost-prime" in out_name:
            # primed/edit-cold fill against a seeded cache is all hits until edit.
            if "edit" in out_name and "prime" not in out_name and "cold" not in out_name:
                hits, misses, total = 7, 1, 8
            else:
                hits, misses, total = 8, 0, 8
    rec = {{
        "src": str(src),
        "cwd": str(cwd),
        "cache_dir": str(cache.resolve()),
        "cache_empty": empty,
        "out": str(out.resolve()),
        "argv": list(sys.argv),
    }}
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"\\x7fELFFAKE")
    tel.parent.mkdir(parents=True, exist_ok=True)
    tel.write_text(
        f"telemetry phase=compile ms=1\\n"
        f"telemetry hits={{hits}} misses={{misses}} total_ms=1\\n",
        encoding="utf-8",
    )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
"""
    _write_executable(fake, body)
    return fake, log_path


def _load_log(log_path: pathlib.Path) -> list[dict]:
    if not log_path.is_file():
        return []
    rows: list[dict] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _selfhost_krait_empty_builds(rows: list[dict]) -> list[dict]:
    """Builds of */selfhost/krait.kr that started with an empty --cache-dir."""
    found: list[dict] = []
    for row in rows:
        src = str(row.get("src", "")).replace("\\", "/")
        if src.endswith("/selfhost/krait.kr") and bool(row.get("cache_empty")):
            found.append(row)
    return found


def _run_baseline(
    tmp: pathlib.Path,
    *,
    cache_state: str,
    quick: bool = False,
) -> tuple[pathlib.Path, list[dict], list[dict]]:
    source_root = _make_source_root(tmp)
    fake, log_path = _make_fake_krait(tmp)
    out = tmp / f"baseline-{cache_state}{'-quick' if quick else ''}.jsonl"
    # Preserve original util.kr bytes so we can prove source_root is untouched.
    util_before = (source_root / "selfhost" / "util.kr").read_bytes()
    cmd = [
        sys.executable,
        str(BENCH_BASELINE),
        "--krait-bin",
        str(fake),
        "--source-root",
        str(source_root),
        "--release-tag",
        "issue205",
        "--commit-sha",
        "a" * 40,
        "--bootstrap-tag",
        "v0.1.11",
        "--out",
        str(out),
        "--cache-state",
        cache_state,
        "--repeats",
        "1",
        "--skip-runtime",
        "--skip-prove",
    ]
    if quick:
        cmd.append("--quick")
    env = os.environ.copy()
    env["KRAIT_BIN"] = str(fake)
    env["KRAIT_TEST_LINK"] = "--static"
    ran = subprocess.run(
        cmd,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )
    if ran.returncode != 0:
        raise AssertionError(
            f"bench-baseline failed ({ran.returncode})\n"
            f"stdout:\n{ran.stdout}\nstderr:\n{ran.stderr}"
        )
    util_after = (source_root / "selfhost" / "util.kr").read_bytes()
    if util_after != util_before:
        raise AssertionError("source_root/selfhost/util.kr must remain untouched")
    if not out.is_file():
        raise AssertionError("baseline JSONL was not written")
    rows = [
        json.loads(line)
        for line in out.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return source_root, rows, _load_log(log_path)


def test_cache_state_both_one_cold_selfhost_krait(tmp: pathlib.Path) -> None:
    """--cache-state both must empty-cache build selfhost/krait.kr exactly once."""
    source_root, rows, log = _run_baseline(tmp, cache_state="both")
    empty = _selfhost_krait_empty_builds(log)
    if len(empty) != 1:
        detail = json.dumps(empty, indent=2)
        raise AssertionError(
            f"expected exactly 1 empty-cache selfhost/krait.kr build, got "
            f"{len(empty)}:\n{detail}"
        )
    states = {row.get("cache_state") for row in rows}
    if states != {"cold", "warm"}:
        raise AssertionError(f"expected cold+warm rows, got {states}")

    by_state = {row["cache_state"]: row for row in rows}
    cold_self = by_state["cold"]["compile"]["selfhost"]
    warm_self = by_state["warm"]["compile"]["selfhost"]
    cold_bytes = cold_self["disk_bytes"]["cache_bytes"]
    warm_bytes = warm_self["disk_bytes"]["cache_bytes"]
    if cold_bytes <= 0:
        raise AssertionError(f"cold cache_bytes must be populated, got {cold_bytes}")
    if warm_bytes != cold_bytes:
        raise AssertionError(
            f"warm selfhost-krait cache_bytes must match cold seed "
            f"({cold_bytes}), got {warm_bytes}"
        )
    if warm_self["telemetry"].get("misses", 1) != 0:
        raise AssertionError(
            f"warm selfhost-krait must be all hits, got {warm_self['telemetry']}"
        )

    for state in ("cold", "warm"):
        edit = by_state[state]["compile"]["incremental"].get("selfhost_edit")
        if not isinstance(edit, dict):
            raise TypeError(f"{state} missing selfhost_edit")
        if edit["telemetry"].get("misses", 0) != 1:
            raise AssertionError(
                f"{state} selfhost_edit must report misses==1, got {edit['telemetry']}"
            )
        if edit["disk_bytes"]["cache_bytes"] <= 0:
            raise AssertionError(f"{state} selfhost_edit cache_bytes empty")

    # Every selfhost/krait.kr build that was NOT the single cold empty build
    # must have seen a populated cache (seeded).
    populated = [
        row
        for row in log
        if str(row.get("src", "")).replace("\\", "/").endswith("/selfhost/krait.kr")
        and not row.get("cache_empty")
    ]
    if len(populated) < 3:
        raise AssertionError(
            f"expected seeded/populated selfhost/krait.kr builds for warm + edits, "
            f"got {len(populated)}"
        )

    # Isolation: each section used a distinct cache_dir; mutating one logged path
    # must not be the same directory as another section's cache.
    caches = {
        row["cache_dir"]
        for row in log
        if str(row.get("src", "")).replace("\\", "/").endswith("/selfhost/krait.kr")
    }
    if len(caches) < 4:
        raise AssertionError(
            f"expected isolated cache dirs for cold/warm selfhost + edits, got {caches}"
        )

    # util.kr edit must happen only under temp selfhost-edit trees, not source_root.
    edit_srcs = [
        row
        for row in log
        if "selfhost-edit" in str(row.get("src", "")).replace("\\", "/")
        or "host-edit-" in str(row.get("cwd", "")).replace("\\", "/")
    ]
    if not edit_srcs:
        raise AssertionError("expected selfhost-edit builds under temp trees")
    source_cwd = str(source_root.resolve())
    for row in edit_srcs:
        # edit builds use tree_root as cwd, never the checkout source_root
        if str(row["cwd"]) == source_cwd:
            raise AssertionError(
                f"selfhost-edit must not use source_root as cwd: {row}"
            )


def test_cache_state_cold_one_empty_selfhost_krait(tmp: pathlib.Path) -> None:
    """--cache-state cold: empty-cache selfhost/krait.kr build count == 1."""
    _source_root, rows, log = _run_baseline(tmp, cache_state="cold")
    empty = _selfhost_krait_empty_builds(log)
    if len(empty) != 1:
        raise AssertionError(
            f"cold: expected 1 empty-cache selfhost/krait.kr build, got {len(empty)}: "
            f"{json.dumps(empty, indent=2)}"
        )
    if len(rows) != 1 or rows[0].get("cache_state") != "cold":
        raise AssertionError(f"expected one cold row, got {rows!r}")
    edit = rows[0]["compile"]["incremental"]["selfhost_edit"]
    if edit["telemetry"].get("misses", 0) != 1:
        raise AssertionError(f"cold selfhost_edit misses must be 1: {edit['telemetry']}")


def test_cache_state_warm_one_empty_selfhost_krait(tmp: pathlib.Path) -> None:
    """--cache-state warm: empty-cache selfhost/krait.kr build count == 1 (the prime)."""
    _source_root, rows, log = _run_baseline(tmp, cache_state="warm")
    empty = _selfhost_krait_empty_builds(log)
    if len(empty) != 1:
        raise AssertionError(
            f"warm: expected 1 empty-cache selfhost/krait.kr build, got {len(empty)}: "
            f"{json.dumps(empty, indent=2)}"
        )
    if len(rows) != 1 or rows[0].get("cache_state") != "warm":
        raise AssertionError(f"expected one warm row, got {rows!r}")
    selfhost = rows[0]["compile"]["selfhost"]
    if selfhost["telemetry"].get("misses", 1) != 0:
        raise AssertionError(f"warm selfhost must be all hits: {selfhost['telemetry']}")
    edit = rows[0]["compile"]["incremental"]["selfhost_edit"]
    if edit["telemetry"].get("misses", 0) != 1:
        raise AssertionError(f"warm selfhost_edit misses must be 1: {edit['telemetry']}")


def test_quick_unchanged_no_selfhost_edit(tmp: pathlib.Path) -> None:
    """--quick keeps examples/add.kr target and omits selfhost_edit."""
    _source_root, rows, log = _run_baseline(tmp, cache_state="both", quick=True)
    if {row.get("cache_state") for row in rows} != {"cold", "warm"}:
        raise AssertionError(f"quick both must emit cold+warm, got {rows!r}")
    for row in rows:
        if row.get("quick") is not True:
            raise AssertionError(f"quick row missing quick=true: {row}")
        inc = row["compile"]["incremental"]
        if "selfhost_edit" in inc:
            raise AssertionError("quick must not measure selfhost_edit")
        src = row["compile"]["selfhost"].get("source")
        if src != "examples/add.kr":
            raise AssertionError(f"quick selfhost source must be examples/add.kr, got {src}")
    # Quick path must not empty-cache build selfhost/krait.kr at all.
    empty = _selfhost_krait_empty_builds(log)
    if empty:
        raise AssertionError(f"--quick must not build selfhost/krait.kr, got {empty}")


def test_seeded_cache_isolation_no_cross_mutation(tmp: pathlib.Path) -> None:
    """Each section gets its own cache copy; mutating one must not change peers."""
    # Drive measure_compile_block helpers directly so we can inspect cache dirs.
    import importlib.util

    spec = importlib.util.spec_from_file_location("bench_baseline_issue205", BENCH_BASELINE)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot load {BENCH_BASELINE}")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)

    if hasattr(bench, "seed_cache_dir"):
        seed_fn = bench.seed_cache_dir
    elif hasattr(bench, "copy_cache_dir"):
        seed_fn = bench.copy_cache_dir
    else:
        raise AssertionError(
            "bench-baseline.py must expose seed_cache_dir (or copy_cache_dir) "
            "to copy a primed cache into an isolated destination"
        )

    primed = tmp / "primed"
    primed.mkdir()
    (primed / "obj").mkdir()
    marker = primed / "obj" / "primed.o"
    marker.write_bytes(b"SEED-A")

    a = tmp / "cache-a"
    b = tmp / "cache-b"
    seed_fn(primed, a)
    seed_fn(primed, b)
    if not (a / "obj" / "primed.o").is_file():
        raise AssertionError("seed_cache_dir failed to copy into cache-a")
    (a / "obj" / "primed.o").write_bytes(b"MUTATED")
    if (b / "obj" / "primed.o").read_bytes() != b"SEED-A":
        raise AssertionError("mutating cache-a must not affect cache-b")
    if marker.read_bytes() != b"SEED-A":
        raise AssertionError("mutating a seeded copy must not mutate the primed cache")
    # Symlinks in the primed tree must not be preserved as symlinks (copy content
    # or skip); never create a shared mutable link across sections.
    link_prime = tmp / "prime-with-link"
    link_prime.mkdir()
    target = link_prime / "real.o"
    target.write_bytes(b"REAL")
    link = link_prime / "link.o"
    try:
        link.symlink_to(target)
    except OSError:
        return
    dest = tmp / "cache-from-link"
    seed_fn(link_prime, dest)
    copied = dest / "link.o"
    if copied.is_symlink():
        raise AssertionError("seed_cache_dir must not preserve symlinks into cache dirs")
