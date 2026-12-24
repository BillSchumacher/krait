"""Issue #200 baseline timeout, RSS exec_stage, disk gates, and Darwin helpers.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import time
import unittest.mock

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


def test_bench_compare_huge_jsonl_int_fails_closed(tmp: pathlib.Path) -> None:
    """5001-digit integer in JSONL must raise SystemExit without an unhandled ValueError traceback."""
    cmp = _load_bench_compare()
    huge_int_file = tmp / "huge_int.jsonl"
    huge_int_file.write_text('{"value": ' + ("9" * 5001) + "}\n", encoding="utf-8")

    # Helper load_jsonl directly: must raise SystemExit, NOT unhandled ValueError.
    raised = False
    detail = ""
    try:
        cmp.load_jsonl(huge_int_file)
    except SystemExit as exc:
        raised = True
        detail = str(exc)
    except ValueError as exc:
        raise AssertionError(
            f"load_jsonl must raise SystemExit on 5001-digit integer, not uncaught ValueError: {exc}"
        ) from exc
    if not raised:
        raise AssertionError("load_jsonl must fail closed on 5001-digit integer")
    if "malformed JSONL line 1" not in detail:
        raise AssertionError(
            f"error must diagnose malformed JSONL line 1, got {detail!r}"
        )
    if str(huge_int_file) not in detail:
        raise AssertionError(
            f"error must include path {huge_int_file}, got {detail!r}"
        )

    # CLI path (bench-baseline.py --compare) must also exit non-zero without Python traceback.
    base = tmp / "prev-clean.jsonl"
    prev = _sample_row(tag="v0.1.11")
    base.write_text(json.dumps(prev) + "\n", encoding="utf-8")
    ran = subprocess.run(
        [
            sys.executable,
            str(BENCH_BASELINE),
            "--compare",
            "v0.1.11",
            "--baselines",
            str(base),
            "--candidate",
            str(huge_int_file),
            "--fail-on-regression",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if ran.returncode == 0:
        raise AssertionError("CLI must exit non-zero for 5001-digit JSONL int")
    combined = ran.stdout + ran.stderr
    if "Traceback" in combined:
        raise AssertionError(
            f"CLI must exit cleanly without traceback on 5001-digit JSONL int:\n{combined}"
        )
    if "malformed JSONL line 1" not in combined:
        raise AssertionError(
            f"CLI error must report malformed JSONL line 1:\n{combined}"
        )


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
    """Unset KRAIT_TARGET must detect host target via uname or fail closed, not default amd64."""
    # Sanity check: bash syntax validity.
    ran_syntax = subprocess.run(
        ["bash", "-n", str(CI_BOOTSTRAP)],
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if ran_syntax.returncode != 0:
        raise AssertionError(f"bash -n failed: {ran_syntax.stderr}")

    bindir = tmp / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    curl_log = tmp / "curl.log"
    uname_state = tmp / "uname_state"

    fake_curl = bindir / "curl"
    fake_curl.write_text(
        f"""#!/usr/bin/env bash
set -eu
echo "CURL_CALLED: $*" >> "{curl_log}"
exit 99
""",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    fake_uname = bindir / "uname"
    fake_uname.write_text(
        f"""#!/usr/bin/env bash
set -eu
if [[ ! -f "{uname_state}" ]]; then
  exec /usr/bin/uname "$@"
fi
read -r mock_os mock_arch < "{uname_state}"
if [[ "${{1:-}}" == "-s" ]]; then
  echo "$mock_os"
  exit 0
fi
if [[ "${{1:-}}" == "-m" ]]; then
  echo "$mock_arch"
  exit 0
fi
echo "$mock_os $mock_arch"
""",
        encoding="utf-8",
    )
    fake_uname.chmod(0o755)

    env_base = dict(os.environ)
    env_base["PATH"] = f"{bindir}{os.pathsep}{env_base.get('PATH', '')}"
    env_base["KRAIT_BOOTSTRAP_DL"] = str(tmp / "dl")

    # Derive expected bootstrap pin from ci-bootstrap.sh default tag (or env override)
    # so host-target detection remains robust across future release bumps.
    env_tag = os.environ.get("KRAIT_BOOTSTRAP_TAG")
    if env_tag:
        expected_tag = env_tag
    else:
        bootstrap_src = CI_BOOTSTRAP.read_text(encoding="utf-8")
        tag_match = re.search(
            r'^TAG="\$\{KRAIT_BOOTSTRAP_TAG:-([^}]+)\}"',
            bootstrap_src,
            re.MULTILINE,
        )
        if not tag_match:
            raise AssertionError(
                f"cannot find KRAIT_BOOTSTRAP_TAG default in {CI_BOOTSTRAP}"
            )
        expected_tag = tag_match.group(1)
    expected_version = expected_tag.lstrip("v")

    # Matrix of (mock_os, mock_arch, expected_target)
    matrix = [
        ("Linux", "x86_64", "linux-amd64"),
        ("Linux", "aarch64", "linux-arm64"),
        ("Linux", "arm64", "linux-arm64"),
        ("Darwin", "arm64", "darwin-arm64"),
        ("Darwin", "aarch64", "darwin-arm64"),
    ]

    for mock_os, mock_arch, expected_target in matrix:
        if curl_log.exists():
            curl_log.unlink()
        uname_state.write_text(f"{mock_os} {mock_arch}\n", encoding="utf-8")
        env = dict(env_base)
        env.pop("KRAIT_TARGET", None)
        ran = subprocess.run(
            ["bash", str(CI_BOOTSTRAP)],
            env=env,
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
        )
        if ran.returncode != 99:
            raise AssertionError(
                f"expected exit 99 from curl shim for {mock_os}/{mock_arch}, "
                f"got {ran.returncode}\nstdout:\n{ran.stdout}\nstderr:\n{ran.stderr}"
            )
        expected_asset = f"krait-selfhost-{expected_version}-{expected_target}.tar.gz"
        if (
            expected_asset not in ran.stdout
            or f"-{expected_target}.tar.gz" not in ran.stdout
        ):
            raise AssertionError(
                f"ci-bootstrap.sh did not resolve expected asset {expected_asset} for "
                f"{mock_os}/{mock_arch}:\n{ran.stdout}"
            )
        if not curl_log.is_file():
            raise AssertionError("fake curl was not invoked after target resolution")
        log_content = curl_log.read_text(encoding="utf-8")
        if "CURL_CALLED: -fsSL -o SHA256SUMS" not in log_content:
            raise AssertionError(
                f"curl log missing expected invocation, got: {log_content!r}"
            )

    # Unknown host must fail closed with exit code 1 and not call curl.
    if curl_log.exists():
        curl_log.unlink()
    uname_state.write_text("SunOS sparc\n", encoding="utf-8")
    env_unknown = dict(env_base)
    env_unknown.pop("KRAIT_TARGET", None)
    ran_unknown = subprocess.run(
        ["bash", str(CI_BOOTSTRAP)],
        env=env_unknown,
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if ran_unknown.returncode != 1:
        raise AssertionError(
            f"unknown host SunOS/sparc must exit 1, got {ran_unknown.returncode}"
        )
    if "not a known release target" not in ran_unknown.stderr:
        raise AssertionError(
            f"unknown host error must report unknown release target:\n{ran_unknown.stderr}"
        )
    if curl_log.exists():
        raise AssertionError("curl must not be called when host target detection fails")

    # Explicit KRAIT_TARGET overrides host detection.
    if curl_log.exists():
        curl_log.unlink()
    uname_state.write_text("Linux x86_64\n", encoding="utf-8")
    env_override = dict(env_base)
    env_override["KRAIT_TARGET"] = "linux-arm64"
    ran_override = subprocess.run(
        ["bash", str(CI_BOOTSTRAP)],
        env=env_override,
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if ran_override.returncode != 99:
        raise AssertionError(
            f"expected exit 99 with KRAIT_TARGET override, got {ran_override.returncode}"
        )
    expected_override_asset = f"krait-selfhost-{expected_version}-linux-arm64.tar.gz"
    if (
        expected_override_asset not in ran_override.stdout
        or "-linux-arm64.tar.gz" not in ran_override.stdout
    ):
        raise AssertionError(
            f"explicit KRAIT_TARGET must override host detection:\n{ran_override.stdout}"
        )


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
    rss = _load_rss()
    true = "/bin/true" if pathlib.Path("/bin/true").is_file() else "true"
    cc = rss.cc_bin()

    # C shim that simulates Darwin FB25248676: child is already its own process-group
    # leader, but setpgid returns EPERM.
    shim_leader = tmp / "shim_leader.c"
    shim_leader.write_text(
        """#define _DEFAULT_SOURCE
#include <errno.h>
#include <sys/types.h>
#include <sys/syscall.h>
#include <unistd.h>

int setpgid(pid_t pid, pid_t pgid) {
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
#elif defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdeprecated-declarations"
#endif
    syscall(SYS_setpgid, pid, pgid);
#if defined(__clang__)
#pragma clang diagnostic pop
#elif defined(__GNUC__)
#pragma GCC diagnostic pop
#endif
    errno = EPERM;
    return -1;
}
""",
        encoding="utf-8",
    )

    # 1. Behavioral: Under -D__APPLE__, EPERM when getpgrp()==getpid() is benign.
    bin_apple = tmp / "rss_apple"
    ran = subprocess.run(
        [
            cc,
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-D__APPLE__",
            str(shim_leader),
            str(RSS_C),
            "-o",
            str(bin_apple),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if ran.returncode != 0 or not bin_apple.is_file():
        raise AssertionError(f"failed to compile Apple launcher probe: {ran.stderr}")

    wall_ms, maxrss_kb, rc = rss.run_measured(
        [true], timeout=10.0, check=True, launcher=bin_apple
    )
    if rc != 0 or wall_ms < 0 or maxrss_kb < 0:
        raise AssertionError(
            f"Apple build must tolerate setpgid EPERM when already leader: {wall_ms} {maxrss_kb} {rc}"
        )

    # 2. Behavioral: On non-Darwin hosts (Linux build), setpgid EPERM is NOT tolerated.
    # On Darwin, the host compiler predefines __APPLE__, so the native build is always
    # the Apple build (which tolerates benign EPERM when already leader). The Linux
    # fail-closed behavior is verified on non-Darwin platforms.
    if sys.platform != "darwin":
        bin_linux = tmp / "rss_linux"
        ran_linux = subprocess.run(
            [
                cc,
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(shim_leader),
                str(RSS_C),
                "-o",
                str(bin_linux),
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
        if ran_linux.returncode != 0 or not bin_linux.is_file():
            raise AssertionError(f"failed to compile Linux launcher probe: {ran_linux.stderr}")

        try:
            rss.run_measured([true], timeout=10.0, check=True, launcher=bin_linux)
        except rss.RssMeasureError as exc:
            if "setpgid" not in str(exc) and "Operation not permitted" not in str(exc):
                raise AssertionError(
                    f"Linux build must fail closed on setpgid EPERM, got: {exc}"
                ) from exc
        else:
            raise AssertionError("Linux build must fail when setpgid fails with EPERM")

    # 3. Behavioral: Under -D__APPLE__, EPERM when NOT leader (getpgrp()!=getpid()) must fail.
    shim_not_leader = tmp / "shim_not_leader.c"
    shim_not_leader.write_text(
        """#define _DEFAULT_SOURCE
#include <errno.h>
#include <sys/types.h>
#include <unistd.h>

int setpgid(pid_t pid, pid_t pgid) {
    (void)pid;
    (void)pgid;
    errno = EPERM;
    return -1;
}
""",
        encoding="utf-8",
    )
    bin_apple_not_leader = tmp / "rss_apple_not_leader"
    ran_not_leader = subprocess.run(
        [
            cc,
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-D__APPLE__",
            str(shim_not_leader),
            str(RSS_C),
            "-o",
            str(bin_apple_not_leader),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if ran_not_leader.returncode != 0 or not bin_apple_not_leader.is_file():
        raise AssertionError(
            f"failed to compile Apple not-leader probe: {ran_not_leader.stderr}"
        )

    try:
        rss.run_measured(
            [true], timeout=10.0, check=True, launcher=bin_apple_not_leader
        )
    except rss.RssMeasureError as exc:
        if "setpgid" not in str(exc) and "Operation not permitted" not in str(exc):
            raise AssertionError(
                f"Apple build must fail closed when not leader, got: {exc}"
            ) from exc
    else:
        raise AssertionError("Apple build must fail when EPERM occurs and not leader")

    # 4. Standard default launcher check: child is its own process-group leader.
    launcher = rss.compile_launcher(tmp / "rss-build-pg")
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

    # 5. Parent must not race child with a concurrent setpgid after close(err_pipe[1]);
    # (issue #212 / macOS FB25248676: concurrent parent/child setpgid races EPERM on macOS).
    src = RSS_C.read_text(encoding="utf-8")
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


def test_pid_is_zombie_darwin_fallback_without_proc(tmp: pathlib.Path) -> None:
    """_pid_is_zombie must use ps on Darwin paths when /proc is absent."""
    _ = tmp
    mod = _load_module(CASES_PERF164, "cases_perf164_issue200")
    if not hasattr(mod, "_pid_is_zombie"):
        raise AssertionError("cases_perf164.py must expose _pid_is_zombie")

    # Spawn a child via subprocess so multithreaded test runner does not call os.fork()
    # (avoids Python 3.13 multithreaded fork deprecation warning and deadlock risk).
    sub = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import subprocess, time; c = subprocess.Popen(['true']); print(c.pid, flush=True); time.sleep(10)",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    if sub.stdout is None:
        raise AssertionError("failed to open stdout for zombie helper")
    line = sub.stdout.readline().strip()
    zombie_pid = int(line)

    try:
        # Give OS time to transition child to zombie.
        time.sleep(0.05)

        # Intercept /proc checks to simulate Darwin / host without /proc.
        orig_is_file = pathlib.Path.is_file

        def fake_is_file(path_obj: pathlib.Path) -> bool:
            if str(path_obj).startswith("/proc"):
                return False
            return orig_is_file(path_obj)

        with unittest.mock.patch.object(pathlib.Path, "is_file", fake_is_file):
            # 1. Real zombie process falls back to ps -o stat= -p and detects zombie.
            if mod._pid_is_zombie(zombie_pid) is not True:
                raise AssertionError(
                    "real zombie process without /proc must be detected as zombie via ps"
                )

            # 2. Running process (self) falls back to ps and returns False.
            if mod._pid_is_zombie(os.getpid()) is not False:
                raise AssertionError(
                    "running process without /proc must not be reported as zombie"
                )

            # 3. Nonexistent pid falls back to ps and returns False without crash.
            if mod._pid_is_zombie(2_147_483_647) is not False:
                raise AssertionError("missing pid without /proc must return False")
    finally:
        sub.terminate()
        try:
            sub.wait(timeout=5)
        except subprocess.TimeoutExpired:
            sub.kill()
            sub.wait(timeout=5)
        time.sleep(0.05)

    # After reaping parent, orphaned zombie child is reaped and returns False.
    if mod._pid_is_zombie(zombie_pid) is not False:
        raise AssertionError("reaped child process must return False")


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
