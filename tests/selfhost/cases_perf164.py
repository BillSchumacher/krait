"""Issue #164 baseline, C wait4 RSS launcher, and JSONL schema tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import signal
import subprocess
import sys

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS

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
    raised = False
    try:
        rss.run_measured([missing], timeout=10.0, check=True, launcher=launcher)
    except rss.RssMeasureError:
        raised = True
    if not raised:
        raise AssertionError("missing executable must fail loudly")
    _wall, _rss_kb, miss_rc = rss.run_measured(
        [missing], timeout=10.0, check=False, launcher=launcher
    )
    if miss_rc == 0:
        raise AssertionError("missing executable must not exit 0")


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
    if expect_tag is not None and row["release_tag"] != expect_tag:
        raise AssertionError(row["release_tag"])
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


def test_baselines_jsonl_schema_v0111(tmp: pathlib.Path) -> None:
    _ = tmp
    if not BASELINES.is_file():
        raise AssertionError(f"missing {BASELINES}")
    raw = BASELINES.read_text(encoding="utf-8")
    if not raw.endswith("\n"):
        raise AssertionError("baselines.jsonl must be newline-terminated")
    rows: list[dict] = []
    for i, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            raise AssertionError(f"blank JSONL line {i}")
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"malformed JSONL line {i}: {exc}") from exc
        if not isinstance(row, dict):
            raise TypeError(f"JSONL line {i} is not an object")
        rows.append(row)
    if len(rows) < 2:
        raise AssertionError("expected at least cold and warm v0.1.11 rows")
    seen: set[tuple[str, str, str]] = set()
    states: set[str] = set()
    for row in rows:
        _validate_baseline_row(row, expect_tag="v0.1.11")
        if row["commit_sha"] != V0111_COMMIT:
            raise AssertionError(f"commit_sha must be v0.1.11 {V0111_COMMIT}, got {row['commit_sha']}")
        key = (row["release_tag"], row["commit_sha"], row["cache_state"])
        if key in seen:
            raise AssertionError(f"duplicate baseline key {key}")
        seen.add(key)
        states.add(row["cache_state"])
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
    if states != {"cold", "warm"}:
        raise AssertionError(f"JSONL must contain cold and warm rows, got {states}")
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
