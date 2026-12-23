"""SHA-256 object-cache hashing, warm-hit subprocess elision, and job limits.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import shlex
import shutil
import stat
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

SRC_ONE = "fn main() -> i32 { 0 }\n"

FIPS_EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
FIPS_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
FIPS_448 = "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
MSG_448 = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"
MSG_64 = "0123456789abcdef" * 4
MSG_119 = ("0123456789abcdef" * 7) + "0123456"


def _run(
    args: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: float = 60.0,
    cwd: pathlib.Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=str(cwd or ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )


def _build(
    src: str,
    out: pathlib.Path,
    cache: pathlib.Path,
    env: dict[str, str] | None = None,
    extra: list[str] | None = None,
    timeout: float = 60.0,
) -> subprocess.CompletedProcess[str]:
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
    if extra:
        cmd.extend(extra)
    return _run(cmd, env=env, timeout=timeout)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256sum(data: bytes) -> str:
    proc = subprocess.run(
        ["sha256sum"],
        input=data,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if proc.returncode != 0:
        raise AssertionError(f"sha256sum failed: {proc.stderr!r}")
    return proc.stdout.decode("ascii").split()[0]


def _install_hash_driver(tmp: pathlib.Path) -> pathlib.Path:
    src = ROOT / "selfhost" / "hash.kr"
    if not src.is_file():
        raise AssertionError("selfhost/hash.kr is missing")
    shutil.copy2(src, tmp / "hash.kr")
    driver = tmp / "hash_driver.kr"
    driver.write_text(
        """
mod hash;

fn hash_str(s: str) -> str {
    let mut st: hash::Sha256 = hash::init();
    hash::update_str(&mut st, s);
    hash::finish(st)
}

fn main() -> i32 {
    print_str(hash_str(""));
    print_str(hash_str("abc"));
    print_str(hash_str("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"));
    print_str(hash_str("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"));
    print_str(hash_str("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456"));

    let mut inc: hash::Sha256 = hash::init();
    hash::update_str(&mut inc, "a");
    hash::update_str(&mut inc, "bc");
    print_str(hash::finish(inc));

    let mut mid: hash::Sha256 = hash::init();
    hash::update_str(&mut mid, "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcde");
    let mut left: hash::Sha256 = hash::clone(&mid);
    let mut right: hash::Sha256 = hash::clone(&mid);
    hash::update_str(&mut left, "fXXX");
    hash::update_str(&mut right, "fYYY");
    print_str(hash::finish(left));
    print_str(hash::finish(right));

    let mut buf_st: hash::Sha256 = hash::init();
    let mut payload: Buf = buf_new();
    buf_push(&mut payload, 97);
    buf_push(&mut payload, 98);
    buf_push(&mut payload, 99);
    hash::update_buf(&mut buf_st, &payload, 0, 3);
    print_str(hash::finish(buf_st));
    0
}
""".lstrip(),
        encoding="utf-8",
    )
    return driver


def test_hash_sha256_fips_vectors_and_clone(tmp: pathlib.Path) -> None:
    driver = _install_hash_driver(tmp)
    out = tmp / "hash-driver"
    built = _run(
        [
            KRAIT,
            "build",
            str(driver),
            "--unproved",
            "--debug",
            LINK_FLAG,
            *TARGET_ARGS,
            "-o",
            str(out),
        ],
        timeout=90.0,
    )
    assert_ok(built, "hash driver build")
    ran = _run([str(out)], timeout=30.0, cwd=tmp)
    if ran.returncode != 0:
        raise AssertionError(f"hash driver exited {ran.returncode}\n{ran.stdout}\n{ran.stderr}")
    digest = ran.stdout.strip()
    if len(digest) != 64 * 9:
        raise AssertionError(f"expected 9 SHA-256 hex digests, got {len(digest)} chars: {ran.stdout!r}")
    got = [digest[i : i + 64] for i in range(0, len(digest), 64)]
    wants = [
        _sha256sum(b""),
        _sha256sum(b"abc"),
        _sha256sum(MSG_448.encode("ascii")),
        _sha256sum(MSG_64.encode("ascii")),
        _sha256sum(MSG_119.encode("ascii")),
        _sha256sum(b"abc"),
        _sha256sum(b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdefXXX"),
        _sha256sum(b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdefYYY"),
        _sha256sum(b"abc"),
    ]
    if got != wants:
        raise AssertionError(f"SHA-256 mismatch\ngot={got}\nwant={wants}")
    if wants[0] != FIPS_EMPTY or wants[1] != FIPS_ABC or wants[2] != FIPS_448:
        raise AssertionError("sha256sum drifted from FIPS 180-4 vectors")
    if len(MSG_64) != 64 or len(MSG_119) != 119:
        raise AssertionError("multi-block fixture lengths drifted")
    if _sha256_hex(b"abc") != FIPS_ABC:
        raise AssertionError("hashlib drifted from FIPS abc vector")


def _spy_dir(tmp: pathlib.Path, names: tuple[str, ...]) -> tuple[pathlib.Path, dict[str, pathlib.Path]]:
    bindir = tmp / "spy-bin"
    bindir.mkdir()
    markers: dict[str, pathlib.Path] = {}
    for name in names:
        real = shutil.which(name)
        if real is None:
            continue
        marker = tmp / f"spy-{name}.pid"
        markers[name] = marker
        script = bindir / name
        script.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$$\" >> {shlex.quote(str(marker))}\n"
            f"exec {shlex.quote(real)} \"$@\"\n",
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        if not marker.exists() and not marker.is_symlink():
            pass
    return bindir, markers


def _temps(cache: pathlib.Path, out: pathlib.Path) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    roots = [cache, out.parent]
    for root in roots:
        if not root.exists():
            continue
        found.extend(root.glob("**/*.sha"))
        found.extend(root.glob("**/*.stage*"))
        found.extend(root.glob("**/*.jobs.sh"))
        found.extend(root.glob("**/*.c.u*.c"))
        prefix = pathlib.Path(str(out) + ".c").name + ".u"
        for path in pathlib.Path(str(out) + ".c").parent.glob(prefix + "*"):
            name = path.name
            if name.endswith((".c", ".sha", ".jobs.sh")) or ".stage" in name:
                found.append(path)
    # Unique while preserving order.
    seen: set[pathlib.Path] = set()
    uniq: list[pathlib.Path] = []
    for path in found:
        if path not in seen:
            seen.add(path)
            uniq.append(path)
    return uniq


def test_objcache_warm_hit_skips_hash_and_rm_subprocesses(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "warm.kr", SRC)
    cache = tmp / "warm-cache"
    out = tmp / "warm-bin"
    cold = _build(src, out, cache)
    assert_ok(cold, "cold cache fill")
    bindir, markers = _spy_dir(tmp, ("sha256sum", "shasum", "rm"))
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    warm_out = tmp / "warm-bin-2"
    warm = _build(src, warm_out, cache, env)
    assert_ok(warm, "warm cache rebuild")
    invoked = [name for name, marker in markers.items() if marker.exists() or marker.is_symlink()]
    if invoked:
        raise AssertionError(f"100% cache-hit rebuild invoked {invoked}")
    leftovers = _temps(cache, warm_out)
    if leftovers:
        raise AssertionError(f"warm rebuild left temps: {leftovers}")
    ran = _run([str(warm_out)], timeout=10.0)
    if ran.returncode != 0:
        raise AssertionError(f"warm binary exited {ran.returncode}\n{ran.stderr}")


def test_objcache_hash_invalidates_on_preamble_body_opt_target(tmp: pathlib.Path) -> None:
    src_path = tmp / "inv.kr"
    write_file(src_path, SRC)
    cache = tmp / "inv-cache"
    first = _build(str(src_path), tmp / "inv-bin", cache)
    assert_ok(first, "invalidation cold build")
    before = {path.name: path.stat().st_mtime for path in (cache / "obj").glob("*.o")}
    if len(before) < 3:
        raise AssertionError(f"expected per-function objects, got {sorted(before)}")

    write_file(
        src_path,
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn mul(a: i32, b: i32) -> i32 { b * a }\n"
        "fn main() -> i32 {\n"
        "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
        "}\n",
    )
    body = _build(str(src_path), tmp / "inv-bin-body", cache)
    assert_ok(body, "function body change")
    after_body = {path.name for path in (cache / "obj").glob("*.o")}
    if after_body == set(before):
        raise AssertionError("function body change reused every cache object")

    opt_cache = tmp / "inv-opt"
    debug = _build(str(src_path), tmp / "inv-debug", opt_cache)
    assert_ok(debug, "debug opt build")
    debug_objs = {path.name for path in (opt_cache / "obj").glob("*.o")}
    release = _run(
        [
            KRAIT,
            "build",
            str(src_path),
            "--unproved",
            "--release",
            LINK_FLAG,
            *TARGET_ARGS,
            "--cache-dir",
            str(opt_cache),
            "-o",
            str(tmp / "inv-release"),
        ]
    )
    assert_ok(release, "release opt build")
    release_objs = {path.name for path in (opt_cache / "obj").glob("*.o")} - debug_objs
    if not release_objs:
        raise AssertionError("release rebuild wrote no new cache objects")
    if debug_objs & release_objs:
        raise AssertionError("opt-level change reused object hashes")

    if TARGET_ARGS:
        other = tmp / "inv-target"
        host = _build(str(src_path), tmp / "inv-host", other)
        assert_ok(host, "host target build")
        host_objs = {path.name for path in (other / "obj").glob("*.o")}
        crossed = _run(
            [
                KRAIT,
                "build",
                str(src_path),
                "--unproved",
                "--debug",
                LINK_FLAG,
                "--target",
                "linux-amd64" if "linux-arm64" in TARGET_ARGS else "linux-arm64",
                "--cache-dir",
                str(other),
                "-o",
                str(tmp / "inv-cross"),
            ],
            timeout=90.0,
        )
        if crossed.returncode == 0:
            cross_objs = {path.name for path in (other / "obj").glob("*.o")}
            if host_objs & cross_objs:
                raise AssertionError("target change reused object hashes")

    pre_cache = tmp / "inv-pre-cache"
    pre_src = tmp / "inv-pre.kr"
    write_file(
        pre_src,
        "fn id(x: i32) -> i32 { x }\n"
        "fn main() -> i32 { if id(0) == 0 { 0 } else { 1 } }\n",
    )
    first_pre = _build(str(pre_src), tmp / "inv-pre-bin", pre_cache)
    assert_ok(first_pre, "preamble baseline build")
    before_pre = {path.name for path in (pre_cache / "obj").glob("*.o")}
    write_file(
        pre_src,
        "fn id(x: i32) -> i32 { x }\n"
        "fn note() -> i32 { print_str(\"preamble-salt\"); 0 }\n"
        "fn main() -> i32 { if id(0) == 0 { 0 } else { 1 } }\n",
    )
    changed_pre = _build(str(pre_src), tmp / "inv-pre-bin-2", pre_cache)
    assert_ok(changed_pre, "preamble change rebuild")
    after_pre = {path.name for path in (pre_cache / "obj").glob("*.o")}
    fresh = after_pre - before_pre
    # note is new, and id/main must miss because the preamble gained a string literal.
    if len(fresh) < 3:
        raise AssertionError(
            f"preamble change reused previous cache objects; new={sorted(fresh)}"
        )


def _failing_clang(tmp: pathlib.Path) -> pathlib.Path:
    bindir = tmp / "failing-clang"
    bindir.mkdir()
    script = bindir / "clang"
    script.write_text(
        "#!/bin/sh\n"
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-o\" ]; then out=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "if [ -n \"$out\" ]; then printf PARTIAL-OBJECT > \"$out\"; fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    marker = tmp / "failing-clang.pid"
    spy = bindir / "clang"
    spy.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$$\" >> {shlex.quote(str(marker))}\n"
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-o\" ]; then out=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "if [ -n \"$out\" ]; then printf PARTIAL-OBJECT > \"$out\"; fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    spy.chmod(0o755)
    return bindir


def test_objcache_single_and_multi_miss_and_clang_fail(tmp: pathlib.Path) -> None:
    one = write_file(tmp / "one.kr", SRC_ONE)
    cache1 = tmp / "one-cache"
    built = _build(one, tmp / "one-bin", cache1)
    assert_ok(built, "n==1 cold build")
    leftovers = _temps(cache1, tmp / "one-bin")
    if leftovers:
        raise AssertionError(f"n==1 cold left temps: {leftovers}")

    many = write_file(tmp / "many.kr", SRC)
    cache_n = tmp / "many-cache"
    env = os.environ.copy()
    env["KRAIT_JOBS"] = "2"
    built_n = _build(many, tmp / "many-bin", cache_n, env)
    assert_ok(built_n, "n>1 cold build")
    leftovers_n = _temps(cache_n, tmp / "many-bin")
    if leftovers_n:
        raise AssertionError(f"n>1 cold left temps: {leftovers_n}")

    fail_dir = _failing_clang(tmp)
    env_fail = os.environ.copy()
    env_fail["PATH"] = f"{fail_dir}{os.pathsep}{env_fail.get('PATH', '')}"
    failed = _build(many, tmp / "fail-bin", tmp / "fail-cache", env_fail)
    if failed.returncode == 0:
        raise AssertionError("failing clang should fail the rebuild")
    marker = tmp / "failing-clang.pid"
    if not marker.exists() and not marker.is_symlink():
        raise AssertionError("failing clang spy was not invoked")
    fail_left = _temps(tmp / "fail-cache", tmp / "fail-bin")
    fail_left += list((tmp / "fail-cache").glob("**/*.stage*")) if (tmp / "fail-cache").exists() else []
    if fail_left:
        raise AssertionError(f"clang failure leaked temps: {fail_left}")
    cached = list((tmp / "fail-cache" / "obj").glob("*.o")) if (tmp / "fail-cache" / "obj").is_dir() else []
    poisoned = [path.name for path in cached if path.read_bytes() == b"PARTIAL-OBJECT"]
    if poisoned:
        raise AssertionError(f"partial objects published: {poisoned}")


def test_objcache_concurrent_shared_cache_quoted_paths(tmp: pathlib.Path) -> None:
    quoted = tmp / "quote dir's"
    quoted.mkdir()
    src = write_file(quoted / "c.kr", SRC)
    cache = quoted / "shared cache"
    env = os.environ.copy()
    env["KRAIT_JOBS"] = "2"

    def one(idx: int) -> subprocess.CompletedProcess[str]:
        return _build(src, quoted / f"bin{idx}", cache, env, timeout=90.0)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, range(4)))
    for idx, built in enumerate(results):
        assert_ok(built, f"quoted concurrent build {idx}")
        ran = _run([str(quoted / f"bin{idx}")], timeout=10.0)
        if ran.returncode != 0:
            raise AssertionError(f"quoted concurrent binary {idx} exited {ran.returncode}")
    leftovers = _temps(cache, quoted / "bin0")
    leftovers += list(cache.glob("**/*.stage*")) if cache.exists() else []
    if leftovers:
        raise AssertionError(f"concurrent quoted rebuild left temps: {leftovers}")


def test_objcache_krait_jobs_boundaries(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "jobs.kr", SRC)
    cases = ("", "0", "-1", "abc", "99999999999999999999", "1", "32")
    for idx, value in enumerate(cases):
        env = os.environ.copy()
        env["KRAIT_JOBS"] = value
        cache = tmp / f"jobs-cache-{idx}"
        built = _build(src, tmp / f"jobs-bin-{idx}", cache, env)
        assert_ok(built, f"KRAIT_JOBS={value!r} build")
        ran = _run([str(tmp / f"jobs-bin-{idx}")], timeout=10.0)
        if ran.returncode != 0:
            raise AssertionError(f"KRAIT_JOBS={value!r} binary exited {ran.returncode}")
        leftovers = _temps(cache, tmp / f"jobs-bin-{idx}")
        if leftovers:
            raise AssertionError(f"KRAIT_JOBS={value!r} left temps: {leftovers}")


def test_objcache_keys_match_sha256sum_of_unit_bytes(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "keys.kr", SRC)
    cache = tmp / "keys-cache"
    bindir = tmp / "hash-clang"
    bindir.mkdir()
    real = shutil.which("clang")
    if real is None:
        raise AssertionError("clang is required")
    marker = tmp / "unit-hashes.txt"
    spy = bindir / "clang"
    spy.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$$\" >> {shlex.quote(str(tmp / 'hash-clang.pid'))}\n"
        "src=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-c\" ]; then src=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "if [ -n \"$src\" ] && [ -f \"$src\" ]; then\n"
        f"  sha256sum \"$src\" >> {shlex.quote(str(marker))}\n"
        "fi\n"
        f"exec {shlex.quote(real)} \"$@\"\n",
        encoding="utf-8",
    )
    spy.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    built = _build(src, tmp / "keys-bin", cache, env)
    assert_ok(built, "cache-key cold build")
    pidfile = tmp / "hash-clang.pid"
    if not pidfile.exists() and not pidfile.is_symlink():
        raise AssertionError("clang spy was not invoked on the cold miss path")
    if not marker.is_file():
        raise AssertionError("clang spy recorded no unit hashes")
    want = {
        line.split()[0]
        for line in marker.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    got = {path.stem for path in (cache / "obj").glob("*.o")}
    if not want:
        raise AssertionError("sha256sum produced no unit digests")
    if got != want:
        raise AssertionError(
            "cache object names must match sha256sum of header+preamble+function bytes\n"
            f"got={sorted(got)}\nwant={sorted(want)}"
        )
    for digest in want:
        if len(digest) != 64 or digest != digest.lower():
            raise AssertionError(f"non-canonical digest {digest!r}")


def test_objcache_single_miss_incremental_rebuild(tmp: pathlib.Path) -> None:
    src_path = tmp / "incr.kr"
    write_file(src_path, SRC)
    cache = tmp / "incr-cache"
    cold = _build(str(src_path), tmp / "incr-cold", cache)
    assert_ok(cold, "incremental baseline")
    write_file(
        src_path,
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn mul(a: i32, b: i32) -> i32 { b * a }\n"
        "fn main() -> i32 {\n"
        "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
        "}\n",
    )
    report = tmp / "incr-telemetry.txt"
    rebuilt = _run(
        [
            KRAIT,
            "build",
            str(src_path),
            "--unproved",
            "--debug",
            "--telemetry",
            "--telemetry-out",
            str(report),
            LINK_FLAG,
            *TARGET_ARGS,
            "--cache-dir",
            str(cache),
            "-o",
            str(tmp / "incr-bin"),
        ]
    )
    assert_ok(rebuilt, "n==1 incremental rebuild")
    text = report.read_text(encoding="utf-8")
    if "misses=1" not in text:
        raise AssertionError(f"expected a single cache miss, got {text}")
    leftovers = _temps(cache, tmp / "incr-bin")
    if leftovers:
        raise AssertionError(f"n==1 incremental rebuild left temps: {leftovers}")
    ran = _run([str(tmp / "incr-bin")], timeout=10.0)
    if ran.returncode != 0:
        raise AssertionError(f"incremental binary exited {ran.returncode}\n{ran.stderr}")


def test_objcache_source_uses_in_memory_sha256(tmp: pathlib.Path) -> None:
    source = (ROOT / "selfhost" / "objcache.kr").read_text(encoding="utf-8")
    hash_src = ROOT / "selfhost" / "hash.kr"
    if not hash_src.is_file():
        raise AssertionError("selfhost/hash.kr is missing")
    text = hash_src.read_text(encoding="utf-8")
    if "4294967296" not in text:
        raise AssertionError("hash.kr must wrap 32-bit words with % 4294967296")
    for banned in ("sha256sum", "shasum", "fnv", "FNV"):
        if banned in text:
            raise AssertionError(f"hash.kr must not use {banned}")
    if "hash_smt" in source:
        raise AssertionError("objcache.kr must not call smt_cache::hash_smt")
    if "fn job_limit" in source:
        raise AssertionError("job_limit must move into the worker shell")
    if "mktemp" not in source:
        raise AssertionError("worker publish must still use exclusive mktemp staging")
    _ = tmp
