"""Compiler telemetry CLI checks for the self-hosted compiler.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess

from harness import (
    KRAIT,
    LINK_FLAG,
    ROOT,
    TARGET_ARGS,
    assert_ok,
    run_krait,
    write_file,
)


def test_build_telemetry_reports_phases(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "timed.kr",
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    if add(1, 2) == 3 { 0 } else { 1 }\n"
        "}\n",
    )
    quiet = run_krait("build", src, "--unproved", "--debug", LINK_FLAG, *TARGET_ARGS, "-o", str(tmp / "quiet"))
    assert_ok(quiet, "quiet build")
    if "telemetry " in quiet.stderr:
        raise AssertionError(quiet.stderr)

    report = tmp / "telemetry.txt"
    built = run_krait(
        "build",
        src,
        "--unproved",
        "--debug",
        "--telemetry",
        "--telemetry-out",
        str(report),
        "--cache-dir",
        str(tmp / "cache"),
        LINK_FLAG,
        *TARGET_ARGS,
        "-o",
        str(tmp / "timed"),
    )
    assert_ok(built, "telemetry build")
    for phase in ("phase=collect", "phase=emit", "phase=objects", "phase=clang", "phase=link", "total_ms="):
        if phase not in built.stderr:
            raise AssertionError(built.stderr)
    text = report.read_text(encoding="utf-8")
    if "phase=clang" not in text or "misses=" not in text:
        raise AssertionError(text)
    ran = subprocess.run([str(tmp / "timed")], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"telemetry build exited {ran.returncode}\n{ran.stderr}")


def _telemetry_src(tmp: pathlib.Path) -> str:
    return write_file(
        tmp / "timed.kr",
        "fn add(a: i32, b: i32) -> i32\n"
        "    requires { a >= 0 && b >= 0 && a < 1000 && b < 1000 }\n"
        "    ensures { result == a + b }\n"
        "{ a + b }\n"
        "fn main() -> i32 {\n"
        "    if add(1, 2) == 3 { 0 } else { 1 }\n"
        "}\n",
    )


def _assert_telemetry(proc: subprocess.CompletedProcess[str], label: str) -> None:
    assert_ok(proc, label)
    if "phase=collect" not in proc.stderr or "total_ms=" not in proc.stderr:
        raise AssertionError(f"{label} missing telemetry\n{proc.stderr}")


def test_telemetry_commands_and_standalone_out(tmp: pathlib.Path) -> None:
    src = _telemetry_src(tmp)
    cache = str(tmp / "cache")
    _assert_telemetry(run_krait("check", src, "--telemetry", "--cache-dir", cache), "check telemetry")
    _assert_telemetry(run_krait("prove", src, "--telemetry", "--cache-dir", cache), "prove telemetry")
    _assert_telemetry(run_krait("axioms", src, "--telemetry", "--cache-dir", cache), "axioms telemetry")
    tested = run_krait(
        "test", src, "--unproved", "--debug", "--telemetry", "--cache-dir", cache,
        LINK_FLAG, *TARGET_ARGS, "-o", str(tmp / "tested"),
    )
    _assert_telemetry(tested, "test telemetry")

    report = tmp / "only-out.txt"
    built = run_krait(
        "build", src, "--unproved", "--debug", "--telemetry-out", str(report),
        "--cache-dir", cache, LINK_FLAG, *TARGET_ARGS, "-o", str(tmp / "only-out"),
    )
    assert_ok(built, "standalone telemetry-out")
    text = report.read_text(encoding="utf-8")
    if "phase=clang" not in text or "total_ms=" not in text:
        raise AssertionError(text)
    report.write_text("stale\n", encoding="utf-8")
    again = run_krait(
        "check", src, "--telemetry-out", str(report), "--cache-dir", cache,
    )
    assert_ok(again, "repeat telemetry-out")
    if "stale" in report.read_text(encoding="utf-8") or "total_ms=" not in report.read_text(encoding="utf-8"):
        raise AssertionError(report.read_text(encoding="utf-8"))
    if (tmp / "cache" / "clock.txt").exists():
        raise AssertionError("telemetry left a shared clock.txt scratch file")


def test_telemetry_out_error_paths(tmp: pathlib.Path) -> None:
    src = _telemetry_src(tmp)
    original = pathlib.Path(src).read_text(encoding="utf-8")
    missing = run_krait("check", src, "--telemetry-out")
    if missing.returncode == 0 or "--telemetry-out" not in missing.stderr:
        raise AssertionError(f"missing telemetry-out path: {missing.returncode}\n{missing.stderr}")
    flagged = run_krait("check", src, "--telemetry-out", "--json")
    if flagged.returncode == 0 or "--telemetry-out" not in flagged.stderr:
        raise AssertionError(f"flag telemetry-out path: {flagged.returncode}\n{flagged.stderr}")

    bad = run_krait("check", src, "--telemetry-out", str(tmp / "missing" / "report.txt"))
    if bad.returncode == 0 or "could not write telemetry" not in bad.stderr:
        raise AssertionError(f"unwritable telemetry-out: {bad.returncode}\n{bad.stderr}")

    collided = run_krait("check", src, "--telemetry-out", src)
    if collided.returncode == 0 or "collides" not in collided.stderr:
        raise AssertionError(f"input collision: {collided.returncode}\n{collided.stderr}")
    if pathlib.Path(src).read_text(encoding="utf-8") != original:
        raise AssertionError("telemetry-out overwrote the input source")

    out = tmp / "bin"
    built = run_krait(
        "build", src, "--unproved", "--debug", LINK_FLAG, *TARGET_ARGS, "-o", str(out),
    )
    assert_ok(built, "baseline binary")
    before = out.read_bytes()
    clash = run_krait(
        "build", src, "--unproved", "--debug", "--telemetry-out", str(out),
        LINK_FLAG, *TARGET_ARGS, "-o", str(out),
    )
    if clash.returncode == 0 or "collides" not in clash.stderr:
        raise AssertionError(f"-o collision: {clash.returncode}\n{clash.stderr}")
    if out.read_bytes() != before:
        raise AssertionError("telemetry-out overwrote the -o binary")


def _assert_collision(proc: subprocess.CompletedProcess[str], label: str) -> None:
    if proc.returncode == 0 or "collides" not in proc.stderr:
        raise AssertionError(f"{label}: {proc.returncode}\n{proc.stderr}")


def test_telemetry_out_path_spellings(tmp: pathlib.Path) -> None:
    src = _telemetry_src(tmp)
    original = pathlib.Path(src).read_text(encoding="utf-8")
    dotted = os.path.dirname(src) + "/./timed.kr"
    relative = os.path.relpath(src, ROOT)
    alias = tmp / "alias.kr"
    alias.symlink_to(src)
    hard = tmp / "hard.kr"
    os.link(src, hard)
    for label, outp in (
        ("dot", dotted),
        ("relative", relative),
        ("symlink", str(alias)),
        ("hard link", str(hard)),
    ):
        _assert_collision(run_krait("check", src, "--telemetry-out", outp), label)
        if pathlib.Path(src).read_text(encoding="utf-8") != original:
            raise AssertionError(f"{label} overwrote the input source")

    out = tmp / "prog"
    built = run_krait(
        "build", src, "--unproved", "--debug", LINK_FLAG, *TARGET_ARGS, "-o", str(out),
    )
    assert_ok(built, "baseline spelling binary")
    before = out.read_bytes()
    dotted_out = str(tmp) + "/./prog"
    relative_out = os.path.relpath(out, ROOT)
    aout = tmp / "a.out"
    built_aout = run_krait(
        "build", src, "--unproved", "--debug", LINK_FLAG, *TARGET_ARGS, "-o", str(aout),
    )
    assert_ok(built_aout, "baseline a.out")
    before_aout = aout.read_bytes()
    for label, outp, binp, blob, original_bytes in (
        ("dot -o", dotted_out, str(out), out, before),
        ("relative -o", relative_out, str(out), out, before),
        ("dot a.out", str(tmp) + "/./a.out", str(aout), aout, before_aout),
        ("relative a.out", "./" + os.path.relpath(aout, ROOT), str(aout), aout, before_aout),
    ):
        clash = run_krait(
            "build", src, "--unproved", "--debug", "--telemetry-out", outp,
            LINK_FLAG, *TARGET_ARGS, "-o", binp,
        )
        _assert_collision(clash, label)
        if blob.read_bytes() != original_bytes:
            raise AssertionError(f"{label} overwrote the -o binary")


def _clock_paths_during_check(src: str) -> set[str]:
    before = set(pathlib.Path("/tmp").glob("krait-clock-*"))
    proc = subprocess.Popen(
        [KRAIT, "check", src, "--telemetry"],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    seen: set[str] = set()
    while proc.poll() is None:
        seen.update(str(path) for path in pathlib.Path("/tmp").glob("krait-clock-*") if path not in before)
    stdout, stderr = proc.communicate()
    if proc.returncode != 0:
        raise AssertionError(f"telemetry check failed\n{stdout}\n{stderr}")
    return seen


def test_telemetry_clock_ignores_tmp_symlink(tmp: pathlib.Path) -> None:
    src = _telemetry_src(tmp)
    victim = tmp / "victim.txt"
    victim.write_text("keep-me\n", encoding="utf-8")
    before = set(pathlib.Path("/tmp").glob("krait-clock-*"))
    proc = subprocess.Popen(
        [KRAIT, "check", src, "--telemetry"],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    replaced = 0
    while proc.poll() is None:
        for path in pathlib.Path("/tmp").glob("krait-clock-*"):
            if path in before or path.is_symlink():
                continue
            try:
                path.unlink()
                path.symlink_to(victim)
                replaced += 1
            except OSError:
                continue
    stdout, stderr = proc.communicate()
    if proc.returncode != 0:
        raise AssertionError(f"telemetry with clock symlink race failed\n{stdout}\n{stderr}")
    if victim.read_text(encoding="utf-8") != "keep-me\n":
        raise AssertionError("telemetry overwrote a symlink target in /tmp")
    leftover = [
        path for path in pathlib.Path("/tmp").glob("krait-clock-*")
        if path not in before and path.is_symlink()
    ]
    for path in leftover:
        path.unlink()
    if replaced == 0:
        seen = _clock_paths_during_check(src)
        if not seen:
            raise AssertionError("telemetry clock sample left no scratch path to race")


def _env_without_python3(tmp: pathlib.Path) -> dict[str, str]:
    bindir = tmp / "nopy"
    bindir.mkdir()
    seen: set[str] = set()
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = pathlib.Path(entry)
        if not folder.is_dir():
            continue
        for child in folder.iterdir():
            if child.name == "python3" or child.name.startswith("python3."):
                continue
            if child.name in seen:
                continue
            if not (child.is_file() or child.is_symlink()):
                continue
            try:
                (bindir / child.name).symlink_to(child)
            except OSError:
                continue
            seen.add(child.name)
    env = os.environ.copy()
    env["PATH"] = str(bindir)
    if shutil.which("python3", path=env["PATH"]):
        raise AssertionError("python3 is still on PATH")
    return env


def _run_nopy(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [KRAIT, *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_telemetry_out_collisions_without_python3(tmp: pathlib.Path) -> None:
    src = _telemetry_src(tmp)
    original = pathlib.Path(src).read_text(encoding="utf-8")
    env = _env_without_python3(tmp)
    dotted = os.path.dirname(src) + "/./timed.kr"
    for label, outp in (("exact", src), ("dot", dotted)):
        collided = _run_nopy(env, "check", src, "--telemetry-out", outp)
        _assert_collision(collided, f"nopy {label}")
        if pathlib.Path(src).read_text(encoding="utf-8") != original:
            raise AssertionError(f"nopy {label} overwrote the input source")

    report = tmp / "nopy-report.txt"
    wrote = _run_nopy(env, "check", src, "--telemetry-out", str(report))
    assert_ok(wrote, "nopy telemetry-out report")
    if "total_ms=" not in report.read_text(encoding="utf-8"):
        raise AssertionError(report.read_text(encoding="utf-8"))

    out = tmp / "nopy-bin"
    built = run_krait(
        "build", src, "--unproved", "--debug", LINK_FLAG, *TARGET_ARGS, "-o", str(out),
    )
    assert_ok(built, "nopy baseline binary")
    before = out.read_bytes()
    clash = _run_nopy(
        env, "build", src, "--unproved", "--debug", "--telemetry-out", str(out),
        LINK_FLAG, *TARGET_ARGS, "-o", str(out),
    )
    _assert_collision(clash, "nopy -o")
    if out.read_bytes() != before:
        raise AssertionError("nopy telemetry-out overwrote the -o binary")
    dotted_bin = str(tmp) + "/./nopy-bin"
    spelled = _run_nopy(
        env, "build", src, "--unproved", "--debug", "--telemetry-out", dotted_bin,
        LINK_FLAG, *TARGET_ARGS, "-o", str(out),
    )
    _assert_collision(spelled, "nopy dot -o")
    if out.read_bytes() != before:
        raise AssertionError("nopy dotted telemetry-out overwrote the -o binary")


def test_telemetry_out_rejects_intermediate_c(tmp: pathlib.Path) -> None:
    src = _telemetry_src(tmp)
    prog = tmp / "prog"
    built = run_krait(
        "build", src, "--unproved", "--debug", LINK_FLAG, *TARGET_ARGS, "-o", str(prog),
    )
    assert_ok(built, "baseline intermediate binary")
    cpath = pathlib.Path(str(prog) + ".c")
    if not cpath.exists():
        raise AssertionError("build did not write the intermediate C file")
    before = cpath.read_text(encoding="utf-8")
    clash = run_krait(
        "build", src, "--unproved", "--debug", "--telemetry-out", str(cpath),
        LINK_FLAG, *TARGET_ARGS, "-o", str(prog),
    )
    _assert_collision(clash, "intermediate C")
    if cpath.read_text(encoding="utf-8") != before:
        raise AssertionError("telemetry-out overwrote the intermediate C file")
