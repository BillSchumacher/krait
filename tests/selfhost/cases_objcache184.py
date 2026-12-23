"""Object-cache concurrency, atomic publish, job_limit temp files, and quoting.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
from concurrent.futures import ThreadPoolExecutor

from harness import (
    KRAIT,
    LINK_FLAG,
    ROOT,
    TARGET_ARGS,
    assert_ok,
    write_file,
)

SRC = (
    "fn add(a: i32, b: i32) -> i32 { a + b }\n"
    "fn mul(a: i32, b: i32) -> i32 { a * b }\n"
    "fn main() -> i32 {\n"
    "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
    "}\n"
)


def _build(src: str, out: pathlib.Path, cache: pathlib.Path, env: dict[str, str] | None = None):
    return subprocess.run(
        [
            KRAIT,
            "build",
            src,
            "--unproved",
            "--debug",
            LINK_FLAG,
            *TARGET_ARGS,
            "--cache-dir",
            str(cache),
            "-o",
            str(out),
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_objcache_concurrent_atomic_and_no_shared_jobs_txt(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "cache.kr", SRC)
    cache = tmp / "shared-cache"
    env = os.environ.copy()
    env["KRAIT_JOBS"] = "2"

    def one(idx: int) -> subprocess.CompletedProcess[str]:
        return _build(src, tmp / f"bin{idx}", cache, env)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, range(4)))
    for idx, built in enumerate(results):
        assert_ok(built, f"concurrent cache build {idx}")
        ran = subprocess.run([str(tmp / f"bin{idx}")], capture_output=True, text=True, check=False)
        if ran.returncode != 0:
            raise AssertionError(f"cached binary {idx} exited {ran.returncode}\n{ran.stderr}")
    leftovers = (
        list(cache.glob("jobs*.txt"))
        + list(cache.glob("**/jobs.txt"))
        + list(cache.glob("krait-jobs*"))
        + list(cache.glob("**/.krait-mt-*"))
    )
    if leftovers:
        raise AssertionError(f"shared jobs capture files remain: {leftovers}")
    objects = list((cache / "obj").glob("*.o"))
    if len(objects) < 2:
        raise AssertionError(f"expected cached objects, got {objects}")
    stages = (
        list((cache / "obj").glob("*.stage*"))
        + list((cache / "obj").glob("*.tmp"))
        + list((cache / "obj").glob("**/.krait-mt-*"))
    )
    if stages:
        raise AssertionError(f"staging temps remain: {stages}")


def test_objcache_atomic_mktemp_staging_and_capture(tmp: pathlib.Path) -> None:
    source = (ROOT / "selfhost" / "objcache.kr").read_text(encoding="utf-8")
    if "mktemp" not in source:
        raise AssertionError("objcache unique temps must use exclusive mktemp creation")
    if "telemetry::now_ns()" in source and "fn unique_capture" in source:
        capture = source.split("fn unique_capture", 1)[1].split("fn job_limit", 1)[0]
        stage = source.split("fn stage_path", 1)[1].split("fn publish_obj", 1)[0]
        if "now_ns" in capture or "file_ok(path)" in capture:
            raise AssertionError("unique_capture still races on now_ns/file_ok")
        if "now_ns" in stage or "file_ok(path)" in stage:
            raise AssertionError("stage_path still races on now_ns/file_ok")
    src = write_file(tmp / "cache.kr", SRC)
    cache = tmp / "atomic-cache"
    env = os.environ.copy()
    env["KRAIT_JOBS"] = "2"

    def one(idx: int) -> subprocess.CompletedProcess[str]:
        return _build(src, tmp / f"atomic{idx}", cache, env)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, range(4)))
    for idx, built in enumerate(results):
        assert_ok(built, f"atomic cache build {idx}")
    leftovers = list(cache.glob("krait-jobs*")) + list((cache / "obj").glob("*.stage*"))
    leftovers += list(cache.glob("**/.krait-mt-*"))
    if leftovers:
        raise AssertionError(f"atomic temps remain after publish/job_limit: {leftovers}")
    missing = tmp / "missing-src"
    cache2 = tmp / "fail-cache"
    failed = _build(str(missing), tmp / "no-bin", cache2, env)
    if failed.returncode == 0:
        raise AssertionError("missing source should fail closed")
    if cache2.exists():
        leftover_fail = list(cache2.glob("krait-jobs*")) + list(cache2.glob("**/*.stage*"))
        leftover_fail += list(cache2.glob("**/.krait-mt-*"))
        if leftover_fail:
            raise AssertionError(f"temps remain after failed build: {leftover_fail}")


def test_objcache_krait_jobs_i32_boundary(tmp: pathlib.Path) -> None:
    source = (ROOT / "selfhost" / "objcache.kr").read_text(encoding="utf-8")
    if "2147483647" not in source and "214748364[0-7]" not in source:
        raise AssertionError("job_limit must reject 2147483648 before i32 wrap")
    src = write_file(tmp / "cache.kr", SRC)
    cache = tmp / "boundary-cache"
    env = os.environ.copy()
    env["KRAIT_JOBS"] = "2147483648"
    built = _build(src, tmp / "boundary-bin", cache, env)
    assert_ok(built, "KRAIT_JOBS=2147483648 fallback build")


def test_objcache_sh_quote_single_quote_path(tmp: pathlib.Path) -> None:
    quoted_dir = tmp / "quote's-dir"
    quoted_dir.mkdir()
    src = write_file(quoted_dir / "q.kr", SRC)
    cache = quoted_dir / "cache"
    out = quoted_dir / "q-bin"
    built = _build(src, out, cache)
    assert_ok(built, "quoted path build")
    objects = list((cache / "obj").glob("*.o"))
    if not objects:
        raise AssertionError(
            "quoted cache path must still publish objects; "
            f"stderr={built.stderr!r} cache={list(cache.glob('**/*')) if cache.exists() else None}"
        )
    ran = subprocess.run([str(out)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"quoted-path binary exited {ran.returncode}\n{ran.stderr}")
