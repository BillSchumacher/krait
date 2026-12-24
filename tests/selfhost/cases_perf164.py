"""Issue #164 baseline, C wait4 RSS launcher, and JSONL schema tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time
import unittest.mock

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS

SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from bench_compare import SEMVER_TAG_RE, TARGET_OS_ARCH

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")

RSS_PY = ROOT / "scripts" / "rss_measure.py"
RSS_C = ROOT / "scripts" / "rss_measure.c"
BENCH_RUNTIME = ROOT / "scripts" / "bench-runtime.py"
BENCH_BASELINE = ROOT / "scripts" / "bench-baseline.py"
BASELINES = ROOT / "docs" / "perf" / "baselines.jsonl"
REPORT = ROOT / "docs" / "perf" / "v0.1.11-baseline.md"

REQUIRED_ROW_KEYS = (
    "schema_version",
    "release_tag",
    "commit_sha",
    "bootstrap_tag",
    "os",
    "arch",
    "cc",
    "date_utc",
    "link",
    "cache_state",
    "rss_method",
    "rss_floor_kb",
    "compile",
    "runtime",
    "prove",
)

V0111_COMMIT = "f6037ba9430c4577f58b5938b93e9e551b75c440"


def _load_rss():
    if not RSS_PY.is_file() or not RSS_C.is_file():
        raise AssertionError(f"missing RSS launcher sources {RSS_PY} / {RSS_C}")
    sys.path.insert(0, str(ROOT / "scripts"))
    import rss_measure  # type: ignore

    return rss_measure


def _compile_c(tmp: pathlib.Path, name: str, source: str) -> pathlib.Path:
    src = tmp / f"{name}.c"
    out = tmp / name
    src.write_text(source, encoding="utf-8")
    cc = os.environ.get("CC", "cc")
    built = subprocess.run(
        [cc, "-std=c11", "-O2", str(src), "-o", str(out)],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if built.returncode != 0:
        raise AssertionError(built.stderr or built.stdout)
    return out


def test_rss_true_ignores_python_hiwater(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    # Allocate in a child interpreter so this suite process does not raise
    # hiwater_rss. Other tests still measure RSS with Python wait4.
    probe = tmp / "hiwater_probe.py"
    probe.write_text(
        "import json\n"
        "import pathlib\n"
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import rss_measure\n"
        "buf = bytearray(64 * 1024 * 1024)\n"
        "for i in range(0, len(buf), 4096):\n"
        "    buf[i] = 1\n"
        "true = '/bin/true' if pathlib.Path('/bin/true').is_file() else 'true'\n"
        "wall_ms, maxrss_kb, rc = rss_measure.run_measured(\n"
        "    [true], timeout=10.0, check=False, launcher=sys.argv[2]\n"
        ")\n"
        "print(json.dumps({\n"
        "    'held': buf[0],\n"
        "    'wall_ms': wall_ms,\n"
        "    'maxrss_kb': maxrss_kb,\n"
        "    'rc': rc,\n"
        "}))\n",
        encoding="utf-8",
    )
    ran = subprocess.run(
        [sys.executable, str(probe), str(ROOT / "scripts"), str(launcher)],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    data = json.loads(ran.stdout)
    if data.get("held") != 1:
        raise AssertionError("failed to touch the 64 MiB live buffer")
    if data.get("rc") != 0:
        raise AssertionError(f"/bin/true exited {data.get('rc')}")
    if data.get("wall_ms", -1) < 0:
        raise AssertionError(f"wall_ms must be non-negative: {data}")
    maxrss_kb = data.get("maxrss_kb", 0)
    if maxrss_kb <= 0:
        raise AssertionError(f"maxrss_kb must be positive: {maxrss_kb}")
    if maxrss_kb >= 10_240:
        raise AssertionError(
            f"child RSS inherited a Python floor: maxrss_kb={maxrss_kb} (want < 10240)"
        )


def test_rss_reports_child_allocation(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    prog = _compile_c(
        tmp,
        "touch24",
        "#include <stdlib.h>\n"
        "#include <string.h>\n"
        "volatile unsigned long sink;\n"
        "int main(void) {\n"
        "    size_t n = 24u * 1024u * 1024u;\n"
        "    unsigned char *p = (unsigned char *)malloc(n);\n"
        "    unsigned long acc = 0;\n"
        "    size_t i;\n"
        "    if (!p) return 1;\n"
        "    memset(p, 1, n);\n"
        "    for (i = 0; i < n; i += 4096) acc += p[i];\n"
        "    acc += p[n - 1];\n"
        "    sink = acc;\n"
        "    return acc == 0 ? 1 : 0;\n"
        "}\n",
    )
    launcher = rss.compile_launcher(tmp / "rss-build")
    _wall, maxrss_kb, rc = rss.run_measured(
        [str(prog)], timeout=10.0, check=False, launcher=launcher
    )
    if rc != 0:
        raise AssertionError(f"allocator probe exited {rc}")
    if maxrss_kb < 20_480:
        raise AssertionError(
            f"launcher under-reported a 24 MiB touch: maxrss_kb={maxrss_kb}"
        )


def test_rss_exit_signal_and_missing(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    false_bin = "/bin/false" if pathlib.Path("/bin/false").is_file() else "false"
    _wall, _rss_kb, rc = rss.run_measured(
        [false_bin], timeout=10.0, check=False, launcher=launcher
    )
    if rc == 0:
        raise AssertionError("non-zero child exit must not be reported as 0")

    killer = _compile_c(
        tmp,
        "sigterm",
        "#define _POSIX_C_SOURCE 200809L\n"
        "#include <signal.h>\n"
        "#include <unistd.h>\n"
        "int main(void) {\n"
        "    kill(getpid(), SIGTERM);\n"
        "    return 0;\n"
        "}\n",
    )
    _wall, _rss_kb, sig_rc = rss.run_measured(
        [str(killer)], timeout=10.0, check=False, launcher=launcher
    )
    expect = 128 + int(signal.SIGTERM)
    if sig_rc != expect:
        raise AssertionError(f"signal death expected {expect}, got {sig_rc}")

    missing = str(tmp / "no-such-rss-binary")
    for check in (True, False):
        raised = False
        detail = ""
        try:
            rss.run_measured(
                [missing], timeout=10.0, check=check, launcher=launcher
            )
        except rss.RssMeasureError as exc:
            raised = True
            detail = str(exc)
        if not raised:
            raise AssertionError(
                f"missing executable must fail loudly (check={check})"
            )
        if "exec_errno" not in detail or "126" not in detail:
            raise AssertionError(
                f"missing executable must surface exec_errno/126, got {detail!r}"
            )


def _run_launcher_json(
    launcher: pathlib.Path,
    cmd: list[str],
    out: pathlib.Path,
    *,
    timeout_ms: int | None,
) -> dict:
    launch = [
        str(launcher),
        "--out",
        str(out),
        "--stdout",
        "/dev/null",
        "--stderr",
        "/dev/null",
    ]
    if timeout_ms is not None:
        launch.extend(["--timeout-ms", str(timeout_ms)])
    launch.append("--")
    launch.extend(cmd)
    ran = subprocess.run(
        launch, text=True, capture_output=True, check=False, timeout=15
    )
    if ran.returncode != 0:
        raise AssertionError(
            f"launcher exited {ran.returncode}: {(ran.stderr or ran.stdout).strip()}"
        )
    if not out.is_file():
        raise AssertionError(f"launcher wrote no JSON at {out}")
    return json.loads(out.read_text(encoding="utf-8"))


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _timed_overhead_budget_ms() -> float:
    """Fixed 15 ms paired-delta budget for timed vs untimed /bin/true.

    Clears the worst recorded darwin-arm64 flake (~9.285 ms) with ~5.7 ms
    headroom, and fails closed on >=15 ms timed-path inflation on any host
    (a scaled 0.75*untimed budget exceeded 20 ms near untimed≈27 ms).
    """
    return 15.0


def _assert_fast_timed_overhead(
    untimed: list[float],
    timed: list[float],
    *,
    hang_ms: float = 250.0,
) -> None:
    """Fail when timed-path wait overhead looks like poll-sleep inflation or hang."""
    if len(untimed) != len(timed) or not untimed:
        raise AssertionError(
            f"need non-empty paired samples, got untimed={len(untimed)} timed={len(timed)}"
        )
    pair_deltas = [t - u for u, t in zip(untimed, timed)]
    delta = _median(pair_deltas)
    untimed_ms = _median(untimed)
    timed_ms = _median(timed)
    budget = _timed_overhead_budget_ms()
    if delta >= budget:
        raise AssertionError(
            f"timed-untimed /bin/true paired-median delta={delta:.3f} ms "
            f"(budget={budget:.3f}, timed={timed_ms}, untimed={untimed_ms}, "
            f"pair_deltas={pair_deltas}) looks like poll inflation"
        )
    if timed_ms >= hang_ms:
        raise AssertionError(f"timed /bin/true wall_ms={timed_ms} hung past {hang_ms} ms")


def _measure_true_timed_untimed(
    launcher: pathlib.Path, tmp: pathlib.Path, *, rounds: int = 5
) -> tuple[list[float], list[float]]:
    true = "/bin/true" if pathlib.Path("/bin/true").is_file() else "true"
    tmp.mkdir(parents=True, exist_ok=True)
    untimed: list[float] = []
    timed: list[float] = []
    for i in range(rounds):
        cold = _run_launcher_json(
            launcher, [true], tmp / f"untimed-{i}.json", timeout_ms=None
        )
        hot = _run_launcher_json(
            launcher, [true], tmp / f"timed-{i}.json", timeout_ms=10000
        )
        if cold.get("exit_code") != 0 or hot.get("exit_code") != 0:
            raise AssertionError(f"/bin/true failed: untimed={cold} timed={hot}")
        if cold.get("maxrss_kb", 0) <= 0 or hot.get("maxrss_kb", 0) <= 0:
            raise AssertionError(f"maxrss_kb must be positive: {cold} {hot}")
        untimed.append(float(cold["wall_ms"]))
        timed.append(float(hot["wall_ms"]))
    return untimed, timed


def test_rss_timed_overhead_budget_rejects_poll_sleep(tmp: pathlib.Path) -> None:
    """Synthetic gate: CI jitter passes; Darwin/fast 20 ms and 50 ms inflation fail."""
    del tmp  # harness always passes a temp dir
    # darwin-arm64 CI flake shape (~4-9 ms paired deltas under load) must pass.
    _assert_fast_timed_overhead(
        [23.175, 24.0, 22.5, 26.391, 24.063],
        [27.236, 26.5, 26.0, 34.36, 33.348],
    )
    # 20 ms poll-style inflation must fail even on a fast untimed host.
    try:
        _assert_fast_timed_overhead(
            [1.0, 1.1, 0.9, 1.0, 1.2],
            [21.0, 21.5, 20.8, 21.2, 21.0],
        )
    except AssertionError as exc:
        if "poll inflation" not in str(exc):
            raise
    else:
        raise AssertionError("expected 20 ms timed inflation to fail overhead check")
    # Darwin-shaped host (~27 ms untimed): 20 ms timed inflation must still fail.
    try:
        _assert_fast_timed_overhead(
            [27.0, 27.2, 26.9, 27.3, 27.1],
            [47.0, 47.2, 46.9, 47.3, 47.1],
        )
    except AssertionError as exc:
        if "poll inflation" not in str(exc):
            raise
    else:
        raise AssertionError(
            "expected Darwin-shaped 20 ms timed inflation to fail overhead check"
        )
    # 50 ms timed-path sleep must fail the fixed 15 ms budget too.
    try:
        _assert_fast_timed_overhead(
            [23.0, 24.0, 22.0, 26.0, 25.0],
            [73.0, 74.0, 72.0, 76.0, 75.0],
        )
    except AssertionError as exc:
        if "poll inflation" not in str(exc):
            raise
    else:
        raise AssertionError("expected 50 ms timed inflation to fail overhead check")
    # Hang gate is independent of paired delta (both sides slow is still a hang).
    try:
        _assert_fast_timed_overhead(
            [300.0, 301.0, 299.0, 302.0, 300.0],
            [300.0, 301.0, 299.0, 302.0, 300.0],
        )
    except AssertionError as exc:
        if "hung past" not in str(exc):
            raise
    else:
        raise AssertionError("expected hang check to fire for timed wall_ms >= 250")


def test_rss_fast_timed_command_wall_ms(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    untimed, timed = _measure_true_timed_untimed(launcher, tmp)
    _assert_fast_timed_overhead(untimed, timed)


def _compile_patched_launcher(
    rss: object, patched_src: pathlib.Path, build_dir: pathlib.Path
) -> pathlib.Path:
    """Compile a patched rss_measure.c without touching module-global rss.SOURCE.

    Suite threads share the rss_measure module (run.py ThreadPoolExecutor), so
    mutating SOURCE would race with concurrent compile_launcher callers.
    Flags match scripts/rss_measure.py compile_launcher (no -D).
    """
    build_dir.mkdir(parents=True, exist_ok=True)
    binary = build_dir / "rss_measure"
    built = subprocess.run(
        [
            rss.cc_bin(),  # type: ignore[attr-defined]
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            str(patched_src),
            "-o",
            str(binary),
        ],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if built.returncode != 0 or not binary.is_file():
        detail = (built.stderr or built.stdout or "").strip()
        raise AssertionError(
            f"patched RSS launcher compile failed (exit {built.returncode}): {detail}"
        )
    binary.chmod(0o755)
    return binary


def test_rss_compile_patched_launcher_leaves_source_untouched(tmp: pathlib.Path) -> None:
    """Patched compile must not mutate rss.SOURCE (suite runs threaded)."""
    rss = _load_rss()
    before = rss.SOURCE
    if before != RSS_C:
        raise AssertionError(f"expected SOURCE={RSS_C}, got {before}")
    build = tmp / "rss-patched-src-guard"
    patched_src = build / "rss_measure.c"
    build.mkdir(parents=True, exist_ok=True)
    # Minimal valid C so compile succeeds; path must differ from rss.SOURCE.
    patched_src.write_text(
        RSS_C.read_text(encoding="utf-8").replace(
            "    *timed_out = 0;\n    for (;;) {",
            "    *timed_out = 0;\n"
            "    /* SOURCE-guard marker */\n"
            "    for (;;) {",
            1,
        ),
        encoding="utf-8",
    )
    # Concurrent sampler (PR #211 R4): SOURCE must stay identity-stable while
    # compile runs, not only after it returns. Flags stay O(1) so the suite
    # parent does not grow hiwater_rss (Linux wait4 inherits that into children).
    saw_sample = False
    saw_mismatch = False
    stop = threading.Event()
    started = threading.Event()

    def _sample_source() -> None:
        nonlocal saw_sample, saw_mismatch
        started.set()
        while not stop.is_set():
            saw_sample = True
            if rss.SOURCE is not before:
                saw_mismatch = True
                return

    sampler = threading.Thread(target=_sample_source, name="rss-source-guard", daemon=True)
    sampler.start()
    if not started.wait(timeout=5.0):
        stop.set()
        sampler.join(timeout=5.0)
        raise AssertionError("SOURCE sampler did not start")
    try:
        binary = _compile_patched_launcher(rss, patched_src, build)
    finally:
        stop.set()
        sampler.join(timeout=5.0)
    if not saw_sample:
        raise AssertionError("SOURCE sampler collected no concurrent samples")
    if saw_mismatch:
        raise AssertionError(
            "rss.SOURCE mutated transiently during patched compile"
        )
    if rss.SOURCE is not before or rss.SOURCE != RSS_C:
        raise AssertionError(
            f"rss.SOURCE mutated during patched compile: before={before} after={rss.SOURCE}"
        )
    if not binary.is_file():
        raise AssertionError("patched compile wrote no binary")


def test_rss_timed_overhead_catches_injected_wait_sleep(tmp: pathlib.Path) -> None:
    """Red-path: 50 ms timed-only wait delay must trip the overhead gate."""
    rss = _load_rss()
    source_before = rss.SOURCE
    src = RSS_C.read_text(encoding="utf-8")
    needle = "    *timed_out = 0;\n    for (;;) {"
    if needle not in src:
        raise AssertionError("rss_measure.c wait_for_child marker missing for injection")
    # Sleep only when timeout_ms > 0 so the untimed path stays undelayed.
    # Busy-wait 50 ms so SIGCHLD EINTR cannot cancel the injected delay
    # (a single nanosleep returns immediately when /bin/true exits).
    patched = src.replace(
        needle,
        "    *timed_out = 0;\n"
        "    if (timeout_ms > 0) {\n"
        "        double until = monotonic_ms() + 50.0;\n"
        "        while (monotonic_ms() < until) {\n"
        "            struct timespec delay = {0, 1000000L};\n"
        "            (void)nanosleep(&delay, NULL);\n"
        "        }\n"
        "    }\n"
        "    for (;;) {",
        1,
    )
    if "getpgrp() == getpid()" not in patched or "EPERM" not in patched:
        raise AssertionError("injected launcher must keep Darwin setpgid race guard")
    build = tmp / "rss-injected"
    build.mkdir(parents=True, exist_ok=True)
    injected_src = build / "rss_measure.c"
    injected_src.write_text(patched, encoding="utf-8")
    binary = _compile_patched_launcher(rss, injected_src, build)
    if rss.SOURCE is not source_before:
        raise AssertionError(
            f"rss.SOURCE mutated during injected compile: {rss.SOURCE!r}"
        )
    untimed, timed = _measure_true_timed_untimed(binary, tmp / "inj", rounds=3)
    try:
        _assert_fast_timed_overhead(untimed, timed)
    except AssertionError as exc:
        if "poll inflation" not in str(exc):
            raise
    else:
        raise AssertionError(
            f"expected injected 50 ms timed wait sleep to fail; "
            f"untimed={untimed} timed={timed}"
        )


def test_rss_launcher_retries_exec_pipe_eintr(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    true = "/bin/true" if pathlib.Path("/bin/true").is_file() else "true"
    for i in range(40):
        data = _run_launcher_json(
            launcher, [true], tmp / f"eintr-{i}.json", timeout_ms=10000
        )
        if data.get("exit_code") != 0:
            raise AssertionError(f"repeat {i} failed: {data}")


def test_rss_child_exit_126_is_not_exec_failure(tmp: pathlib.Path) -> None:
    """A child that exits 126 must return (wall, rss, 126), not raise as exec fail."""
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    prog = _compile_c(
        tmp,
        "exit126",
        "int main(void) { return 126; }\n",
    )
    wall_ms, maxrss_kb, rc = rss.run_measured(
        [str(prog)], timeout=10.0, check=False, launcher=launcher
    )
    if rc != 126:
        raise AssertionError(f"expected child exit 126, got {rc}")
    if wall_ms < 0 or maxrss_kb <= 0:
        raise AssertionError((wall_ms, maxrss_kb))
    # Real exec failures must still raise with exec_errno.
    missing = tmp / "no-such-exit126-bin"
    if missing.exists():
        missing.unlink()
    raised = False
    try:
        rss.run_measured([str(missing)], timeout=10.0, check=False, launcher=launcher)
    except rss.RssMeasureError as exc:
        raised = True
        if "exec_errno" not in str(exc):
            raise AssertionError(f"ENOENT must surface exec_errno: {exc}") from exc
    if not raised:
        raise AssertionError("missing binary must still raise RssMeasureError")


def test_rss_exec_error_has_distinct_surface(tmp: pathlib.Path) -> None:
    """Exec-pipe failures must not collapse into bare exit 127 / dropped stderr."""
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    missing = tmp / "no-such-rss-child-bin"
    if missing.exists():
        missing.unlink()
    out = tmp / "exec-miss.json"
    ran = subprocess.run(
        [
            str(launcher),
            "--out",
            str(out),
            "--stdout",
            "/dev/null",
            "--stderr",
            "/dev/null",
            "--",
            str(missing),
        ],
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    if not out.is_file():
        raise AssertionError("launcher must still write JSON on exec failure")
    data = json.loads(out.read_text(encoding="utf-8"))
    exec_errno = data.get("exec_errno")
    if not isinstance(exec_errno, int) or exec_errno <= 0:
        raise AssertionError(
            f"exec failure must set positive exec_errno in JSON, got {data}"
        )
    if data.get("exit_code") != 126:
        raise AssertionError(
            f"exec failure must use exit_code 126 (not 127), got {data}"
        )
    if ran.returncode not in (0, 126):
        raise AssertionError(f"launcher process exit unexpected: {ran.returncode}")
    # Python wrapper must surface the same distinct exec_errno, not only stderr.
    try:
        rss.run_measured([str(missing)], timeout=10.0, check=True, launcher=launcher)
    except rss.RssMeasureError as exc:
        detail = str(exc)
        if "exec_errno" not in detail and str(exec_errno) not in detail:
            raise AssertionError(
                f"RssMeasureError must name exec_errno, got {detail!r}"
            ) from exc
        if "126" not in detail and "exec" not in detail.lower():
            raise AssertionError(
                f"RssMeasureError must distinguish exec failure, got {detail!r}"
            ) from exc
    else:
        raise AssertionError("run_measured must raise on missing executable")


def test_rss_timeout_reaps_grandchild(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    pidfile = tmp / "grandchild.pid"
    script = tmp / "spawn_sleep.py"
    script.write_text(
        "import os, time, pathlib, sys\n"
        "pid = os.fork()\n"
        "if pid == 0:\n"
        "    time.sleep(30)\n"
        "    os._exit(0)\n"
        "pathlib.Path(sys.argv[1]).write_text(str(pid), encoding='utf-8')\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    wall_ms, _rss_kb, rc = rss.run_measured(
        [sys.executable, str(script), str(pidfile)],
        timeout=0.4,
        check=False,
        launcher=launcher,
    )
    if rc != 124:
        raise AssertionError(f"timeout expected exit 124, got {rc}")
    if wall_ms > 3000:
        raise AssertionError(f"timeout wall_ms too large: {wall_ms}")
    if not pidfile.is_file():
        raise AssertionError("grandchild pid file was not written")
    gpid = int(pidfile.read_text(encoding="utf-8").strip())
    # Bounded wait-for-exit poll: killpg can race with the grandchild exiting.
    # A zombie still answers os.kill(pid, 0); treat that as exited.
    deadline = time.monotonic() + 1.0
    while True:
        try:
            os.kill(gpid, 0)
        except OSError:
            return
        try:
            if _pid_is_zombie(gpid):
                return
        except (ProcessLookupError, FileNotFoundError):
            return
        except OSError as exc:
            if getattr(exc, "errno", None) == 3:
                return
            raise
        if time.monotonic() >= deadline:
            break
        time.sleep(0.02)
    raise AssertionError(f"timeout left grandchild {gpid} running")


def _pid_is_zombie(pid: int) -> bool:
    """Return True when pid exists only as a zombie.

    Linux uses /proc/<pid>/stat. Darwin (no /proc) falls back to
    `ps -o stat= -p <pid>` and treats a leading 'Z' as zombie.
    """
    stat = pathlib.Path(f"/proc/{pid}/stat")
    try:
        is_file = stat.is_file()
    except (ProcessLookupError, FileNotFoundError):
        return False
    except OSError as exc:
        if getattr(exc, "errno", None) == 3:
            return False
        is_file = False

    if is_file:
        try:
            body = stat.read_text(encoding="utf-8")
        except (ProcessLookupError, FileNotFoundError):
            return False
        except OSError:
            return False
        # /proc/pid/stat: pid (comm) state ...
        close = body.rfind(")")
        if close < 0 or close + 2 >= len(body):
            return False
        return body[close + 2] == "Z"
    # Darwin / other hosts without /proc: ask ps.
    try:
        ran = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)],
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    status = (ran.stdout or "").strip()
    if not status:
        return False
    return status[0] == "Z"


def test_pid_is_zombie_handles_proc_stat_esrch(tmp: pathlib.Path) -> None:
    """_pid_is_zombie must handle ESRCH / ProcessLookupError on /proc/<pid>/stat without raising."""
    _ = tmp
    orig_is_file = pathlib.Path.is_file

    def fake_is_file(path_obj: pathlib.Path) -> bool:
        if str(path_obj).startswith("/proc/"):
            raise ProcessLookupError(3, "No such process", str(path_obj))
        return orig_is_file(path_obj)

    with unittest.mock.patch.object(pathlib.Path, "is_file", fake_is_file):
        if _pid_is_zombie(99999) is not False:
            raise AssertionError("expected _pid_is_zombie to return False on ESRCH is_file")

    orig_read_text = pathlib.Path.read_text

    def fake_read_text(path_obj: pathlib.Path, *args: object, **kwargs: object) -> str:
        if str(path_obj).startswith("/proc/"):
            raise ProcessLookupError(3, "No such process", str(path_obj))
        return orig_read_text(path_obj, *args, **kwargs)

    with unittest.mock.patch.object(pathlib.Path, "read_text", fake_read_text):
        if _pid_is_zombie(os.getpid()) is not False:
            raise AssertionError("expected _pid_is_zombie to return False on ESRCH read_text")



def test_rss_timeout_ms_rejects_invalid(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    ran = subprocess.run(
        [str(launcher), "--timeout-ms", "abc", "--", "/bin/true"],
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if ran.returncode == 0:
        raise AssertionError("invalid --timeout-ms must fail closed")


def test_selfhost_edit_invalidates_cached_unit(tmp: pathlib.Path) -> None:
    spec = importlib.util.spec_from_file_location("bench_baseline", BENCH_BASELINE)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot load {BENCH_BASELINE}")
    bench_baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench_baseline)

    tree = tmp / "selfhost"
    src_util = ROOT / "selfhost" / "util.kr"
    if not src_util.is_file():
        raise AssertionError(f"missing {src_util}")
    tree.mkdir()
    (tree / "util.kr").write_text(src_util.read_text(encoding="utf-8"), encoding="utf-8")
    edited = bench_baseline.touch_one_selfhost_file(tree)
    text = edited.read_text(encoding="utf-8")
    if "b3 * 16777216 + 0" not in text and "+ 0" not in text:
        raise AssertionError("selfhost edit must change a real token, not only whitespace")
    if text == src_util.read_text(encoding="utf-8"):
        raise AssertionError("selfhost edit left util.kr unchanged")

    env = os.environ.copy()
    env["KRAIT_BIN"] = KRAIT
    env["KRAIT_TEST_LINK"] = LINK_FLAG
    crate = tmp / "miss.kr"
    crate.write_text(
        "fn f0(x: i32) -> i32 { x + 1 }\nfn main() -> i32 { f0(1) }\n",
        encoding="utf-8",
    )
    cache = tmp / "miss-cache"
    out = tmp / "miss-bin"
    tel = tmp / "miss-tel.txt"
    cmd = [
        KRAIT,
        "build",
        str(crate),
        "--debug",
        LINK_FLAG,
        "--cache-dir",
        str(cache),
        "--telemetry",
        "--telemetry-out",
        str(tel),
        "-o",
        str(out),
        *TARGET_ARGS,
    ]
    first = subprocess.run(
        cmd, cwd=ROOT, env=env, text=True, capture_output=True, check=False, timeout=60
    )
    if first.returncode != 0:
        raise AssertionError(first.stderr or first.stdout)
    crate.write_text(
        "fn f0(x: i32) -> i32 { x + 2 }\nfn main() -> i32 { f0(1) }\n",
        encoding="utf-8",
    )
    second = subprocess.run(
        cmd, cwd=ROOT, env=env, text=True, capture_output=True, check=False, timeout=60
    )
    if second.returncode != 0:
        raise AssertionError(second.stderr or second.stdout)
    parsed = bench_baseline.parse_telemetry(tel.read_text(encoding="utf-8"))
    if parsed.get("misses", 0) < 1:
        raise AssertionError(f"edited unit must miss the object cache: {parsed}")


def test_rss_child_stdout_does_not_corrupt_json(tmp: pathlib.Path) -> None:
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    out = tmp / "child-stdout.txt"
    wall_ms, maxrss_kb, rc = rss.run_measured(
        [sys.executable, "-c", "print('child-stdout-marker')"],
        timeout=10.0,
        check=False,
        launcher=launcher,
        capture_stdout_path=str(out),
    )
    if rc != 0:
        raise AssertionError(f"python child exited {rc}")
    text = out.read_text(encoding="utf-8")
    if "child-stdout-marker" not in text:
        raise AssertionError(text)
    if wall_ms < 0 or maxrss_kb <= 0:
        raise AssertionError((wall_ms, maxrss_kb))


def test_bench_runtime_quick_json_rss_metadata(tmp: pathlib.Path) -> None:
    if not BENCH_RUNTIME.is_file():
        raise AssertionError(f"missing {BENCH_RUNTIME}")
    env = os.environ.copy()
    env["KRAIT_BIN"] = KRAIT
    ran = subprocess.run(
        [
            sys.executable,
            str(BENCH_RUNTIME),
            "--quick",
            "--json",
            "--out-dir",
            str(tmp / "bench-out"),
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    data = json.loads(ran.stdout)
    for key in ("os", "arch", "cc", "date_utc", "link", "rss_method", "rss_floor_kb"):
        if key not in data:
            raise AssertionError(f"bench-runtime JSON missing {key}: {data}")
    if data["rss_method"] != "c-wait4-launcher":
        raise AssertionError(f"unexpected rss_method: {data['rss_method']}")
    if not isinstance(data["rss_floor_kb"], int) or data["rss_floor_kb"] <= 0:
        raise AssertionError(f"rss_floor_kb must be a positive int: {data}")
    if data["rss_floor_kb"] >= 10_240:
        raise AssertionError(
            f"rss_floor_kb still looks like Python hiwater_rss: {data['rss_floor_kb']}"
        )
    rows = [row for row in data.get("results", []) if row.get("runtime") in ("krait", "rust-llvm")]
    if not rows:
        raise AssertionError(f"missing krait/rust rows: {data}")
    for row in rows:
        if row["maxrss_kb"] >= 40_960:
            raise AssertionError(
                f"{row['runtime']} {row['kernel']} RSS looks like Python floor: {row}"
            )


def _validate_baseline_row(row: dict, *, expect_tag: str | None = None) -> None:
    for key in REQUIRED_ROW_KEYS:
        if key not in row:
            raise AssertionError(f"baseline row missing {key}: {row}")
    if row["schema_version"] != "krait.baseline.v1":
        raise AssertionError(row["schema_version"])
    if row["cache_state"] not in ("cold", "warm"):
        raise AssertionError(row["cache_state"])
    tag = row["release_tag"]
    if not isinstance(tag, str) or not tag:
        raise AssertionError(f"release_tag must be a non-empty string, got {tag!r}")
    if expect_tag is not None:
        if tag != expect_tag:
            raise AssertionError(f"expected release_tag {expect_tag!r}, got {tag!r}")
    else:
        if SEMVER_TAG_RE.fullmatch(tag) is None:
            raise AssertionError(f"release_tag must match SemVer pattern, got {tag!r}")
    sha = row["commit_sha"]
    if not isinstance(sha, str) or SHA40_RE.fullmatch(sha) is None:
        raise AssertionError(
            f"commit_sha must be a 40-char lowercase hex SHA, got {sha!r}"
        )
    valid_platforms = set(TARGET_OS_ARCH.values())
    platform_pair = (row.get("os"), row.get("arch"))
    if platform_pair not in valid_platforms:
        raise AssertionError(
            f"unknown (os, arch) platform {platform_pair}; want one of {sorted(valid_platforms)}"
        )
    if row["rss_method"] != "c-wait4-launcher":
        raise AssertionError(row["rss_method"])
    if not isinstance(row["rss_floor_kb"], int) or row["rss_floor_kb"] < 0:
        raise AssertionError(row["rss_floor_kb"])
    compile_block = row["compile"]
    if not isinstance(compile_block, dict):
        raise TypeError("compile must be an object")
    for section in ("selfhost", "incremental", "examples"):
        if section not in compile_block:
            raise AssertionError(f"compile missing {section}")
    runtime = row["runtime"]
    if not isinstance(runtime, dict):
        raise TypeError("runtime must be an object")
    prove = row["prove"]
    if not isinstance(prove, dict):
        raise TypeError("prove must be an object")


def test_bench_baseline_smoke_cold_warm(tmp: pathlib.Path) -> None:
    if not BENCH_BASELINE.is_file():
        raise AssertionError(f"missing {BENCH_BASELINE}")
    out = tmp / "smoke.jsonl"
    env = os.environ.copy()
    env["KRAIT_BIN"] = KRAIT
    cmd = [
        sys.executable,
        str(BENCH_BASELINE),
        "--krait-bin",
        KRAIT,
        "--source-root",
        str(ROOT),
        "--release-tag",
        "smoke",
        "--commit-sha",
        "0" * 40,
        "--bootstrap-tag",
        "v0.1.11",
        "--out",
        str(out),
        "--cache-state",
        "both",
        "--repeats",
        "1",
        "--skip-runtime",
        "--skip-prove",
        "--quick",
    ]
    if TARGET_ARGS:
        env["KRAIT_TARGET"] = TARGET_ARGS[-1]
    env["KRAIT_TEST_LINK"] = LINK_FLAG
    ran = subprocess.run(
        cmd,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=180,
    )
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    if not out.is_file():
        raise AssertionError("baseline smoke did not write JSONL")
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    states = {row.get("cache_state") for row in rows}
    if states != {"cold", "warm"}:
        raise AssertionError(f"expected cold and warm rows, got {states}")
    for row in rows:
        _validate_baseline_row(row, expect_tag="smoke")
        selfhost = row["compile"]["selfhost"]
        for key in ("wall_ms", "maxrss_kb", "disk_bytes", "telemetry"):
            if key not in selfhost:
                raise AssertionError(f"selfhost missing {key}: {selfhost}")
        if selfhost["wall_ms"] < 0 or selfhost["maxrss_kb"] <= 0:
            raise AssertionError(selfhost)
    leftover_cache = list(tmp.glob("**/.krait-cache"))
    if leftover_cache:
        raise AssertionError(f"smoke left cache dirs: {leftover_cache}")


def _validate_baselines_file(path: pathlib.Path) -> None:
    if not path.is_file():
        raise AssertionError(f"missing {path}")
    raw = path.read_text(encoding="utf-8")
    if not raw.endswith("\n"):
        raise AssertionError(f"{path.name} must be newline-terminated")
    rows: list[dict] = []
    for i, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            raise AssertionError(f"blank JSONL line {i} in {path.name}")
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"malformed JSONL line {i} in {path.name}: {exc}") from exc
        if not isinstance(row, dict):
            raise TypeError(f"JSONL line {i} is not an object in {path.name}")
        rows.append(row)
    seen: set[tuple[str, str, str, str]] = set()
    tag_commits: dict[str, str] = {}
    group_states: dict[tuple[str, str, str], set[str]] = {}
    v0111_rows: list[dict] = []
    for row in rows:
        _validate_baseline_row(row)
        tag = row["release_tag"]
        sha = row["commit_sha"]
        key = (
            tag,
            row["os"],
            row["arch"],
            row["cache_state"],
        )
        if key in seen:
            raise AssertionError(f"duplicate baseline key {key}")
        seen.add(key)
        if tag in tag_commits and tag_commits[tag] != sha:
            raise AssertionError(
                f"release {tag} has conflicting commit_shas: {tag_commits[tag]} vs {sha}"
            )
        tag_commits[tag] = sha
        group_key = (tag, row["os"], row["arch"])
        group_states.setdefault(group_key, set()).add(row["cache_state"])
        if tag == "v0.1.11":
            if sha != V0111_COMMIT:
                raise AssertionError(
                    f"commit_sha must be v0.1.11 {V0111_COMMIT}, got {sha}"
                )
            v0111_rows.append(row)
        compile_block = row["compile"]
        selfhost = compile_block["selfhost"]
        for metric in ("wall_ms", "maxrss_kb"):
            if selfhost[metric] < 0:
                raise AssertionError(selfhost)
        runtime = row["runtime"]
        if runtime.get("skipped") is True:
            if not runtime.get("reason"):
                raise AssertionError("skipped runtime needs a reason")
        else:
            if runtime.get("quick") is not False:
                raise AssertionError("snapshot runtime must record quick: false")
            results = runtime.get("results")
            if not isinstance(results, list) or not results:
                raise AssertionError("runtime results missing")
        host_edit = compile_block.get("incremental", {}).get("selfhost_edit")
        if not isinstance(host_edit, dict):
            raise TypeError("baseline rows must include selfhost_edit")
        misses = host_edit.get("telemetry", {}).get("misses", 0)
        if misses < 1:
            raise AssertionError(
                f"selfhost 1-file edit must invalidate a unit, misses={misses}"
            )
    if len(v0111_rows) < 2:
        raise AssertionError("expected at least cold and warm v0.1.11 rows")
    if not group_states:
        raise AssertionError("expected at least one baseline group")
    for group_key, group_s in group_states.items():
        if group_s != {"cold", "warm"}:
            raise AssertionError(
                f"baseline group {group_key} must contain cold and warm rows, got {sorted(group_s)}"
            )
    expected_platforms = set(TARGET_OS_ARCH.values())
    for tag in tag_commits:
        if tag == "v0.1.11":
            continue
        platforms = {
            (os_name, arch) for (t, os_name, arch) in group_states if t == tag
        }
        if not expected_platforms.issubset(platforms):
            raise AssertionError(
                f"{tag} missing platforms: {expected_platforms - platforms}"
            )


def test_baselines_jsonl_schema_v0111(tmp: pathlib.Path) -> None:
    _ = tmp
    _validate_baselines_file(BASELINES)
    if not REPORT.is_file():
        raise AssertionError(f"missing {REPORT}")
    text = REPORT.read_text(encoding="utf-8")
    for needle in (
        "v0.1.11",
        V0111_COMMIT,
        "c-wait4-launcher",
        "rss_floor_kb",
        "Top 3",
        "#192",
        "MITNC-1.0",
        "source-available",
    ):
        if needle not in text:
            raise AssertionError(f"baseline report missing {needle!r}")


def test_perf_scripts_leave_repo_clean(tmp: pathlib.Path) -> None:
    _ = tmp
    banned = [
        ROOT / "scripts" / "rss_measure",
        ROOT / "scripts" / "rss_measure.exe",
        ROOT / ".krait-cache-perf164",
    ]
    for path in banned:
        if path.exists():
            raise AssertionError(f"leftover artifact {path}")
    for path in ROOT.glob("**/rss_measure"):
        if path.is_file() and path.suffix == "":
            raise AssertionError(f"compiled launcher checked into tree: {path}")


def test_baselines_jsonl_schema_mutations_fail_closed(tmp: pathlib.Path) -> None:
    if not BASELINES.is_file():
        raise AssertionError(f"missing {BASELINES}")
    raw = BASELINES.read_text(encoding="utf-8")
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]

    def find_index(tag: str, os_name: str, arch: str, cache_state: str) -> int:
        for idx, r in enumerate(rows):
            if (
                r.get("release_tag") == tag
                and r.get("os") == os_name
                and r.get("arch") == arch
                and r.get("cache_state") == cache_state
            ):
                return idx
        raise KeyError(f"row not found: {(tag, os_name, arch, cache_state)}")

    idx_v0112_linux_x86_cold = find_index("v0.1.12", "linux", "x86_64", "cold")
    idx_v0112_linux_x86_warm = find_index("v0.1.12", "linux", "x86_64", "warm")
    idx_v0112_linux_arm_cold = find_index("v0.1.12", "linux", "aarch64", "cold")
    idx_v0112_darwin_arm_cold = find_index("v0.1.12", "darwin", "arm64", "cold")
    idx_v0112_darwin_arm_warm = find_index("v0.1.12", "darwin", "arm64", "warm")

    def assert_rejected(mutated: list[dict], label: str) -> None:
        target = tmp / f"{label}.jsonl"
        target.write_text(
            "".join(json.dumps(r) + "\n" for r in mutated), encoding="utf-8"
        )
        try:
            _validate_baselines_file(target)
        except (AssertionError, TypeError):
            return
        raise AssertionError(f"expected mutation to fail closed: {label}")

    # 1. release_tag: None
    m = [dict(r) for r in rows]
    m[idx_v0112_linux_x86_cold]["release_tag"] = None
    assert_rejected(m, "release_tag_none")

    # 2. malformed release_tag
    for bad_tag in ("garbage", "v1", "0.1.12", "v0.1.12-rc0", "", 123):
        m = [dict(r) for r in rows]
        m[idx_v0112_linux_x86_cold]["release_tag"] = bad_tag
        assert_rejected(m, f"bad_tag_{bad_tag}")

    # 3. missing warm row for non-v0.1.11 (v0.1.12 linux x86_64)
    m = [dict(r) for i, r in enumerate(rows) if i != idx_v0112_linux_x86_warm]
    assert_rejected(m, "missing_v0112_warm_row")

    # 4. missing cold row for non-v0.1.11 (v0.1.12 linux x86_64)
    m = [dict(r) for i, r in enumerate(rows) if i != idx_v0112_linux_x86_cold]
    assert_rejected(m, "missing_v0112_cold_row")

    # 5. missing both darwin-arm64 rows
    darwin_indices = {idx_v0112_darwin_arm_cold, idx_v0112_darwin_arm_warm}
    m = [dict(r) for i, r in enumerate(rows) if i not in darwin_indices]
    assert_rejected(m, "missing_darwin_arm64_rows")

    # 6. short commit_sha
    m = [dict(r) for r in rows]
    m[idx_v0112_linux_x86_cold]["commit_sha"] = "fdbb22"
    assert_rejected(m, "short_commit_sha")

    # 7. non-hex commit_sha
    m = [dict(r) for r in rows]
    m[idx_v0112_linux_x86_cold]["commit_sha"] = "g" * 40
    assert_rejected(m, "nonhex_commit_sha")

    # 8. commit_sha: None
    m = [dict(r) for r in rows]
    m[idx_v0112_linux_x86_cold]["commit_sha"] = None
    assert_rejected(m, "none_commit_sha")

    # 9. uppercase hex commit_sha
    m = [dict(r) for r in rows]
    m[idx_v0112_linux_x86_cold]["commit_sha"] = "F" * 40
    assert_rejected(m, "uppercase_commit_sha")

    # 10. duplicate (release_tag, os, arch, cache_state) with differing commit_sha
    m = [dict(r) for r in rows]
    dupe = dict(rows[idx_v0112_linux_x86_cold])
    dupe["commit_sha"] = "0" * 40
    m.append(dupe)
    assert_rejected(m, "duplicate_group_differing_sha")

    # 11. conflicting commit_sha across rows for same release_tag
    m = [dict(r) for r in rows]
    m[idx_v0112_linux_arm_cold]["commit_sha"] = "1" * 40
    assert_rejected(m, "conflicting_release_commit_sha")

    # 12. simulated v0.1.13 missing platforms
    m = [dict(r) for r in rows]
    v0113_cold = dict(rows[idx_v0112_linux_x86_cold])
    v0113_cold["release_tag"] = "v0.1.13"
    v0113_warm = dict(rows[idx_v0112_linux_x86_warm])
    v0113_warm["release_tag"] = "v0.1.13"
    m.extend([v0113_cold, v0113_warm])
    assert_rejected(m, "v0113_missing_platforms")

    # 13. unknown os or arch platform
    for bad_os, bad_arch in (("solaris", "x86_64"), ("linux", "riscv64"), (None, "x86_64")):
        m = [dict(r) for r in rows]
        m[idx_v0112_linux_x86_cold]["os"] = bad_os
        m[idx_v0112_linux_x86_cold]["arch"] = bad_arch
        assert_rejected(m, f"bad_platform_{bad_os}_{bad_arch}")

    # 14. _validate_baseline_row unit rejections
    for bad_tag in (None, "garbage", "v1", "", 123):
        bad_row = dict(rows[idx_v0112_linux_x86_cold])
        bad_row["release_tag"] = bad_tag
        try:
            _validate_baseline_row(bad_row)
        except (AssertionError, TypeError):
            continue
        raise AssertionError(
            f"expected _validate_baseline_row to reject tag {bad_tag!r}"
        )

    for bad_sha in (None, "fdbb22", "g" * 40, "F" * 40, "0" * 39, "0" * 41):
        bad_row = dict(rows[idx_v0112_linux_x86_cold])
        bad_row["commit_sha"] = bad_sha
        try:
            _validate_baseline_row(bad_row)
        except (AssertionError, TypeError):
            continue
        raise AssertionError(
            f"expected _validate_baseline_row to reject sha {bad_sha!r}"
        )

    for bad_os, bad_arch in (("solaris", "x86_64"), ("linux", "riscv64"), (None, "x86_64")):
        bad_row = dict(rows[idx_v0112_linux_x86_cold])
        bad_row["os"] = bad_os
        bad_row["arch"] = bad_arch
        try:
            _validate_baseline_row(bad_row)
        except (AssertionError, TypeError):
            continue
        raise AssertionError(
            f"expected _validate_baseline_row to reject platform {(bad_os, bad_arch)!r}"
        )


def test_baselines_jsonl_schema_concurrent_thread_safe(tmp: pathlib.Path) -> None:
    errors: list[Exception] = []

    def runner() -> None:
        try:
            for _ in range(20):
                test_baselines_jsonl_schema_v0111(tmp)
        except Exception as exc:
            errors.append(exc)

    def mutator() -> None:
        try:
            for _ in range(20):
                test_baselines_jsonl_schema_mutations_fail_closed(tmp)
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=runner)
    t2 = threading.Thread(target=mutator)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    if errors:
        raise AssertionError(f"concurrent schema test raced: {errors[0]}") from errors[0]


