"""Object-cache concurrency, atomic publish, job_limit temp files, and quoting.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import shlex
import shutil
import subprocess
import time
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


def _build(
    src: str,
    out: pathlib.Path,
    cache: pathlib.Path,
    env: dict[str, str] | None = None,
    cwd: pathlib.Path | None = None,
    extra_telemetry: pathlib.Path | None = None,
):
    cmd = [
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
    ]
    if extra_telemetry is not None:
        cmd.extend(["--telemetry", "--telemetry-out", str(extra_telemetry)])
    return subprocess.run(
        cmd,
        cwd=str(cwd or ROOT),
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


def _slow_clang(tmp: pathlib.Path, delay: str) -> pathlib.Path:
    bindir = tmp / "slow-clang"
    bindir.mkdir()
    real = shutil.which("clang")
    if real is None:
        raise AssertionError("clang is required")
    spy = bindir / "clang"
    spy.write_text(
        "#!/bin/sh\n"
        "compile=0\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$arg\" = \"-c\" ]; then compile=1; fi\n"
        "done\n"
        "if [ \"$compile\" = 1 ]; then\n"
        f"  {shlex.quote(real)} \"$@\"\n"
        "  st=$?\n"
        f"  sleep {delay}\n"
        "  exit $st\n"
        "fi\n"
        f"exec {shlex.quote(real)} \"$@\"\n",
        encoding="utf-8",
    )
    spy.chmod(0o755)
    return bindir


def _fail_clang(tmp: pathlib.Path) -> pathlib.Path:
    bindir = tmp / "fail-clang-concurrent"
    bindir.mkdir()
    spy = bindir / "clang"
    spy.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    spy.chmod(0o755)
    return bindir


def test_objcache_failing_build_does_not_wipe_peer_stages(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "peer.kr", SRC)
    cache = tmp / "peer-cache"
    slow = _slow_clang(tmp, "1.5")
    env_ok = os.environ.copy()
    env_ok["PATH"] = f"{slow}{os.pathsep}{env_ok.get('PATH', '')}"
    env_ok["KRAIT_JOBS"] = "2"
    healthy_out = tmp / "peer-ok"

    def healthy() -> subprocess.CompletedProcess[str]:
        return _build(src, healthy_out, cache, env_ok)

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(healthy)
        deadline = time.time() + 20
        stages: list[pathlib.Path] = []
        while time.time() < deadline:
            stages = list((cache / "obj").glob("*.stage*")) if (cache / "obj").is_dir() else []
            if stages:
                break
            time.sleep(0.05)
        if not stages:
            raise AssertionError("healthy build never created stage files")
        fail_src = write_file(
            tmp / "peer-fail.kr",
            "fn add(a: i32, b: i32) -> i32 { a + 1 }\n"
            "fn mul(a: i32, b: i32) -> i32 { a * b }\n"
            "fn main() -> i32 {\n"
            "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
            "}\n",
        )
        env_fail = os.environ.copy()
        env_fail["PATH"] = f"{_fail_clang(tmp)}{os.pathsep}{env_fail.get('PATH', '')}"
        failed = _build(fail_src, tmp / "peer-fail-bin", cache, env_fail)
        if failed.returncode == 0:
            raise AssertionError("failing peer build should exit non-zero")
        built = fut.result(timeout=60)
    if "cannot stat" in (built.stderr or ""):
        raise AssertionError(f"failing peer wiped in-flight stages:\n{built.stderr}")
    assert_ok(built, "healthy concurrent build")
    objects = list((cache / "obj").glob("*.o"))
    if len(objects) < 4:
        raise AssertionError(f"healthy build cached {len(objects)} objects, expected at least 4")
    ran = subprocess.run([str(healthy_out)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"healthy binary exited {ran.returncode}\n{ran.stderr}")


def _many_fns(count: int) -> str:
    lines = [f"fn f{i}(x: i32) -> i32 {{ x + {i % 7} }}" for i in range(count)]
    lines.append("fn main() -> i32 { f0(1) }")
    return "\n".join(lines) + "\n"


def test_objcache_cleanup_chunks_rm_arguments(tmp: pathlib.Path) -> None:
    deep = tmp
    for idx in range(8):
        deep = deep / f"chunk-dir-{idx}-{'x' * 24}"
    deep.mkdir(parents=True)
    src = write_file(deep / "many.kr", _many_fns(120))
    cache = deep / "cache"
    out = deep / "many-bin"
    bindir = tmp / "capture-clang"
    bindir.mkdir()
    real = shutil.which("clang")
    if real is None:
        raise AssertionError("clang is required")
    captured = tmp / "captured-jobs.sh"
    spy = bindir / "clang"
    spy.write_text(
        "#!/bin/sh\n"
        f"if [ ! -f {shlex.quote(str(captured))} ]; then\n"
        f"  for f in {shlex.quote(str(out))}.c.u*.jobs.sh; do\n"
        f"    if [ -f \"$f\" ]; then cp \"$f\" {shlex.quote(str(captured))}; fi\n"
        "  done\n"
        "fi\n"
        f"exec {shlex.quote(real)} \"$@\"\n",
        encoding="utf-8",
    )
    spy.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    built = _build(src, out, cache, env)
    assert_ok(built, "chunked cleanup build")
    if not captured.is_file():
        raise AssertionError("clang spy did not capture .jobs.sh")
    rm_lines = [
        line
        for line in captured.read_text(encoding="utf-8").splitlines()
        if line.startswith("rm -f")
    ]
    if not rm_lines:
        raise AssertionError("captured jobs script has no rm -f cleanup")
    for line in rm_lines:
        if len(line.encode("utf-8")) > 65536:
            raise AssertionError(f"rm -f line exceeds 64 KiB: {len(line)} bytes")
        paths = line.split()[2:]
        if len(paths) > 100:
            raise AssertionError(f"rm -f line has {len(paths)} paths")
    if len(rm_lines) < 2:
        raise AssertionError(f"expected chunked rm -f cleanup, got {len(rm_lines)} line(s)")


def test_objcache_copied_tree_and_cwd_reuse_cache(tmp: pathlib.Path) -> None:
    tree_a = tmp / "tree-a"
    tree_a.mkdir()
    src_a = write_file(tree_a / "port.kr", SRC)
    cache_a = tree_a / "cache"
    built = _build(src_a, tree_a / "bin-a", cache_a)
    assert_ok(built, "seed tree build")
    seed_objs = {path.name: path.read_bytes() for path in (cache_a / "obj").glob("*.o")}
    if len(seed_objs) < 4:
        raise AssertionError(f"seed cache has {len(seed_objs)} objects")

    tree_b = tmp / "tree-b"
    shutil.copytree(tree_a, tree_b)
    (tree_b / "selfhost").symlink_to(ROOT / "selfhost")
    report = tmp / "port-warm.tel"
    warm = _build(
        str(tree_b / "port.kr"),
        tree_b / "bin-b",
        tree_b / "cache",
        extra_telemetry=report,
        cwd=tree_b,
    )
    assert_ok(warm, "copied tree warm rebuild")
    text = report.read_text(encoding="utf-8")
    if "misses=0" not in text:
        raise AssertionError(f"copied tree rebuild was not a full hit: {text}")

    write_file(
        tree_b / "port.kr",
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn mul(a: i32, b: i32) -> i32 { b * a }\n"
        "fn main() -> i32 {\n"
        "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
        "}\n",
    )
    incr = tmp / "port-incr.tel"
    edited = _build(
        str(tree_b / "port.kr"),
        tree_b / "bin-b2",
        tree_b / "cache",
        extra_telemetry=incr,
        cwd=tree_b,
    )
    assert_ok(edited, "copied tree one-file edit")
    incr_text = incr.read_text(encoding="utf-8")
    if "misses=1" not in incr_text:
        raise AssertionError(f"copied tree edit compiled more than one miss: {incr_text}")
    after_seed = {path.name: path.read_bytes() for path in (cache_a / "obj").glob("*.o")}
    if after_seed != seed_objs:
        raise AssertionError("seed tree cache changed after copied-tree rebuild")
