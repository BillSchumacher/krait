"""Issue #200 baseline timeout, RSS exec_stage, disk gates, and Darwin helpers.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import pathlib
import subprocess
import sys

from harness import ROOT

BENCH_BASELINE = ROOT / "scripts" / "bench-baseline.py"
BENCH_COMPARE = ROOT / "scripts" / "bench_compare.py"
RSS_PY = ROOT / "scripts" / "rss_measure.py"
RSS_C = ROOT / "scripts" / "rss_measure.c"
RELEASE_YML = ROOT / ".github" / "workflows" / "release.yml"
CI_BOOTSTRAP = ROOT / "scripts" / "ci-bootstrap.sh"
CASES_PERF164 = ROOT / "tests" / "selfhost" / "cases_perf164.py"


def _load_module(path: pathlib.Path, name: str):
    if not path.is_file():
        raise AssertionError(f"missing {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_bench_baseline():
    return _load_module(BENCH_BASELINE, "bench_baseline_issue200")


def _load_bench_compare():
    return _load_module(BENCH_COMPARE, "bench_compare_issue200")


def _load_rss():
    sys.path.insert(0, str(ROOT / "scripts"))
    import rss_measure  # type: ignore

    return rss_measure


def _sample_row(
    *,
    tag: str,
    os_name: str = "linux",
    arch: str = "x86_64",
    link: str = "--static",
    cache_state: str = "cold",
    wall_ms: float = 100.0,
    maxrss_kb: int = 1000,
    binary_bytes: int = 800_000,
    cache_bytes: int = 1000,
    temp_bytes: int = 1000,
) -> dict:
    total = binary_bytes + cache_bytes + temp_bytes
    return {
        "schema_version": "krait.baseline.v1",
        "release_tag": tag,
        "commit_sha": "a" * 40,
        "bootstrap_tag": "v0.1.11",
        "os": os_name,
        "arch": arch,
        "cc": "cc",
        "date_utc": "2026-01-01T00:00:00Z",
        "link": link,
        "cache_state": cache_state,
        "rss_method": "c-wait4-launcher",
        "rss_floor_kb": 100,
        "compile": {
            "selfhost": {
                "wall_ms": wall_ms,
                "maxrss_kb": maxrss_kb,
                "disk_bytes": {
                    "binary_bytes": binary_bytes,
                    "cache_bytes": cache_bytes,
                    "temp_bytes": temp_bytes,
                    "total_bytes": total,
                },
            },
            "incremental": {},
            "examples": [],
        },
        "runtime": {
            "skipped": False,
            "quick": False,
            "n": {"sum_loop": 1_000_000},
            "results": [
                {
                    "runtime": "krait",
                    "kernel": "sum_loop",
                    "n": 1_000_000,
                    "wall_ms": wall_ms,
                    "maxrss_kb": maxrss_kb,
                    "binary_bytes": binary_bytes,
                }
            ],
        },
        "prove": {"skipped": True, "reason": "unit-test stub"},
        "quick": False,
    }


def test_compile_timeout_default_env_cli_precedence(tmp: pathlib.Path) -> None:
    """COMPILE_TIMEOUT_S defaults to 900; env then CLI override with validation."""
    _ = tmp
    bench = _load_bench_baseline()
    if not hasattr(bench, "resolve_compile_timeout"):
        raise AssertionError("bench-baseline.py must expose resolve_compile_timeout")
    if float(bench.COMPILE_TIMEOUT_S) != 900.0:
        raise AssertionError(
            f"COMPILE_TIMEOUT_S must default to 900.0, got {bench.COMPILE_TIMEOUT_S!r}"
        )
    if bench.resolve_compile_timeout() != 900.0:
        raise AssertionError("resolve_compile_timeout() must return 900.0 by default")

    env_only = bench.resolve_compile_timeout(environ={"KRAIT_BASELINE_COMPILE_TIMEOUT_S": "600"})
    if env_only != 600.0:
        raise AssertionError(f"env override failed: {env_only}")

    cli_wins = bench.resolve_compile_timeout(
        cli_value=450.0,
        environ={"KRAIT_BASELINE_COMPILE_TIMEOUT_S": "600"},
    )
    if cli_wins != 450.0:
        raise AssertionError(f"CLI must override env: {cli_wins}")

    for bad in (0, -1.0, float("nan"), float("inf"), "abc", True, None):
        raised = False
        try:
            if bad is None:
                bench.resolve_compile_timeout(
                    environ={"KRAIT_BASELINE_COMPILE_TIMEOUT_S": ""}
                )
                # empty env falls through to default
                continue
            if isinstance(bad, str):
                bench.resolve_compile_timeout(
                    environ={"KRAIT_BASELINE_COMPILE_TIMEOUT_S": bad}
                )
            else:
                bench.resolve_compile_timeout(cli_value=bad)
        except (SystemExit, ValueError, TypeError):
            raised = True
        if bad == "":
            continue
        if not raised and bad is not None:
            raise AssertionError(f"invalid compile timeout {bad!r} must fail closed")

    # Empty/whitespace env must fall back to default, not silently become 0.
    empty_env = bench.resolve_compile_timeout(
        environ={"KRAIT_BASELINE_COMPILE_TIMEOUT_S": "   "}
    )
    if empty_env != 900.0:
        raise AssertionError(f"blank env must use default 900, got {empty_env}")

    # CLI flag must exist on the capture parser.
    help_ran = subprocess.run(
        [sys.executable, str(BENCH_BASELINE), "--help"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    if "--compile-timeout" not in (help_ran.stdout + help_ran.stderr):
        raise AssertionError("--compile-timeout CLI flag missing from --help")


def test_release_yml_upload_baseline_on_failed_compare(tmp: pathlib.Path) -> None:
    """Upload baseline JSONL must survive a failed --compare and warn if missing."""
    _ = tmp
    text = RELEASE_YML.read_text(encoding="utf-8")
    # Locate the Upload baseline JSONL step specifically.
    if "Upload baseline JSONL" not in text:
        raise AssertionError("release.yml missing Upload baseline JSONL step")
    block = text.split("Upload baseline JSONL", 1)[1].split("publish:", 1)[0]
    want_if = (
        "${{ !cancelled() && github.event_name == 'workflow_dispatch' "
        "&& inputs.capture_baseline }}"
    )
    if want_if not in block and "!cancelled()" not in block:
        raise AssertionError(
            "Upload baseline JSONL must use !cancelled() so failed compare "
            f"still uploads; block=\n{block}"
        )
    if "if-no-files-found: warn" not in block:
        raise AssertionError(
            "Upload baseline JSONL must use if-no-files-found: warn "
            f"(not error); block=\n{block}"
        )
    if "if-no-files-found: error" in block:
        raise AssertionError(
            "Upload baseline JSONL must not keep if-no-files-found: error"
        )
    # YAML must still parse.
    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None
    if yaml is not None:
        parsed = yaml.safe_load(text)
        if not isinstance(parsed, dict) or "jobs" not in parsed:
            raise AssertionError("release.yml failed to parse as a workflow")


def test_bench_compare_disk_fields_and_noise_floor(tmp: pathlib.Path) -> None:
    """Gate cache/temp/total bytes with >10% and >=64KiB absolute floor."""
    _ = tmp
    bench = _load_bench_baseline()
    thresholds = bench.CompareThresholds()
    # Small fixtures (~4 KiB cache) must not flake on a large relative delta.
    prev = _sample_row(
        tag="v0.1.11",
        binary_bytes=800_000,
        cache_bytes=4000,
        temp_bytes=30_000,
    )
    small_cache = _sample_row(
        tag="cand",
        binary_bytes=800_000,
        cache_bytes=5000,  # +25% but only +1KiB absolute
        temp_bytes=30_000,
    )
    report = bench.compare_rows([prev], [small_cache], thresholds)
    cache_hits = [
        item
        for item in report["regressions"]
        if item.get("metric") == "cache_bytes"
    ]
    if cache_hits:
        raise AssertionError(
            f"sub-64KiB cache delta must not regress: {cache_hits}"
        )

    # Large absolute + relative disk growth must flag each gated field.
    big = _sample_row(
        tag="cand",
        binary_bytes=800_000 + 100_000,
        cache_bytes=4000 + 80_000,
        temp_bytes=30_000 + 80_000,
    )
    report = bench.compare_rows([prev], [big], thresholds)
    for metric in ("binary_bytes", "cache_bytes", "temp_bytes", "total_bytes"):
        if not any(item.get("metric") == metric for item in report["regressions"]):
            raise AssertionError(
                f"expected {metric} regression for large disk growth: {report}"
            )

    # Absent disk fields must not crash.
    no_disk = _sample_row(tag="cand")
    del no_disk["compile"]["selfhost"]["disk_bytes"]
    report = bench.compare_rows([prev], [no_disk], thresholds)
    if report["summary"]["status"] == "PASS" and not report["skipped"]:
        raise AssertionError(
            f"missing disk_bytes should SKIPPED/INCOMPLETE, not silent PASS: {report}"
        )


def test_bench_compare_byte_validation_and_raw_truncation(tmp: pathlib.Path) -> None:
    """Byte metrics reject non-integers; huge raw values are truncated in errors."""
    _ = tmp
    cmp = _load_bench_compare()
    # Non-integer float must fail closed (not truncate via int()).
    for bad in (1.5, True, "100", -1, float("nan"), float("inf")):
        raised = False
        detail = ""
        try:
            cmp._parse_byte_count("binary_bytes", bad)
        except SystemExit as exc:
            raised = True
            detail = str(exc)
        except AttributeError:
            # Fall back through extract path if helper name differs.
            prev = _sample_row(tag="v0.1.11")
            cand = _sample_row(tag="cand")
            cand["compile"]["selfhost"]["disk_bytes"]["binary_bytes"] = bad
            try:
                cmp.compare_rows([prev], [cand], cmp.CompareThresholds())
            except SystemExit as exc:
                raised = True
                detail = str(exc)
        if not raised:
            raise AssertionError(f"byte field value {bad!r} must fail closed")
        if bad is True or (isinstance(bad, float) and not math.isfinite(bad)):
            continue

    # Oversized raw must not dump hundreds of digits into the error text.
    huge = 10**400
    raised = False
    detail = ""
    try:
        if hasattr(cmp, "_parse_nonneg_number"):
            cmp._parse_nonneg_number("wall_ms", huge)
        else:
            raise AssertionError("missing _parse_nonneg_number")
    except SystemExit as exc:
        raised = True
        detail = str(exc)
    if not raised:
        raise AssertionError("10**400 must fail closed")
    if "0" * 100 in detail or len(detail) > 200:
        raise AssertionError(
            f"oversized raw must be truncated/summarized in error, got {detail!r}"
        )


def test_bench_compare_huge_byte_fields_fail_closed(tmp: pathlib.Path) -> None:
    """binary/temp/cache/total bytes of 10**400 must SystemExit without traceback."""
    _ = tmp
    bench = _load_bench_baseline()
    prev = _sample_row(tag="v0.1.11")
    thresholds = bench.CompareThresholds()
    for field in ("binary_bytes", "temp_bytes", "cache_bytes", "total_bytes"):
        cand = _sample_row(tag="cand")
        cand["compile"]["selfhost"]["disk_bytes"][field] = 10**400
        raised = False
        detail = ""
        try:
            bench.compare_rows([prev], [cand], thresholds)
        except SystemExit as exc:
            raised = True
            detail = str(exc)
        except OverflowError as exc:
            raise AssertionError(
                f"{field}=10**400 must raise SystemExit, not OverflowError traceback"
            ) from exc
        if not raised:
            raise AssertionError(f"{field}=10**400 must fail closed via SystemExit")
        if "convertible to float" not in detail and field not in detail:
            raise AssertionError(
                f"{field}=10**400 error must name the field/conversion, got {detail!r}"
            )
        if "0" * 100 in detail or len(detail) > 200:
            raise AssertionError(
                f"{field}=10**400 error must truncate raw, got {detail!r}"
            )

    # CLI path must also fail closed (no traceback on stderr).
    base = tmp / "prev-huge.jsonl"
    cand_path = tmp / "cand-huge.jsonl"
    bad = _sample_row(tag="cand")
    bad["compile"]["selfhost"]["disk_bytes"]["binary_bytes"] = 10**400
    base.write_text(json.dumps(prev) + "\n", encoding="utf-8")
    cand_path.write_text(json.dumps(bad) + "\n", encoding="utf-8")
    ran = subprocess.run(
        [
            sys.executable,
            str(BENCH_BASELINE),
            "--compare",
            "v0.1.11",
            "--baselines",
            str(base),
            "--candidate",
            str(cand_path),
            "--fail-on-regression",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if ran.returncode == 0:
        raise AssertionError("CLI must exit non-zero for binary_bytes=10**400")
    combined = ran.stdout + ran.stderr
    if "OverflowError" in combined and "Traceback" in combined:
        raise AssertionError(
            f"CLI must not dump OverflowError traceback:\n{combined}"
        )
    if "binary_bytes" not in combined and "convertible" not in combined.lower():
        raise AssertionError(f"CLI error must name the bad field:\n{combined}")


def test_compile_timeout_rejects_overflow_and_upper_bound(tmp: pathlib.Path) -> None:
    """resolve_compile_timeout must reject 10**400 and values above 86400s."""
    _ = tmp
    bench = _load_bench_baseline()
    for bad in (10**400, 1e308, 86400.1, 0, -1.0):
        raised = False
        detail = ""
        try:
            bench.resolve_compile_timeout(cli_value=bad)
        except SystemExit as exc:
            raised = True
            detail = str(exc)
        except OverflowError as exc:
            raise AssertionError(
                f"compile timeout {bad!r} must SystemExit, not OverflowError"
            ) from exc
        if not raised:
            raise AssertionError(f"compile timeout {bad!r} must fail closed")
        if "0" * 100 in detail or len(detail) > 220:
            raise AssertionError(
                f"compile timeout error must stay short, got {detail!r}"
            )
    # Boundary: exactly 86400 must be accepted.
    if bench.resolve_compile_timeout(cli_value=86400.0) != 86400.0:
        raise AssertionError("86400.0 must be an accepted compile timeout upper bound")


def test_bench_compare_duplicate_candidate_is_incomplete(tmp: pathlib.Path) -> None:
    """Duplicate candidate match keys must surface as INCOMPLETE, not silent pick."""
    _ = tmp
    bench = _load_bench_baseline()
    prev = _sample_row(tag="v0.1.11")
    c1 = _sample_row(tag="cand", wall_ms=100.0)
    c2 = _sample_row(tag="cand", wall_ms=90.0)
    c2["date_utc"] = "2026-02-01T00:00:00Z"
    report = bench.compare_rows([prev], [c1, c2], bench.CompareThresholds())
    if report["summary"]["status"] != "INCOMPLETE":
        raise AssertionError(
            f"duplicate candidate rows must be INCOMPLETE, got {report}"
        )
    if not any(
        "duplicate" in str(item.get("reason", "")).lower()
        for item in report["skipped"]
    ):
        raise AssertionError(
            f"duplicate candidate must be SKIPPED with reason: {report['skipped']}"
        )


def test_bench_compare_target_linux_arm64_and_mismatches(tmp: pathlib.Path) -> None:
    """linux-arm64 maps to aarch64; mismatched/empty target rows fail closed."""
    _ = tmp
    bench = _load_bench_baseline()
    mapped = bench.resolve_target_os_arch("linux-arm64")
    if mapped != ("linux", "aarch64"):
        raise AssertionError(f"linux-arm64 must map to (linux, aarch64), got {mapped}")

    # Candidate arch "arm64" on Linux must reject under --target linux-arm64.
    bad = _sample_row(tag="cand", os_name="linux", arch="arm64")
    raised = False
    try:
        bench.filter_rows_by_target([bad], "linux-arm64", reject_other=True)
    except SystemExit:
        raised = True
    if not raised:
        raise AssertionError("linux/arm64 candidate must reject for linux-arm64 target")

    # Previous ledger with no rows for the target must fail closed in run_compare path.
    base = tmp / "prev.jsonl"
    cand = tmp / "cand.jsonl"
    amd_prev = _sample_row(tag="v0.1.11", os_name="linux", arch="x86_64")
    arm_cand = _sample_row(tag="cand", os_name="linux", arch="aarch64")
    base.write_text(json.dumps(amd_prev) + "\n", encoding="utf-8")
    cand.write_text(json.dumps(arm_cand) + "\n", encoding="utf-8")
    ran = subprocess.run(
        [
            sys.executable,
            str(BENCH_BASELINE),
            "--compare",
            "v0.1.11",
            "--baselines",
            str(base),
            "--candidate",
            str(cand),
            "--target",
            "linux-arm64",
            "--fail-on-regression",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if ran.returncode == 0:
        raise AssertionError(
            "previous ledger with no linux-arm64 rows must fail:\n"
            f"{ran.stdout}\n{ran.stderr}"
        )
    combined = ran.stdout + ran.stderr
    if "no previous" not in combined.lower() and "linux-arm64" not in combined:
        raise AssertionError(
            f"error must name missing previous rows for target:\n{combined}"
        )


def test_ci_bootstrap_detects_host_target_when_unset(tmp: pathlib.Path) -> None:
    """Unset KRAIT_TARGET on non-x86_64 must detect or fail, not default amd64."""
    _ = tmp
    text = CI_BOOTSTRAP.read_text(encoding="utf-8")
    # Must not unconditionally default to linux-amd64 when unset.
    if 'TARGET="${KRAIT_TARGET:-linux-amd64}"' in text:
        raise AssertionError(
            "ci-bootstrap.sh must not silently default KRAIT_TARGET to linux-amd64"
        )
    # Must still honor an explicit KRAIT_TARGET.
    if "KRAIT_TARGET" not in text:
        raise AssertionError("ci-bootstrap.sh must still read KRAIT_TARGET")
    # Detection or fail-closed path for aarch64/arm64 hosts.
    if "aarch64" not in text and "arm64" not in text:
        raise AssertionError(
            "ci-bootstrap.sh must detect aarch64/arm64 host target when unset"
        )
    # Sanity: bash -n
    ran = subprocess.run(
        ["bash", "-n", str(CI_BOOTSTRAP)],
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if ran.returncode != 0:
        raise AssertionError(f"bash -n failed: {ran.stderr}")


def test_rss_exec_stage_and_stderr_surfacing(tmp: pathlib.Path) -> None:
    """Launcher JSON must name exec_stage; Python error must forward stderr."""
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build")
    missing = tmp / "no-such-exec-stage-bin"
    if missing.exists():
        missing.unlink()
    out = tmp / "exec-stage.json"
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
        raise AssertionError("launcher must write JSON on exec failure")
    data = json.loads(out.read_text(encoding="utf-8"))
    stage = data.get("exec_stage")
    if stage != "execvp":
        raise AssertionError(
            f"missing binary must set exec_stage=execvp, got {data}"
        )
    if not isinstance(data.get("exec_errno"), int) or data["exec_errno"] <= 0:
        raise AssertionError(f"exec_errno must stay positive: {data}")
    if data.get("exit_code") != 126:
        raise AssertionError(f"exit_code must stay 126: {data}")
    if ran.returncode not in (0, 126):
        raise AssertionError(f"launcher exit unexpected: {ran.returncode}")
    # Stderr from the C launcher must mention the failure.
    err = (ran.stderr or "").strip()
    if "exec" not in err.lower() and "failed" not in err.lower():
        raise AssertionError(f"launcher stderr should describe failure: {err!r}")

    # Bad cwd → chdir stage.
    bad_cwd = tmp / "missing-cwd-dir"
    out2 = tmp / "chdir-stage.json"
    ran2 = subprocess.run(
        [
            str(launcher),
            "--out",
            str(out2),
            "--cwd",
            str(bad_cwd),
            "--stdout",
            "/dev/null",
            "--stderr",
            "/dev/null",
            "--",
            "/bin/true" if pathlib.Path("/bin/true").is_file() else "true",
        ],
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    data2 = json.loads(out2.read_text(encoding="utf-8"))
    if data2.get("exec_stage") != "chdir":
        raise AssertionError(f"bad cwd must set exec_stage=chdir, got {data2}")
    if ran2.returncode not in (0, 126):
        raise AssertionError(f"chdir failure launcher exit: {ran2.returncode}")

    # Python wrapper must include exec_stage and forward stderr.
    try:
        rss.run_measured([str(missing)], timeout=10.0, check=True, launcher=launcher)
    except rss.RssMeasureError as exc:
        detail = str(exc)
        if "exec_stage" not in detail and "execvp" not in detail:
            raise AssertionError(
                f"RssMeasureError must surface exec_stage, got {detail!r}"
            ) from exc
        # stderr forwarding: launcher message, OS strerror, or at least exec_errno.
        if (
            "child setup or exec failed" not in detail
            and "No such file" not in detail
            and "exec_errno" not in detail
        ):
            raise AssertionError(
                f"RssMeasureError must forward stderr or exec_errno, got {detail!r}"
            ) from exc
    else:
        raise AssertionError("run_measured must raise on missing executable")


def test_rss_setpgid_already_leader_is_benign(tmp: pathlib.Path) -> None:
    """Child setpgid EPERM/EACCES when already leader must not fail the launch."""
    # Source-level contract: the race guard must exist in rss_measure.c.
    src = RSS_C.read_text(encoding="utf-8")
    if "getpgrp()" not in src or "getpid()" not in src:
        raise AssertionError(
            "rss_measure.c must treat setpgid EPERM/EACCES as ok when "
            "getpgrp()==getpid()"
        )
    if "EPERM" not in src:
        raise AssertionError("rss_measure.c setpgid race fix must check EPERM")
    # Parent must not race the child with a concurrent setpgid (issue #212 /
    # macOS FB25248676). After close(err_pipe[1]); only the child has called
    # setpgid(0, 0), and err_pipe CLOEXEC already serializes leadership.
    close_marker = "close(err_pipe[1]);"
    close_at = src.find(close_marker)
    if close_at < 0:
        raise AssertionError("rss_measure.c missing close(err_pipe[1]); after fork")
    parent_after_close = src[close_at + len(close_marker) :]
    if "setpgid(" in parent_after_close:
        raise AssertionError(
            "rss_measure.c parent path after close(err_pipe[1]); must not call "
            "setpgid (concurrent parent/child setpgid races EPERM on macOS)"
        )
    # Behavioral: a normal /bin/true launch still succeeds (setpgid path exercised).
    rss = _load_rss()
    launcher = rss.compile_launcher(tmp / "rss-build-pg")
    true = "/bin/true" if pathlib.Path("/bin/true").is_file() else "true"
    wall_ms, maxrss_kb, rc = rss.run_measured(
        [true], timeout=10.0, check=True, launcher=launcher
    )
    if rc != 0 or wall_ms < 0 or maxrss_kb <= 0:
        raise AssertionError(f"true under launcher failed: {wall_ms} {maxrss_kb} {rc}")
    # Child must be its own process-group leader without a parent setpgid.
    wall_ms, maxrss_kb, rc = rss.run_measured(
        [sys.executable, "-c", "import os; assert os.getpgrp() == os.getpid()"],
        timeout=10.0,
        check=True,
        launcher=launcher,
    )
    if rc != 0 or wall_ms < 0 or maxrss_kb <= 0:
        raise AssertionError(
            f"child process-group leader check failed: {wall_ms} {maxrss_kb} {rc}"
        )


def test_pid_is_zombie_darwin_fallback_without_proc(tmp: pathlib.Path) -> None:
    """_pid_is_zombie must use ps on Darwin paths when /proc is absent."""
    _ = tmp
    mod = _load_module(CASES_PERF164, "cases_perf164_issue200")
    if not hasattr(mod, "_pid_is_zombie"):
        raise AssertionError("cases_perf164.py must expose _pid_is_zombie")
    src = CASES_PERF164.read_text(encoding="utf-8")
    if "ps" not in src or "stat=" not in src:
        raise AssertionError(
            "_pid_is_zombie must fall back to `ps -o stat= -p` when /proc is missing"
        )
    # Nonexistent pid → False (no crash).
    if mod._pid_is_zombie(2_147_483_647) is not False:
        raise AssertionError("missing pid must return False")
    # Exercise the ps path by temporarily pointing /proc check at a missing path
    # via a local monkeypatch of the helper's Path usage is fragile; instead call
    # a dedicated fallback helper if exported, else assert the ps branch exists
    # and that invoking _pid_is_zombie on self is False (running, not zombie).
    self_pid = os.getpid()
    if mod._pid_is_zombie(self_pid) is not False:
        raise AssertionError("current process must not be reported as zombie")


def test_bench_compare_module_sizing(tmp: pathlib.Path) -> None:
    """bench_compare.py stays focused; public re-exports remain intact."""
    _ = tmp
    lines = BENCH_COMPARE.read_text(encoding="utf-8").splitlines()
    if len(lines) > 800:
        raise AssertionError(
            f"scripts/bench_compare.py has {len(lines)} lines; split helpers"
        )
    bench = _load_bench_baseline()
    for name in (
        "CompareThresholds",
        "compare_rows",
        "filter_rows_by_target",
        "format_compare_report",
        "require_semver_tag",
        "resolve_target_os_arch",
        "run_compare",
    ):
        if not hasattr(bench, name):
            raise AssertionError(f"bench-baseline.py must re-export {name}")
