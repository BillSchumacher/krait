"""Issue #218: objcache write_unit cold peak RSS, unit bytes, and cleanup.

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
import sys

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS, assert_ok, write_file

RSS_PY = ROOT / "scripts" / "rss_measure.py"
RSS_C = ROOT / "scripts" / "rss_measure.c"

# Large shared preamble plus many cache misses. On main, write_unit leaks
# about 3x (header + preamble + function) per miss through grow_buf/pack.
PREAMBLE_STRINGS = 72
PREAMBLE_CHARS = 4800
SMALL_FNS = 128
PREAMBLE_MARK = "KRAIT_OBJCACHE_WRITE_UNIT_PREAMBLE_MARK"

# Generous ceiling for the synthetic cold compile after the zero-copy fix.
# The unfixed leak is misses * 3 * sizeof(pre), which this fixture sizes
# well above the ceiling so the regression fails closed on main.
# Headroom above a healthy compile stays large for slower macOS/ARM64 hosts.
RSS_CEILING_KB = 320_000
RSS_TIMEOUT_S = 240.0

SRC_SMALL = (
    "fn add(a: i32, b: i32) -> i32 { a + b }\n"
    "fn mul(a: i32, b: i32) -> i32 { a * b }\n"
    "fn main() -> i32 {\n"
    "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
    "}\n"
)


def _load_rss():
    if not RSS_PY.is_file() or not RSS_C.is_file():
        raise AssertionError(f"missing RSS launcher sources {RSS_PY} / {RSS_C}")
    sys.path.insert(0, str(ROOT / "scripts"))
    import rss_measure  # type: ignore

    return rss_measure


def _parse_telemetry(text: str) -> dict[str, int]:
    hits = 0
    misses = 0
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("telemetry hits="):
            parts = dict(piece.split("=", 1) for piece in line.split() if "=" in piece)
            hits = int(parts.get("hits", "0"))
            misses = int(parts.get("misses", "0"))
    return {"hits": hits, "misses": misses}


def _rss_fixture_src() -> str:
    lines: list[str] = []
    for i in range(PREAMBLE_STRINGS):
        payload = (PREAMBLE_MARK + f"{i:04d}" + ("x" * PREAMBLE_CHARS))[:PREAMBLE_CHARS]
        lines.append(f'fn pre{i}() -> str {{ "{payload}" }}')
    for i in range(SMALL_FNS):
        lines.append(f"fn f{i}(x: i32) -> i32 {{ x + {i % 7} }}")
    lines.append("fn main() -> i32 {")
    lines.append("    let s: str = pre0();")
    lines.append("    if str_len(s) > 0 && f0(1) == 1 { 0 } else { 1 }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _build_cmd(
    src: str,
    out: pathlib.Path,
    cache: pathlib.Path,
    telemetry: pathlib.Path | None = None,
) -> list[str]:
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
    if telemetry is not None:
        cmd.extend(["--telemetry", "--telemetry-out", str(telemetry)])
    return cmd


def _clang_capture_spy(
    tmp: pathlib.Path, capture: pathlib.Path
) -> tuple[pathlib.Path, pathlib.Path]:
    bindir = tmp / "clang-spy-bin"
    bindir.mkdir()
    real = shutil.which("clang")
    if real is None:
        raise AssertionError("clang is required")
    marker = tmp / "clang-spy.pid"
    capture.mkdir(parents=True, exist_ok=True)
    spy = bindir / "clang"
    spy.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$$\" >> {shlex.quote(str(marker))}\n"
        "src=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-c\" ]; then src=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "if [ -n \"$src\" ] && [ -f \"$src\" ]; then\n"
        f"  cp \"$src\" {shlex.quote(str(capture))}/\"$(basename \"$src\")\"\n"
        "fi\n"
        f"exec {shlex.quote(real)} \"$@\"\n",
        encoding="utf-8",
    )
    spy.chmod(spy.stat().st_mode | stat.S_IEXEC)
    return bindir, marker


def _common_prefix_len(blobs: list[bytes]) -> int:
    if not blobs:
        return 0
    prefix = blobs[0]
    for blob in blobs[1:]:
        n = min(len(prefix), len(blob))
        i = 0
        while i < n and prefix[i] == blob[i]:
            i += 1
        prefix = prefix[:i]
        if not prefix:
            return 0
    return len(prefix)


def _unit_temps(out: pathlib.Path, cache: pathlib.Path) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    cpath = pathlib.Path(str(out) + ".c")
    parent = cpath.parent
    prefix = cpath.name + ".u"
    if parent.is_dir():
        found.extend(parent.glob(prefix + "*"))
    if cache.exists():
        found.extend(cache.glob("**/*.stage*"))
        found.extend(cache.glob("**/*.jobs.sh"))
        found.extend(cache.glob("**/*.drop.sh"))
        found.extend(cache.glob("**/*.ok"))
        found.extend(cache.glob("**/*.sha"))
    return list(dict.fromkeys(found))


def _krait_spy_wrapper(tmp: pathlib.Path, bindir: pathlib.Path) -> pathlib.Path:
    """Keep PATH/KRAIT_JOBS changes inside the measured child.

    The suite runs tests in a thread pool, so mutating os.environ would race
    with concurrent compilers and mix captured unit files.
    """
    wrapper = tmp / "krait-spy-wrap.sh"
    wrapper.write_text(
        "#!/bin/sh\n"
        f"PATH={shlex.quote(str(bindir))}:\"$PATH\"\n"
        "export PATH\n"
        "KRAIT_JOBS=1\n"
        "export KRAIT_JOBS\n"
        f"exec {shlex.quote(KRAIT)} \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    return wrapper


def test_objcache_write_unit_cold_peak_rss(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    src = write_file(tmp / "rss.kr", _rss_fixture_src())
    cache = tmp / "rss-cache"
    out = tmp / "rss-bin"
    tel = tmp / "rss-tel.txt"
    capture = tmp / "rss-units"
    bindir, marker = _clang_capture_spy(tmp, capture)
    wrapper = _krait_spy_wrapper(tmp, bindir)
    cmd = _build_cmd(src, out, cache, tel)
    cmd[0] = str(wrapper)
    wall_ms, maxrss_kb, rc = rss.run_measured(
        cmd,
        cwd=ROOT,
        timeout=RSS_TIMEOUT_S,
        check=False,
        launcher=launcher,
        capture_stderr_path=str(tmp / "rss-stderr.txt"),
    )
    if rc != 0:
        err = (tmp / "rss-stderr.txt").read_text(encoding="utf-8", errors="replace")
        raise AssertionError(
            f"cold RSS fixture build exited {rc} in {wall_ms:.1f} ms\n{err}"
        )
    if not marker.exists() and not marker.is_symlink():
        raise AssertionError("clang spy did not run during the cold RSS build")
    units = sorted(capture.glob("*.c"))
    if len(units) < SMALL_FNS:
        raise AssertionError(f"expected many captured units, got {len(units)}")
    blobs = [path.read_bytes() for path in units]
    shared = _common_prefix_len(blobs)
    if shared < 1024:
        raise AssertionError(f"shared unit preamble too small: {shared} bytes")
    # String literals land in c.pre as decimal byte arrays, not ASCII source text.
    if not any(b"kstr_" in blob[:shared] for blob in blobs):
        raise AssertionError("captured units missing the shared string-literal preamble")
    if not tel.is_file():
        raise AssertionError("cold RSS build wrote no telemetry")
    parsed = _parse_telemetry(tel.read_text(encoding="utf-8"))
    misses = parsed["misses"]
    if misses < SMALL_FNS:
        raise AssertionError(f"cold build must miss the object cache, telemetry={parsed}")
    leak_kb = (misses * 3 * shared) // 1024
    if leak_kb <= RSS_CEILING_KB:
        raise AssertionError(
            "fixture is too small to catch the write_unit leak: "
            f"misses={misses} shared={shared} leak_kb={leak_kb} ceiling={RSS_CEILING_KB}"
        )
    if maxrss_kb <= 0:
        raise AssertionError(f"RSS launcher reported non-positive maxrss_kb={maxrss_kb}")
    if maxrss_kb >= RSS_CEILING_KB:
        raise AssertionError(
            "cold peak RSS grew with write_unit copies of the shared preamble: "
            f"maxrss_kb={maxrss_kb} ceiling={RSS_CEILING_KB} misses={misses} "
            f"shared_prefix={shared} leak_kb={leak_kb} wall_ms={wall_ms:.1f}"
        )
    if not out.is_file():
        raise AssertionError("cold RSS build produced no binary")


def test_objcache_write_unit_bytes_match_cache_keys(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "keys.kr", SRC_SMALL)
    cache = tmp / "keys-cache"
    out = tmp / "keys-bin"
    capture = tmp / "keys-units"
    bindir, marker = _clang_capture_spy(tmp, capture)
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    env["KRAIT_JOBS"] = "1"
    built = subprocess.run(
        _build_cmd(src, out, cache),
        cwd=str(ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert_ok(built, "write_unit cache-key cold build")
    if not marker.exists() and not marker.is_symlink():
        raise AssertionError("clang spy was not invoked on the cold miss path")
    units = sorted(capture.glob("*.c"))
    if len(units) < 3:
        raise AssertionError(f"clang spy captured too few units: {units}")
    blobs = [path.read_bytes() for path in units]
    shared = _common_prefix_len(blobs)
    if shared < 32:
        raise AssertionError(f"units do not share a preamble prefix: {shared}")
    got = {path.stem for path in (cache / "obj").glob("*.o")}
    want: set[str] = set()
    for path, data in zip(units, blobs):
        if not data.startswith(b"/* krait-obj "):
            raise AssertionError(f"{path.name} missing krait-obj header:\n{data[:80]!r}")
        header, _sep, rest = data.partition(b"\n")
        if not header.startswith(b"/* krait-obj ") or not header.endswith(b" */"):
            raise AssertionError(f"{path.name} header line is malformed: {header!r}")
        if not rest:
            raise AssertionError(f"{path.name} missing preamble and function body")
        if data[:shared] != blobs[0][:shared]:
            raise AssertionError(f"{path.name} preamble prefix drifted")
        if not data[shared:].strip():
            raise AssertionError(f"{path.name} missing function body after preamble")
        want.add(hashlib.sha256(data).hexdigest())
    if got != want:
        raise AssertionError(
            "cache object names must match SHA-256 of header+preamble+function bytes\n"
            f"got={sorted(got)}\nwant={sorted(want)}"
        )
    ran = subprocess.run(
        [str(out)], capture_output=True, text=True, check=False, timeout=10
    )
    if ran.returncode != 0:
        raise AssertionError(f"keys binary exited {ran.returncode}\n{ran.stderr}")


def test_objcache_write_unit_directory_collision_cleans_up(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "fail.kr", SRC_SMALL)
    cache = tmp / "fail-cache"
    out = tmp / "fail-bin"
    tel = tmp / "fail-tel.txt"
    capture = tmp / "fail-units"
    bindir, marker = _clang_capture_spy(tmp, capture)
    # Deterministic even as root: sys_open cannot create a file over a directory.
    collision = pathlib.Path(str(out) + ".c.u1.c")
    collision.mkdir(parents=True)
    # link_user falls back to monolithic clang when objcache returns empty, so
    # make the final -o target a directory as well. That keeps the process
    # non-zero after write_unit fails, without chmod(0).
    out.mkdir()
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    env["KRAIT_JOBS"] = "1"
    built = subprocess.run(
        _build_cmd(src, out, cache, tel),
        cwd=str(ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    if built.returncode == 0:
        raise AssertionError(
            "write_unit directory collision must fail the build\n"
            f"stdout={built.stdout}\nstderr={built.stderr}"
        )
    if marker.exists() or marker.is_symlink():
        captured = list(capture.glob("*.c"))
        if captured:
            raise AssertionError(
                f"failed write_unit still compiled unit files: {captured}"
            )
    leftovers = [path for path in _unit_temps(out, cache) if path != collision]
    leftover_files = [path for path in leftovers if path.is_file() or path.is_symlink()]
    leftover_dirs = [path for path in leftovers if path.is_dir()]
    if leftover_files or leftover_dirs:
        raise AssertionError(
            "write_unit failure left temp files: "
            f"files={leftover_files} dirs={leftover_dirs} stderr={built.stderr!r}"
        )
    if not collision.is_dir():
        raise AssertionError("collision directory disappeared")
    published = list((cache / "obj").glob("*.o")) if (cache / "obj").is_dir() else []
    if published:
        raise AssertionError(f"failed write_unit published cache objects: {published}")
    if tel.is_file():
        text = tel.read_text(encoding="utf-8")
        if "telemetry phase=obj_publish" in text:
            raise AssertionError(f"failed write_unit still published objects:\n{text}")
