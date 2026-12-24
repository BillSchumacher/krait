"""SHA-256 object-cache hashing, warm-hit subprocess elision, and job limits.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
import unittest.mock
from concurrent.futures import ThreadPoolExecutor

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS, assert_ok, write_file

_NOFLOCK_TOOLS = ("sh", "cat", "sleep", "printf", "clang", "rmdir", "mkdir", "touch", "rm")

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
    cwd: pathlib.Path | None = None,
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
    return _run(cmd, env=env, timeout=timeout, cwd=cwd)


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
    print_str(hash_str("0123456789abcdef0123456789abcdef0123456789abcdef0123456"));
    print_str(hash_str("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcde"));
    print_str(hash_str("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0"));
    print_str(hash_str("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef01234567"));

    let mut hi: hash::Sha256 = hash::init();
    let mut hib: Buf = buf_new();
    buf_push(&mut hib, 128);
    buf_push(&mut hib, 255);
    buf_push(&mut hib, 0);
    buf_push(&mut hib, 171);
    hash::update_buf(&mut hi, &hib, 0, 4);
    print_str(hash::finish(hi));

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
    if len(digest) != 64 * 14:
        raise AssertionError(f"expected 14 SHA-256 hex digests, got {len(digest)} chars: {ran.stdout!r}")
    got = [digest[i : i + 64] for i in range(0, len(digest), 64)]
    msg55 = b"0123456789abcdef0123456789abcdef0123456789abcdef0123456"
    msg63 = b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcde"
    msg65 = b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0"
    msg120 = b"0123456789abcdef" * 7 + b"01234567"
    wants = [
        _sha256sum(b""),
        _sha256sum(b"abc"),
        _sha256sum(MSG_448.encode("ascii")),
        _sha256sum(MSG_64.encode("ascii")),
        _sha256sum(MSG_119.encode("ascii")),
        _sha256sum(msg55),
        _sha256sum(msg63),
        _sha256sum(msg65),
        _sha256sum(msg120),
        _sha256sum(bytes([128, 255, 0, 171])),
        _sha256sum(b"abc"),
        _sha256sum(b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdefXXX"),
        _sha256sum(b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdefYYY"),
        _sha256sum(b"abc"),
    ]
    if len(msg55) != 55 or len(msg63) != 63 or len(msg65) != 65 or len(msg120) != 120:
        raise AssertionError("boundary fixture lengths drifted")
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


def _listing(root: pathlib.Path) -> set[str]:
    if not root.exists():
        return set()
    return {str(path.relative_to(root)) for path in root.rglob("*")}


def _temps(cache: pathlib.Path, out: pathlib.Path) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    roots = [cache, out.parent]
    suffixes = (".c", ".sha", ".jobs.sh", ".ok", ".o", ".drop.sh")
    for root in roots:
        if not root.exists():
            continue
        found.extend(root.glob("**/*.sha"))
        found.extend(root.glob("**/*.stage*"))
        found.extend(root.glob("**/*.jobs.sh"))
        found.extend(root.glob("**/*.drop.sh"))
        found.extend(root.glob("**/*.c.u*.c"))
        found.extend(root.glob("**/*.c.u*.ok"))
        found.extend(root.glob("**/*.c.u*.o"))
        prefix = pathlib.Path(str(out) + ".c").name + ".u"
        for path in pathlib.Path(str(out) + ".c").parent.glob(prefix + "*"):
            if path.name.endswith(suffixes) or ".stage" in path.name:
                found.append(path)
    return list(dict.fromkeys(found))


def _unexpected_after(
    before_out: set[str],
    before_cache: set[str],
    cache: pathlib.Path,
    out: pathlib.Path,
) -> list[str]:
    allowed_out = {out.name, out.name + ".c", out.name + ".c.rt.c"}
    try:
        cache_prefix = str(cache.relative_to(out.parent))
    except ValueError:
        cache_prefix = ""
    unexpected = [
        name
        for name in sorted((_listing(out.parent) - before_out) - allowed_out)
        if not cache_prefix or (name != cache_prefix and not name.startswith(cache_prefix + "/"))
    ]
    for rel in sorted(_listing(cache) - before_cache):
        if rel == "obj" or (rel.startswith("obj/") and rel.endswith(".o") and "/" not in rel[4:]):
            continue
        unexpected.append(f"cache:{rel}")
    return unexpected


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


def _assert_opt_invalidation(tmp: pathlib.Path, src_path: pathlib.Path) -> None:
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


def _hash_clang_spy(tmp: pathlib.Path) -> pathlib.Path:
    bindir = tmp / "inv-clang"
    bindir.mkdir()
    real = shutil.which("clang")
    if real is None:
        raise AssertionError("clang is required")
    spy = bindir / "clang"
    spy.write_text(
        "#!/bin/sh\n"
        "src=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-c\" ]; then src=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "if [ -n \"$src\" ] && [ -f \"$src\" ]; then\n"
        f"  if [ -n \"$KRAIT_HASH_LOG\" ]; then sha256sum \"$src\" >> \"$KRAIT_HASH_LOG\"; fi\n"
        "fi\n"
        f"exec {shlex.quote(real)} \"$@\"\n",
        encoding="utf-8",
    )
    spy.chmod(0o755)
    return bindir


def _assert_target_invalidation(tmp: pathlib.Path, src_path: pathlib.Path) -> None:
    other = tmp / "inv-target"
    host_hashes = tmp / "inv-host-hashes.txt"
    cross_hashes = tmp / "inv-cross-hashes.txt"
    bindir = _hash_clang_spy(tmp)
    env_host = os.environ.copy()
    env_host["PATH"] = f"{bindir}{os.pathsep}{env_host.get('PATH', '')}"
    env_host["KRAIT_HASH_LOG"] = str(host_hashes)
    host = _build(str(src_path), tmp / "inv-host", other, env_host)
    assert_ok(host, "host target build")
    env_cross = os.environ.copy()
    env_cross["PATH"] = f"{bindir}{os.pathsep}{env_cross.get('PATH', '')}"
    env_cross["KRAIT_HASH_LOG"] = str(cross_hashes)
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
        env=env_cross,
        timeout=90.0,
    )
    if not host_hashes.is_file() or not cross_hashes.is_file():
        raise AssertionError(
            "cross-target rebuild did not compile units; "
            f"exit={crossed.returncode} stderr={crossed.stderr!r}"
        )
    host_keys = {line.split()[0] for line in host_hashes.read_text(encoding="utf-8").splitlines() if line.strip()}
    cross_keys = {line.split()[0] for line in cross_hashes.read_text(encoding="utf-8").splitlines() if line.strip()}
    if not host_keys or not cross_keys:
        raise AssertionError("target invalidation recorded no unit hashes")
    if host_keys & cross_keys:
        raise AssertionError("target change reused object hashes")


def _assert_preamble_invalidation(tmp: pathlib.Path) -> None:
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
    _assert_opt_invalidation(tmp, src_path)
    _assert_target_invalidation(tmp, src_path)
    _assert_preamble_invalidation(tmp)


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


def _symlink_noflock_tools(bin_noflock: pathlib.Path) -> None:
    """Populate a PATH dir with tool symlinks; skip dangling names already present."""
    bin_noflock.mkdir(exist_ok=True)
    for tool in _NOFLOCK_TOOLS:
        tool_path = shutil.which(tool)
        dest = bin_noflock / tool
        if tool_path and not dest.exists() and not dest.is_symlink():
            os.symlink(tool_path, dest)


def _lock_probe_shells() -> list[str]:
    shells: list[str] = []
    for name in ("dash", "sh", "bash"):
        path = shutil.which(name)
        if path and path not in shells:
            shells.append(path)
    if not shells:
        raise AssertionError("no /bin/sh-compatible shell found for lock probes")
    return shells


def _posix_clamp_u63_shell_fn() -> str:
    """POSIX /bin/sh helper: digits only, strip leading zeros, reject 0 and 19+ digits.

    Accepted values are 1..10^18-1 (at most 18 digits), safely below signed 64-bit
    ``[`` range (2^63-1). Empty, non-digit, ``0``, and overflow inputs fall back to
    the caller-supplied default so dash/bash never see an Illegal number.
    """
    return (
        "clamp_u63() {\n"
        "  # Usage: clamp_u63 RAW DEFAULT → prints a safe positive decimal.\n"
        '  _cu_v=$1\n'
        '  _cu_d=$2\n'
        '  case "$_cu_v" in\n'
        "    ''|*[!0-9]*)\n"
        '      printf \'%s\\n\' "$_cu_d"\n'
        "      return\n"
        "      ;;\n"
        "  esac\n"
        '  while [ "${#_cu_v}" -gt 1 ]; do\n'
        '    case "$_cu_v" in\n'
        "      0*) _cu_v=${_cu_v#0} ;;\n"
        "      *) break ;;\n"
        "    esac\n"
        "  done\n"
        '  if [ "$_cu_v" = 0 ] || [ "${#_cu_v}" -gt 18 ]; then\n'
        '    printf \'%s\\n\' "$_cu_d"\n'
        "    return\n"
        "  fi\n"
        '  printf \'%s\\n\' "$_cu_v"\n'
        "}\n"
    )


def _wait_stub_nonblocking(
    proc: subprocess.Popen[bytes],
    *,
    timeout: float,
    label: str,
) -> int:
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _killpg_best_effort(proc.pid, signal.SIGKILL)
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
        raise AssertionError(f"{label} did not exit within {timeout}s") from exc


def _killpg_best_effort(pid: int, sig: int) -> None:
    """Send sig to a process group; tolerate ESRCH / XNU EPERM on empty groups."""
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _hold_lock_loop() -> str:
    """Hold after ready with short foreground sleeps so TERM is not deferred 30s.

    Background `sleep 30 &` races: SIGTERM between fork and execve can leave
    sleep alive for 30s. A 0.1s foreground sleep is reaped before the trap exits.
    """
    return (
        "printf 'ready\\n'\n"
        "while :; do sleep 0.1; done\n"
    )


def _assert_process_group_gone(pgid: int, label: str, *, timeout: float = 1.0) -> None:
    """Fail if any member of pgid is still alive; EPERM/ESRCH mean the group is empty."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return
        if time.monotonic() >= deadline:
            _killpg_best_effort(pgid, signal.SIGKILL)
            raise AssertionError(f"{label}: surviving child processes in pgid {pgid}")
        time.sleep(0.01)


def _clang_lock_shell_preamble(
    lockdir: pathlib.Path, *, default_lock_iters: int = 2000
) -> str:
    """mkdir-based mutex with ownership tracking; portable across dash and bash."""
    if default_lock_iters < 1 or default_lock_iters >= 10**18:
        raise AssertionError(
            f"default_lock_iters must be in 1..10^18-1, got {default_lock_iters}"
        )
    return (
        f"lockdir={shlex.quote(str(lockdir))}\n"
        f"{_posix_clamp_u63_shell_fn()}"
        "held_lock=0\n"
        "cleanup() {\n"
        '  if [ "$held_lock" = 1 ]; then\n'
        "    held_lock=0\n"
        '    rmdir "$lockdir" 2>/dev/null || true\n'
        "  fi\n"
        "}\n"
        "trap cleanup EXIT\n"
        "trap 'trap - EXIT; cleanup; exit 130' INT\n"
        "trap 'trap - EXIT; cleanup; exit 143' TERM\n"
        "acquire_lock() {\n"
        "  iters=0\n"
        f'  max_iters=$(clamp_u63 "${{KRAIT_TEST_LOCK_ITERS:-}}" {default_lock_iters})\n'
        '  while ! mkdir "$lockdir" 2>/dev/null; do\n'
        "    sleep 0.005\n"
        "    iters=$((iters+1))\n"
        '    if [ "$iters" -ge "$max_iters" ]; then\n'
        '      printf \'%s\\n\' "acquire_lock: timed out waiting for $lockdir" >&2\n'
        "      exit 1\n"
        "    fi\n"
        "  done\n"
        "  held_lock=1\n"
        "}\n"
        "release_lock() {\n"
        '  if [ "$held_lock" = 1 ]; then\n'
        "    held_lock=0\n"
        '    rmdir "$lockdir" 2>/dev/null || true\n'
        "  fi\n"
        "}\n"
    )


def _concurrency_clang(tmp: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    bindir = tmp / "conc-clang"
    bindir.mkdir()
    real = shutil.which("clang")
    if real is None:
        raise AssertionError("clang is required")
    log = tmp / "clang-overlap.log"
    lockdir = tmp / "clang-overlap.lock"
    curfile = tmp / "clang-overlap.log.cur"
    barrier_dir = tmp / "clang-barrier"
    barrier_dir.mkdir(exist_ok=True)
    spy = bindir / "clang"
    spy.write_text(
        "#!/bin/sh\n"
        f"log={shlex.quote(str(log))}\n"
        f"{_clang_lock_shell_preamble(lockdir)}"
        f"curfile={shlex.quote(str(curfile))}\n"
        f"barrier_dir={shlex.quote(str(barrier_dir))}\n"
        f"real={shlex.quote(real)}\n"
        "count_arrived() {\n"
        '  set -- "$barrier_dir"/arrived_*\n'
        '  if [ -f "$1" ]; then count=$#; else count=0; fi\n'
        "}\n"
        "compile=0\n"
        'for arg in "$@"; do\n'
        '  if [ "$arg" = "-c" ]; then compile=1; fi\n'
        "done\n"
        'if [ "$compile" = 1 ]; then\n'
        '  jobs=$(clamp_u63 "${KRAIT_JOBS:-}" 1)\n'
        "  acquire_lock\n"
        "  cur=0\n"
        '  if [ -f "$curfile" ]; then cur=$(cat "$curfile"); fi\n'
        "  cur=$((cur+1))\n"
        '  printf \'%s\\n\' "$cur" > "$curfile"\n'
        '  printf \'start %s\\n\' "$cur" >> "$log"\n'
        '  if [ "$jobs" -ge 2 ] && [ ! -f "$barrier_dir/done" ]; then\n'
        '    mkdir -p "$barrier_dir"\n'
        '    touch "$barrier_dir/arrived_$$"\n'
        "    count_arrived\n"
        '    if [ "$count" -ge 2 ]; then\n'
        '      touch "$barrier_dir/released"\n'
        '      touch "$barrier_dir/done"\n'
        "    fi\n"
        "  fi\n"
        "  release_lock\n"
        # Bounded wait (~10s): a lone KRAIT_JOBS>=2 compile must not deadlock.
        '  if [ "$jobs" -ge 2 ] && [ ! -f "$barrier_dir/released" ]; then\n'
        "    iters=0\n"
        '    while [ ! -f "$barrier_dir/released" ] && [ "$iters" -lt 2000 ]; do\n'
        "      sleep 0.005\n"
        "      iters=$((iters+1))\n"
        "    done\n"
        "  fi\n"
        '  "$real" "$@"\n'
        "  st=$?\n"
        "  acquire_lock\n"
        '  cur=$(cat "$curfile")\n'
        "  cur=$((cur-1))\n"
        '  printf \'%s\\n\' "$cur" > "$curfile"\n'
        '  printf \'end %s\\n\' "$cur" >> "$log"\n'
        "  release_lock\n"
        "  exit $st\n"
        "fi\n"
        'exec "$real" "$@"\n',
        encoding="utf-8",
    )
    spy.chmod(0o755)
    return bindir, log


def _max_overlap(log: pathlib.Path) -> int:
    peak = 0
    if not log.is_file():
        return 0
    for line in log.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "start":
            peak = max(peak, int(parts[1]))
    return peak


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

    bindir, log = _concurrency_clang(tmp)
    env1 = os.environ.copy()
    env1["PATH"] = f"{bindir}{os.pathsep}{env1.get('PATH', '')}"
    env1["KRAIT_JOBS"] = "1"
    built1 = _build(src, tmp / "jobs-par-1", tmp / "jobs-par-cache-1", env1, timeout=90.0)
    assert_ok(built1, "KRAIT_JOBS=1 parallel probe")
    if _max_overlap(log) != 1:
        raise AssertionError(f"KRAIT_JOBS=1 ran with overlap {_max_overlap(log)}")

    log.unlink(missing_ok=True)
    (tmp / "clang-overlap.log.cur").unlink(missing_ok=True)
    shutil.rmtree(tmp / "clang-barrier", ignore_errors=True)
    shutil.rmtree(tmp / "clang-overlap.lock", ignore_errors=True)
    env2 = os.environ.copy()
    env2["PATH"] = f"{bindir}{os.pathsep}{env2.get('PATH', '')}"
    env2["KRAIT_JOBS"] = "2"
    built2 = _build(src, tmp / "jobs-par-2", tmp / "jobs-par-cache-2", env2, timeout=90.0)
    assert_ok(built2, "KRAIT_JOBS=2 parallel probe")
    if _max_overlap(log) < 2:
        raise AssertionError(f"KRAIT_JOBS=2 did not overlap clang jobs: {_max_overlap(log)}")


def test_objcache_concurrency_stub_barrier_coordinates_overlap(tmp: pathlib.Path) -> None:
    """Exercise `_concurrency_clang`'s arrival barrier directly (not `krait`).

    Invokes the clang spy stub with `-c` workers. Guards the stub's KRAIT_JOBS>=2
    arrival barrier (including a barrier-disabled mutation path via overlap).
    `test_objcache_krait_jobs_boundaries` is the counterpart that drives `krait`
    itself for real concurrency boundaries.
    """
    bindir, log = _concurrency_clang(tmp)
    spy = bindir / "clang"
    src_a = tmp / "a.c"
    src_b = tmp / "b.c"
    src_c = tmp / "c.c"
    src_a.write_text("int a(void) { return 1; }\n", encoding="utf-8")
    src_b.write_text("int b(void) { return 2; }\n", encoding="utf-8")
    src_c.write_text("int c(void) { return 3; }\n", encoding="utf-8")

    env1 = os.environ.copy()
    env1["PATH"] = f"{bindir}{os.pathsep}{env1.get('PATH', '')}"
    env1["KRAIT_JOBS"] = "1"
    p1 = subprocess.run(
        [str(spy), "-c", str(src_a), "-o", str(tmp / "a.o")],
        check=False,
        env=env1,
        capture_output=True,
        text=True,
    )
    assert_ok(p1, "KRAIT_JOBS=1 worker a")
    p2 = subprocess.run(
        [str(spy), "-c", str(src_b), "-o", str(tmp / "b.o")],
        check=False,
        env=env1,
        capture_output=True,
        text=True,
    )
    assert_ok(p2, "KRAIT_JOBS=1 worker b")
    if _max_overlap(log) != 1:
        raise AssertionError(f"KRAIT_JOBS=1 unexpected overlap: {_max_overlap(log)}")

    log.unlink(missing_ok=True)
    (tmp / "clang-overlap.log.cur").unlink(missing_ok=True)
    shutil.rmtree(tmp / "clang-barrier", ignore_errors=True)
    shutil.rmtree(tmp / "clang-overlap.lock", ignore_errors=True)

    env2 = os.environ.copy()
    env2["PATH"] = f"{bindir}{os.pathsep}{env2.get('PATH', '')}"
    env2["KRAIT_JOBS"] = "2"
    w1 = subprocess.Popen([str(spy), "-c", str(src_a), "-o", str(tmp / "a2.o")], env=env2)
    time.sleep(0.35)
    w2 = subprocess.Popen([str(spy), "-c", str(src_b), "-o", str(tmp / "b2.o")], env=env2)
    st1 = w1.wait(timeout=10.0)
    st2 = w2.wait(timeout=10.0)
    if st1 != 0 or st2 != 0:
        raise AssertionError(f"concurrent workers failed: {st1}, {st2}")

    w3 = subprocess.run(
        [str(spy), "-c", str(src_c), "-o", str(tmp / "c2.o")],
        check=False,
        env=env2,
        timeout=10.0,
        capture_output=True,
        text=True,
    )
    assert_ok(w3, "subsequent batch compile")

    if _max_overlap(log) < 2:
        raise AssertionError(f"KRAIT_JOBS=2 did not overlap: {_max_overlap(log)}")

    # Prior KRAIT_JOBS=2 workers leave barrier_dir/released (+ done). Clear them so
    # the noflock probe still exercises the arrival wait unless KRAIT_JOBS is pinned.
    shutil.rmtree(tmp / "clang-barrier", ignore_errors=True)
    (tmp / "clang-barrier").mkdir(exist_ok=True)

    bin_noflock = tmp / "noflock"
    _symlink_noflock_tools(bin_noflock)
    env_noflock = os.environ.copy()
    env_noflock["PATH"] = f"{bindir}{os.pathsep}{bin_noflock}"
    # Pin to 1: an inherited KRAIT_JOBS>=2 would wait ~10s on the arrival barrier
    # for a second compile that never comes, racing timeout=10.0.
    env_noflock["KRAIT_JOBS"] = "1"
    p_noflock = subprocess.run(
        [str(spy), "-c", str(src_a), "-o", str(tmp / "a_noflock.o")],
        check=False,
        env=env_noflock,
        capture_output=True,
        text=True,
        timeout=10.0,
    )
    assert_ok(p_noflock, "stub without flock")
    if "flock: not found" in p_noflock.stderr:
        raise AssertionError("stub emitted flock: not found")


def test_concurrency_clang_timeout_preserves_unowned_lock(tmp: pathlib.Path) -> None:
    """Lock timeout must fail closed without removing another process's $lockdir."""
    bindir, _log = _concurrency_clang(tmp)
    spy = bindir / "clang"
    lockdir = tmp / "clang-overlap.lock"
    lockdir.mkdir()
    src = tmp / "timeout.c"
    src.write_text("int timeout_unit(void) { return 0; }\n", encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    env["KRAIT_JOBS"] = "1"
    env["KRAIT_TEST_LOCK_ITERS"] = "20"
    err_path = tmp / "timeout.err"
    with err_path.open("wb") as err_f:
        proc = subprocess.Popen(
            [str(spy), "-c", str(src), "-o", str(tmp / "timeout.o")],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=err_f,
            start_new_session=True,
        )
        st = _wait_stub_nonblocking(proc, timeout=5.0, label="lock-timeout stub")
    if st == 0:
        raise AssertionError("acquire_lock timeout must exit non-zero")
    if not lockdir.is_dir():
        raise AssertionError("unowned lockdir was removed after acquire_lock timeout")
    err_text = err_path.read_text(encoding="utf-8", errors="replace")
    if "timed out" not in err_text.lower():
        raise AssertionError(f"expected lock-timeout diagnostic, got {err_text!r}")


def test_concurrency_clang_signal_preserves_unowned_lock(
    tmp: pathlib.Path, *, _signal_fn=_killpg_best_effort
) -> None:
    """INT/TERM must not rmdir a $lockdir the stub never acquired (dash+bash)."""
    src = tmp / "sig.c"
    src.write_text("int sig_unit(void) { return 0; }\n", encoding="utf-8")
    for shell in _lock_probe_shells():
        work = tmp / f"sig-{pathlib.Path(shell).name}"
        work.mkdir()
        bindir, _log = _concurrency_clang(work)
        spy = bindir / "clang"
        lockdir = work / "clang-overlap.lock"
        lockdir.mkdir()
        env = os.environ.copy()
        env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
        env["KRAIT_JOBS"] = "1"
        env["KRAIT_TEST_LOCK_ITERS"] = "2000"
        for sig, expect in ((signal.SIGTERM, 143), (signal.SIGINT, 130)):
            if not lockdir.is_dir():
                lockdir.mkdir()
            proc = subprocess.Popen(
                [shell, str(spy), "-c", str(src), "-o", str(work / f"{sig.name}.o")],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            time.sleep(0.1)
            if proc.poll() is not None:
                raise AssertionError(
                    f"{shell} stub exited early ({proc.returncode}) before {sig.name}"
                )
            # Signal the process group: a lone kill(shell) may not interrupt a
            # blocked child wait, while killpg reaches the shell trap path.
            # Retry periodically to tolerate Darwin XNU fork/exec signal delivery races.
            deadline = time.monotonic() + 3.0
            st = None
            while time.monotonic() < deadline:
                _signal_fn(proc.pid, sig)
                try:
                    st = proc.wait(timeout=0.05)
                    break
                except subprocess.TimeoutExpired:
                    pass
            if st is None:
                _killpg_best_effort(proc.pid, signal.SIGKILL)
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
                raise AssertionError(f"{shell} after {sig.name} did not exit within 3.0s")
            # Prefer trap statuses 143/130; accept 128+sig / negative when the
            # kernel delivers the signal before the trap can exit explicitly.
            ok_status = {expect, -int(sig), 128 + int(sig)}
            if st == 0:
                raise AssertionError(f"{shell} exited 0 on {sig.name}")
            if st not in ok_status:
                raise AssertionError(
                    f"{shell} status {st} on {sig.name}, expected one of {sorted(ok_status)}"
                )
            if not lockdir.is_dir():
                raise AssertionError(
                    f"{shell} removed unowned lockdir on {sig.name} (status={st})"
                )


def test_concurrency_clang_signal_retries_on_dropped_signal(tmp: pathlib.Path) -> None:
    """Signal delivery must retry if the first signal was dropped during subshell spawn."""
    calls = 0

    def drop_first_signal(pid: int, sig: int) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            return
        _killpg_best_effort(pid, sig)

    test_concurrency_clang_signal_preserves_unowned_lock(tmp, _signal_fn=drop_first_signal)



def test_concurrency_clang_owned_lock_cleaned_on_term(tmp: pathlib.Path) -> None:
    """When the stub owns $lockdir, TERM cleanup must release it exactly once."""
    lockdir = tmp / "owned.lock"
    hold = tmp / "hold-lock.sh"
    hold.write_text(
        "#!/bin/sh\n"
        f"{_clang_lock_shell_preamble(lockdir)}"
        "acquire_lock\n"
        f"{_hold_lock_loop()}",
        encoding="utf-8",
    )
    hold.chmod(0o755)
    for shell in _lock_probe_shells():
        shutil.rmtree(lockdir, ignore_errors=True)
        ready = tmp / f"ready-{pathlib.Path(shell).name}"
        ready.unlink(missing_ok=True)
        with ready.open("wb") as out_f:
            proc = subprocess.Popen(
                [shell, str(hold)],
                stdout=out_f,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if ready.is_file() and "ready" in ready.read_text(encoding="utf-8", errors="replace"):
                break
            if proc.poll() is not None:
                break
            time.sleep(0.01)
        if not lockdir.is_dir():
            if proc.poll() is None:
                _killpg_best_effort(proc.pid, signal.SIGKILL)
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
        deadline = time.monotonic() + 3.0
        st = None
        while time.monotonic() < deadline:
            _killpg_best_effort(proc.pid, signal.SIGTERM)
            try:
                st = proc.wait(timeout=0.05)
                break
            except subprocess.TimeoutExpired:
                pass
        if st is None:
            st = _wait_stub_nonblocking(proc, timeout=0.5, label=f"{shell} owned-lock TERM")
        if st == 0:
            raise AssertionError(f"{shell} owned-lock hold exited 0 on TERM")
        if lockdir.is_dir():
            raise AssertionError(f"{shell} left owned lockdir after TERM cleanup")
        _assert_process_group_gone(proc.pid, f"{shell} owned-lock TERM")


def _shell_fn_body(script: str, name: str) -> str:
    """Return the body of a `name() { ... }` function from a shell script snippet."""
    needle = f"{name}() {{"
    start = script.find(needle)
    if start < 0:
        raise AssertionError(f"shell function {name!r} not found")
    body_start = start + len(needle)
    depth = 1
    i = body_start
    while i < len(script) and depth:
        ch = script[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    if depth:
        raise AssertionError(f"shell function {name!r} is unclosed")
    return script[body_start : i - 1]


def test_posix_clamp_u63_shell_parses_safe_and_overflow(tmp: pathlib.Path) -> None:
    """clamp_u63 must accept safe decimals and fall back without `[` stderr noise."""
    _ = tmp
    fn = _posix_clamp_u63_shell_fn()
    cases = [
        ("", "2000", "2000"),
        ("0", "2000", "2000"),
        ("1", "2000", "1"),
        ("20", "2000", "20"),
        ("00000000000000000020", "2000", "20"),
        ("9223372036854775807", "2000", "2000"),
        ("9223372036854775808", "2000", "2000"),
        ("99999999999999999999", "2000", "2000"),
        ("-1", "2000", "2000"),
        ("abc", "2000", "2000"),
        ("", "1", "1"),
        ("0", "1", "1"),
        ("2", "1", "2"),
        ("999999999999999999", "1", "999999999999999999"),
    ]
    for shell in _lock_probe_shells():
        for raw, default, want in cases:
            script = (
                f"{fn}"
                f"got=$(clamp_u63 {shlex.quote(raw)} {shlex.quote(default)})\n"
                # Exercise the clamped value in `[` exactly like acquire_lock / jobs.
                'if [ "$got" -ge 0 ]; then printf \'%s\\n\' "$got"; else exit 2; fi\n'
            )
            ran = subprocess.run(
                [shell, "-c", script],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            label = f"{pathlib.Path(shell).name} raw={raw!r} default={default!r}"
            if ran.returncode != 0:
                raise AssertionError(f"{label} exited {ran.returncode}: {ran.stderr!r}")
            if ran.stderr.strip():
                raise AssertionError(f"{label} wrote stderr: {ran.stderr!r}")
            got = ran.stdout.strip()
            if got != want:
                raise AssertionError(f"{label}: got {got!r}, want {want!r}")


def _assert_no_bracket_overflow_stderr(err_text: str, label: str) -> None:
    """`[` must never see a value outside signed 64-bit range."""
    if "Illegal number" in err_text or "integer expression expected" in err_text:
        raise AssertionError(f"{label}: clamp failed; `[` stderr leaked: {err_text!r}")


def _terminate_proc_group(proc: subprocess.Popen[bytes], *, label: str) -> int:
    """Kill a session leader's process group and wait without communicate()."""
    if proc.poll() is None:
        _killpg_best_effort(proc.pid, signal.SIGKILL)
    try:
        return proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired as exc:
        raise AssertionError(f"{label} did not exit after SIGKILL") from exc


def test_concurrency_clang_lock_iters_overflow_times_out(tmp: pathlib.Path) -> None:
    """Overflow KRAIT_TEST_LOCK_ITERS must clamp without spinning or `[` errors.

    (a) Live `_concurrency_clang` spy: clamp wiring under a held lock (0.5s).
    (b) Short preamble fallback (`default_lock_iters=20`) must emit timed out.
    """
    overflow = "9223372036854775808"
    t0 = time.monotonic()

    # (a) Prove the real stub routes overflow through clamp_u63.
    live = tmp / "live"
    live.mkdir()
    bindir, _log = _concurrency_clang(live)
    spy = bindir / "clang"
    lockdir = live / "clang-overlap.lock"
    lockdir.mkdir()
    src = tmp / "overflow.c"
    src.write_text("int overflow_unit(void) { return 0; }\n", encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    env["KRAIT_JOBS"] = "1"
    env["KRAIT_TEST_LOCK_ITERS"] = overflow
    err_path = tmp / "overflow-live.err"
    with err_path.open("wb") as err_f:
        proc = subprocess.Popen(
            [str(spy), "-c", str(src), "-o", str(tmp / "overflow-live.o")],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=err_f,
            start_new_session=True,
        )
        time.sleep(0.5)
        _terminate_proc_group(proc, label="overflow live spy")
    err_text = err_path.read_text(encoding="utf-8", errors="replace")
    _assert_no_bracket_overflow_stderr(err_text, "live spy overflow")
    if not lockdir.is_dir():
        raise AssertionError("unowned lockdir removed during live overflow probe")

    # (b) Prove overflow fallback actually reaches acquire_lock's timed-out path.
    for shell in _lock_probe_shells():
        work = tmp / f"fb-{pathlib.Path(shell).name}"
        work.mkdir()
        held = work / "held.lock"
        held.mkdir()
        script = work / "acquire-overflow.sh"
        script.write_text(
            "#!/bin/sh\n"
            f"{_clang_lock_shell_preamble(held, default_lock_iters=20)}"
            "acquire_lock\n",
            encoding="utf-8",
        )
        script.chmod(0o755)
        env_fb = os.environ.copy()
        env_fb["KRAIT_TEST_LOCK_ITERS"] = overflow
        err_fb = work / "overflow.err"
        with err_fb.open("wb") as err_f:
            proc_fb = subprocess.Popen(
                [shell, str(script)],
                env=env_fb,
                stdout=subprocess.DEVNULL,
                stderr=err_f,
                start_new_session=True,
            )
            st = _wait_stub_nonblocking(
                proc_fb, timeout=5.0, label=f"{shell} overflow fallback"
            )
        fb_err = err_fb.read_text(encoding="utf-8", errors="replace")
        if st == 0:
            raise AssertionError(f"{shell} overflow fallback exited 0")
        if "timed out" not in fb_err.lower():
            raise AssertionError(f"{shell} expected timed-out diagnostic, got {fb_err!r}")
        _assert_no_bracket_overflow_stderr(fb_err, f"{shell} overflow fallback")
        if not held.is_dir():
            raise AssertionError(f"{shell} removed unowned lockdir after overflow timeout")

    dt = time.monotonic() - t0
    if dt >= 10.0:
        raise AssertionError(f"overflow lock-iters probes too slow ({dt:.2f}s)")


def test_clang_lock_held_flag_cleared_before_rmdir(tmp: pathlib.Path) -> None:
    """held_lock=0 must precede rmdir so a second cleanup cannot double-rmdir."""
    preamble = _clang_lock_shell_preamble(tmp / "order.lock")
    for name in ("cleanup", "release_lock"):
        body = _shell_fn_body(preamble, name)
        clear_at = body.find("held_lock=0")
        rmdir_at = body.find("rmdir")
        if clear_at < 0 or rmdir_at < 0:
            raise AssertionError(f"{name}: missing held_lock=0 or rmdir\n{body}")
        if clear_at > rmdir_at:
            raise AssertionError(f"{name}: held_lock=0 must precede rmdir\n{body}")


def test_clang_lock_signal_traps_disable_exit_cleanup(tmp: pathlib.Path) -> None:
    """INT/TERM traps must `trap - EXIT` before cleanup so rmdir runs once."""
    preamble = _clang_lock_shell_preamble(tmp / "trap.lock")
    # Build expected trap text in pieces so a preamble-only string mutation cannot
    # silently rewrite this assertion's literals in lockstep.
    disable = "trap - " + "EXIT"
    for sig, code in (("INT", 130), ("TERM", 143)):
        want = "trap '" + disable + "; cleanup; exit " + str(code) + "' " + sig
        if want not in preamble:
            raise AssertionError(f"missing signal trap line: {want}")
    if preamble.count(disable) != 2:
        raise AssertionError(
            f"expected {disable!r} twice (INT+TERM), found {preamble.count(disable)}"
        )

    # Live probe: counting rmdir shim must see exactly one release on TERM.
    bindir = tmp / "rmdir-bin"
    bindir.mkdir()
    count = tmp / "rmdir.count"
    count.write_text("0\n", encoding="utf-8")
    real_rmdir = shutil.which("rmdir")
    if real_rmdir is None:
        raise AssertionError("rmdir is required")
    shim = bindir / "rmdir"
    shim.write_text(
        "#!/bin/sh\n"
        f"count_file={shlex.quote(str(count))}\n"
        "n=0\n"
        'if [ -f "$count_file" ]; then read -r n < "$count_file" || n=0; fi\n'
        "n=$((n+1))\n"
        'printf \'%s\\n\' "$n" > "$count_file"\n'
        f"exec {shlex.quote(real_rmdir)} \"$@\"\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    lockdir = tmp / "owned-count.lock"
    hold = tmp / "hold-count.sh"
    hold.write_text(
        "#!/bin/sh\n"
        f"PATH={shlex.quote(str(bindir))}:\"$PATH\"\n"
        "export PATH\n"
        f"{_clang_lock_shell_preamble(lockdir)}"
        "acquire_lock\n"
        f"{_hold_lock_loop()}",
        encoding="utf-8",
    )
    hold.chmod(0o755)
    for shell in _lock_probe_shells():
        shutil.rmtree(lockdir, ignore_errors=True)
        count.write_text("0\n", encoding="utf-8")
        ready = tmp / f"ready-count-{pathlib.Path(shell).name}"
        ready.unlink(missing_ok=True)
        with ready.open("wb") as out_f:
            proc = subprocess.Popen(
                [shell, str(hold)],
                stdout=out_f,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if ready.is_file() and "ready" in ready.read_text(encoding="utf-8", errors="replace"):
                break
            if proc.poll() is not None:
                break
            time.sleep(0.01)
        if not lockdir.is_dir():
            if proc.poll() is None:
                _killpg_best_effort(proc.pid, signal.SIGKILL)
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
            raise AssertionError(f"{shell} hold script did not acquire lockdir")
        _killpg_best_effort(proc.pid, signal.SIGTERM)
        st = _wait_stub_nonblocking(proc, timeout=5.0, label=f"{shell} rmdir-count TERM")
        if st == 0:
            raise AssertionError(f"{shell} hold exited 0 on TERM")
        if lockdir.is_dir():
            raise AssertionError(f"{shell} left owned lockdir after TERM")
        _assert_process_group_gone(proc.pid, f"{shell} rmdir-count TERM")
        n = int(count.read_text(encoding="utf-8").strip() or "0")
        if n != 1:
            raise AssertionError(
                f"{shell} rmdir invoked {n} times on TERM (want 1; trap - EXIT missing?)"
            )


def test_objcache_noflock_survives_inherited_krait_jobs(tmp: pathlib.Path) -> None:
    """noflock probe must pin KRAIT_JOBS=1 so inherited >=2 cannot hit the ~10s barrier."""
    # Run in a child process so mutating KRAIT_JOBS cannot race run.py's thread pool.
    here = pathlib.Path(__file__).resolve().parent
    env = os.environ.copy()
    env["KRAIT_JOBS"] = "2"
    env["PYTHONPATH"] = f"{here}{os.pathsep}{env.get('PYTHONPATH', '')}"
    child = (
        "import pathlib\n"
        "from cases_objcache195 import (\n"
        "    test_objcache_concurrency_stub_barrier_coordinates_overlap as barrier,\n"
        ")\n"
        f"barrier(pathlib.Path({str(tmp)!r}))\n"
    )
    t0 = time.monotonic()
    ran = subprocess.run(
        [sys.executable, "-c", child],
        env=env,
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )
    dt = time.monotonic() - t0
    if ran.returncode != 0:
        raise AssertionError(
            f"barrier child failed ({ran.returncode}) under KRAIT_JOBS=2:\n"
            f"{ran.stdout}\n{ran.stderr}"
        )
    if dt >= 8.0:
        raise AssertionError(
            f"noflock path too slow under inherited KRAIT_JOBS=2: {dt:.2f}s"
        )


def test_objcache_noflock_bin_skips_dangling_symlink(tmp: pathlib.Path) -> None:
    """Dangling symlinks in bin_noflock must not raise FileExistsError."""
    bin_noflock = tmp / "noflock"
    bin_noflock.mkdir()
    dangling = bin_noflock / "clang"
    os.symlink("/no/such/clang-for-krait-objcache195", dangling)
    # Exercise the barrier test's noflock linking path (not a local reimplementation).
    test_objcache_concurrency_stub_barrier_coordinates_overlap(tmp)
    if not dangling.is_symlink():
        raise AssertionError("dangling clang symlink was replaced or removed")
    if dangling.exists():
        raise AssertionError("expected dangling clang symlink to remain unresolved")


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
    before_out = _listing(tmp)
    before_cache = _listing(cache)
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
    unexpected = _unexpected_after(before_out, before_cache, cache, tmp / "incr-bin")
    unexpected = [name for name in unexpected if name != report.name]
    if unexpected:
        raise AssertionError(f"n==1 incremental rebuild left unexpected files: {unexpected}")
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
    if "/*.stage.*" in source:
        raise AssertionError("drop_units must not glob shared cache stage files")
    if "fn emit_compile" in source:
        body = source.split("fn emit_compile", 1)[1].split("fn path_at", 1)[0]
        if "( " not in body and "(\n" not in body:
            raise AssertionError("every compile worker must run in a subshell")
    _ = tmp
