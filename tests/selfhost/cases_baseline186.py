"""Issue #186 baseline --compare gate and regression threshold tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys

from harness import ROOT

BENCH_BASELINE = ROOT / "scripts" / "bench-baseline.py"
BASELINES = ROOT / "docs" / "perf" / "baselines.jsonl"


def _load_bench_baseline():
    if not BENCH_BASELINE.is_file():
        raise AssertionError(f"missing {BENCH_BASELINE}")
    spec = importlib.util.spec_from_file_location("bench_baseline", BENCH_BASELINE)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot load {BENCH_BASELINE}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_row(
    *,
    tag: str,
    os_name: str = "linux",
    arch: str = "x86_64",
    link: str = "--static",
    cache_state: str = "cold",
    n: int = 1_000_000,
    wall_ms: float = 100.0,
    maxrss_kb: int = 1000,
    binary_bytes: int = 800_000,
) -> dict:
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
                    "cache_bytes": 1000,
                    "temp_bytes": 1000,
                    "total_bytes": binary_bytes + 2000,
                },
            },
            "incremental": {},
            "examples": [],
        },
        "runtime": {
            "skipped": False,
            "quick": False,
            "n": {"sum_loop": n, "buf_grow": n, "f32_acc": n},
            "results": [
                {
                    "runtime": "krait",
                    "kernel": "sum_loop",
                    "n": n,
                    "wall_ms": wall_ms,
                    "maxrss_kb": maxrss_kb,
                    "binary_bytes": binary_bytes,
                }
            ],
        },
        "prove": {"skipped": True, "reason": "unit-test stub"},
        "quick": False,
    }


def test_bench_baseline_compare_thresholds(tmp: pathlib.Path) -> None:
    _ = tmp
    bench = _load_bench_baseline()
    thresholds = bench.CompareThresholds(
        rss_pct=10.0,
        disk_pct=10.0,
        wall_pct=15.0,
        wall_floor_ms=5.0,
    )
    prev = _sample_row(tag="v0.1.11", wall_ms=100.0, maxrss_kb=1000, binary_bytes=1000)
    better = _sample_row(tag="cand", wall_ms=50.0, maxrss_kb=500, binary_bytes=500)
    report = bench.compare_rows([prev], [better], thresholds)
    if report["regressions"]:
        raise AssertionError(f"improvements must not flag: {report}")
    if report["summary"]["status"] != "PASS":
        raise AssertionError(report)

    noisy = _sample_row(tag="cand", wall_ms=104.0, maxrss_kb=1000, binary_bytes=1000)
    report = bench.compare_rows([prev], [noisy], thresholds)
    wall_hits = [item for item in report["regressions"] if item.get("metric") == "wall_ms"]
    if wall_hits:
        raise AssertionError(f"sub-floor wall jitter flagged: {wall_hits}")

    rss_bad = _sample_row(tag="cand", wall_ms=100.0, maxrss_kb=1200, binary_bytes=1000)
    report = bench.compare_rows([prev], [rss_bad], thresholds)
    if not any(item.get("metric") == "maxrss_kb" for item in report["regressions"]):
        raise AssertionError(f"expected RSS regression: {report}")

    # Absolute disk floor is 64 KiB; +20% of 1000 bytes alone must not flake.
    disk_noisy = _sample_row(tag="cand", wall_ms=100.0, maxrss_kb=1000, binary_bytes=1200)
    report = bench.compare_rows([prev], [disk_noisy], thresholds)
    if any(
        item.get("metric") in ("binary_bytes", "disk_bytes")
        for item in report["regressions"]
    ):
        raise AssertionError(f"sub-64KiB disk delta must not regress: {report}")
    disk_bad = _sample_row(
        tag="cand", wall_ms=100.0, maxrss_kb=1000, binary_bytes=1000 + 80_000
    )
    report = bench.compare_rows([prev], [disk_bad], thresholds)
    if not any(
        item.get("metric") in ("binary_bytes", "disk_bytes")
        for item in report["regressions"]
    ):
        raise AssertionError(f"expected disk regression: {report}")

    wall_bad = _sample_row(tag="cand", wall_ms=120.0, maxrss_kb=1000, binary_bytes=1000)
    report = bench.compare_rows([prev], [wall_bad], thresholds)
    if not any(item.get("metric") == "wall_ms" for item in report["regressions"]):
        raise AssertionError(f"expected wall regression: {report}")

    other = _sample_row(tag="cand", os_name="darwin", link="--dynamic")
    report = bench.compare_rows([prev], [other], thresholds)
    if report["regressions"]:
        raise AssertionError(f"mismatched rows must not regress: {report}")
    if not report["skipped"]:
        raise AssertionError(f"mismatched rows must be SKIPPED: {report}")
    if report["summary"]["status"] != "NO_MATCH":
        raise AssertionError(report)

    text = bench.format_compare_report(report, markdown=False)
    md = bench.format_compare_report(
        {
            "regressions": [
                {
                    "status": "REGRESSION",
                    "metric": "maxrss_kb",
                    "path": "x",
                    "prev": 1,
                    "cand": 2,
                    "delta_pct": 100.0,
                }
            ],
            "skipped": [{"status": "SKIPPED", "reason": "no match", "key": "k"}],
            "passes": [{"status": "PASS", "metric": "wall_ms", "path": "y"}],
            "summary": {"status": "REGRESSION", "pass": 1, "regression": 1, "skipped": 1},
        },
        markdown=True,
    )
    for needle in ("PASS", "REGRESSION", "SKIPPED"):
        if needle not in md:
            raise AssertionError(f"markdown report missing {needle}")
    if "PASS" not in text and report["summary"]["status"] == "PASS":
        raise AssertionError(text)


def test_baseline_ci_release_wiring(tmp: pathlib.Path) -> None:
    """Opt-in capture/compare wiring stays out of fast PR CI by default."""
    _ = tmp
    bootstrap = (ROOT / "scripts" / "ci-bootstrap.sh").read_text(encoding="utf-8")
    for needle in (
        "KRAIT_RECORD_BASELINE",
        "KRAIT_BASELINE_OUT",
        "KRAIT_COMPARE_BASELINE",
        "KRAIT_BASELINE_TAG",
        "bench-baseline.py",
        "bench_compare.py",
        "--check-tag",
        "--compare",
        "KRAIT_BASELINE_QUICK",
        "baseline_env_true",
        "--target",
    ):
        if needle not in bootstrap:
            raise AssertionError(f"ci-bootstrap.sh missing {needle!r}")
    if "${KRAIT_RECORD_BASELINE" not in bootstrap:
        raise AssertionError("baseline capture must read KRAIT_RECORD_BASELINE")
    if 'KRAIT_RECORD_BASELINE:-}" != "1"' not in bootstrap:
        raise AssertionError("KRAIT_RECORD_BASELINE must be an explicit == 1 gate")
    # Both Darwin and Linux branches must assign STAGE3 (not "either").
    if 'STAGE3="$WORKDIR/stage3"' not in bootstrap:
        raise AssertionError("Darwin branch must assign STAGE3=$WORKDIR/stage3")
    if 'STAGE3="${KRAIT_BOOTSTRAP_DIR' not in bootstrap:
        raise AssertionError("Linux branch must assign STAGE3 from KRAIT_BOOTSTRAP_DIR")
    if "baseline_env_true" not in bootstrap:
        raise AssertionError("KRAIT_BASELINE_QUICK must gate on 1/true via baseline_env_true")

    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for needle in (
        "workflow_dispatch:",
        "capture_baseline",
        "compare_tag",
        "baseline_tag",
        "KRAIT_RECORD_BASELINE",
        "KRAIT_BASELINE_TAG",
        "upload-artifact@v4",
        "baseline-",
        "compare_tag requires capture_baseline=true",
        'scripts/bench_compare.py --check-tag "${COMPARE_TAG}"',
    ):
        if needle not in release:
            raise AssertionError(f"release.yml missing {needle!r}")
    if "prerelease" not in release:
        raise AssertionError("release.yml must keep SemVer -rc.N prerelease logic")
    capture_block = release.split("capture_baseline:")[1].split("baseline_tag:")[0]
    if "default: true" in capture_block:
        raise AssertionError("capture_baseline must default to false (opt-in)")
    if "default: false" not in capture_block:
        raise AssertionError("capture_baseline default: false missing")

    remaining = (ROOT / "docs" / "REMAINING.md").read_text(encoding="utf-8")
    for needle in (
        "baseline",
        "compare_tag",
        "workflow_dispatch",
        "docs/perf/baselines.jsonl",
        "source-available",
        "MITNC-1.0",
        "6 rows",
    ):
        if needle not in remaining:
            raise AssertionError(f"REMAINING.md missing baseline checklist {needle!r}")
    if "three target JSONL rows" in remaining:
        raise AssertionError("REMAINING.md still says three rows; want 6 (cold+warm×3)")
    if "open source" in remaining.lower() and "not osi-approved open source" not in remaining.lower():
        raise AssertionError("REMAINING.md must not call the license open source")

    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    if "Reject empty or partial comparison gates" not in agents:
        raise AssertionError("AGENTS.md missing pitfall #32")


def test_baseline_tag_semver_validation(tmp: pathlib.Path) -> None:
    _ = tmp
    bench = _load_bench_baseline()
    for good in ("v0.1.12", "v0.1.12-rc.1", "v1.0.0"):
        if bench.require_semver_tag(good) != good:
            raise AssertionError(f"accepted tag should round-trip: {good}")
    for bad in ("main", "v0.1", "0.1.12", "v0.1.12-rc.0", "v01.0.0", ""):
        raised = False
        try:
            bench.require_semver_tag(bad)
        except SystemExit:
            raised = True
        if not raised:
            raise AssertionError(f"expected reject for {bad!r}")


def test_bench_compare_incomplete_and_no_match(tmp: pathlib.Path) -> None:
    """Missing prev metrics and empty/all-skip compares must fail closed."""
    bench = _load_bench_baseline()
    thresholds = bench.CompareThresholds()
    prev = _sample_row(tag="v0.1.11")
    prev["compile"]["examples"] = [
        {
            "target": f"example-{name}-debug",
            "example": f"{name}.kr",
            "wall_ms": 10.0,
            "maxrss_kb": 100,
            "disk_bytes": {"binary_bytes": 1000, "cache_bytes": 1, "temp_bytes": 1, "total_bytes": 1002},
        }
        for name in ("add", "at", "array")
    ]
    # Two modes each → 6 example rows.
    more = []
    for name in ("add", "at", "array"):
        more.append(
            {
                "target": f"example-{name}-release",
                "example": f"{name}.kr",
                "wall_ms": 12.0,
                "maxrss_kb": 110,
                "disk_bytes": {
                    "binary_bytes": 1100,
                    "cache_bytes": 1,
                    "temp_bytes": 1,
                    "total_bytes": 1102,
                },
            }
        )
    prev["compile"]["examples"].extend(more)
    prev["prove"] = {
        "skipped": False,
        "example": "examples/add.kr",
        "solver": "z3",
        "wall_ms": 1.0,
        "maxrss_kb": 100,
        "proof_cache_bytes": 0,
    }

    # Candidate missing all compile rows.
    no_compile = _sample_row(tag="cand")
    no_compile["compile"] = {"selfhost": {}, "incremental": {}, "examples": []}
    report = bench.compare_rows([prev], [no_compile], thresholds)
    if not report["skipped"]:
        raise AssertionError(f"missing compile must SKIPPED: {report}")
    if report["summary"]["status"] == "PASS":
        raise AssertionError(f"incomplete must not PASS: {report}")

    # Candidate keeps only 2 of 6 examples.
    partial = json.loads(json.dumps(prev))
    partial["release_tag"] = "cand"
    partial["compile"]["examples"] = partial["compile"]["examples"][:2]
    report = bench.compare_rows([prev], [partial], thresholds)
    skipped_paths = [item.get("path", "") for item in report["skipped"]]
    if not any("example" in str(p) for p in skipped_paths):
        raise AssertionError(f"missing examples must SKIPPED: {report}")

    # Candidate with prove skipped while prev has prove metrics.
    skip_prove = json.loads(json.dumps(prev))
    skip_prove["release_tag"] = "cand"
    skip_prove["prove"] = {"skipped": True, "reason": "skip-prove"}
    report = bench.compare_rows([prev], [skip_prove], thresholds)
    if not any(item.get("path") == "prove" for item in report["skipped"]):
        raise AssertionError(f"--skip-prove must SKIPPED prove: {report}")

    # Empty candidate → NO_MATCH.
    empty = tmp / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    # Empty file may be rejected by load_jsonl; use a zero-row via compare_rows.
    report = bench.compare_rows([prev], [], thresholds)
    if report["summary"]["status"] != "NO_MATCH":
        raise AssertionError(f"empty candidate must be NO_MATCH: {report}")

    # All-SKIPPED mismatch → NO_MATCH (not PASS).
    other = _sample_row(tag="cand", os_name="darwin", link="--dynamic")
    report = bench.compare_rows([prev], [other], thresholds)
    if report["summary"]["status"] != "NO_MATCH":
        raise AssertionError(f"all-SKIPPED must be NO_MATCH: {report}")

    # --fail-on-regression exits non-zero for incomplete and NO_MATCH.
    for cand_rows, label in (
        ([no_compile], "no-compile"),
        ([], "empty"),
        ([other], "mismatch"),
    ):
        # Build a tiny baselines/candidate pair via CLI.
        base = tmp / f"base-{label}.jsonl"
        cand = tmp / f"cand-{label}.jsonl"
        with base.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(prev) + "\n")
        with cand.open("w", encoding="utf-8") as fh:
            for row in cand_rows:
                fh.write(json.dumps(row) + "\n")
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
                f"{label} must exit non-zero under --fail-on-regression:\n"
                f"{ran.stdout}\n{ran.stderr}"
            )


def test_bench_compare_rejects_nonfinite_and_dupes(tmp: pathlib.Path) -> None:
    bench = _load_bench_baseline()
    raised = False
    try:
        bench.CompareThresholds(rss_pct=float("nan"))
    except SystemExit:
        raised = True
    if not raised:
        raise AssertionError("NaN threshold must fail closed")
    raised = False
    try:
        bench.CompareThresholds(wall_pct=float("inf"))
    except SystemExit:
        raised = True
    if not raised:
        raise AssertionError("inf threshold must fail closed")

    prev = _sample_row(tag="v0.1.11")
    bad = _sample_row(tag="cand", wall_ms=float("nan"))
    raised = False
    try:
        bench.compare_rows([prev], [bad], bench.CompareThresholds())
    except SystemExit:
        raised = True
    if not raised:
        raise AssertionError("NaN metric must fail closed")

    older = _sample_row(tag="v0.1.11")
    older["date_utc"] = "2026-01-01T00:00:00Z"
    newer = _sample_row(tag="v0.1.11", wall_ms=90.0)
    newer["date_utc"] = "2026-02-01T00:00:00Z"
    cand = _sample_row(tag="cand", wall_ms=90.0)
    report = bench.compare_rows([older, newer], [cand], bench.CompareThresholds())
    # Deterministic pick: latest date_utc (90ms) → no wall regression vs cand 90.
    wall = [
        item
        for item in report["passes"] + report["regressions"]
        if item.get("path") == "compile.selfhost" and item.get("metric") == "wall_ms"
    ]
    if not wall or wall[0].get("prev") != 90.0:
        raise AssertionError(f"duplicate prev must pick latest date_utc: {report}")

    # Match key includes quick / rss_method / schema_version.
    quick = _sample_row(tag="cand")
    quick["quick"] = True
    report = bench.compare_rows([prev], [quick], bench.CompareThresholds())
    if report["summary"]["status"] != "NO_MATCH":
        raise AssertionError(f"quick mismatch must not compare: {report}")

    # Reject boolean / string / negative metric values.
    for bad_val in (True, "1.0", -1):
        bad_row = _sample_row(tag="cand")
        bad_row["compile"]["selfhost"]["wall_ms"] = bad_val
        raised = False
        try:
            bench.compare_rows([prev], [bad_row], bench.CompareThresholds())
        except SystemExit:
            raised = True
        if not raised:
            raise AssertionError(f"metric value {bad_val!r} must fail closed")


def _run_compare_cli(
    tmp: pathlib.Path,
    *,
    prev_rows: list[dict],
    cand_rows: list[dict],
    extra: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    tmp.mkdir(parents=True, exist_ok=True)
    base = tmp / "prev.jsonl"
    cand = tmp / "cand.jsonl"
    with base.open("w", encoding="utf-8") as fh:
        for row in prev_rows:
            fh.write(json.dumps(row) + "\n")
    with cand.open("w", encoding="utf-8") as fh:
        for row in cand_rows:
            fh.write(json.dumps(row) + "\n")
    cmd = [
        sys.executable,
        str(BENCH_BASELINE),
        "--compare",
        "v0.1.11",
        "--baselines",
        str(base),
        "--candidate",
        str(cand),
        "--fail-on-regression",
    ]
    if extra:
        cmd.extend(extra)
    return subprocess.run(
        cmd,
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def test_bench_compare_unmatched_prev_and_target(tmp: pathlib.Path) -> None:
    """Prev-only keys must be INCOMPLETE; --target scopes multi-platform ledgers."""
    bench = _load_bench_baseline()
    thresholds = bench.CompareThresholds()
    cold = _sample_row(tag="v0.1.11", cache_state="cold")
    warm = _sample_row(tag="v0.1.11", cache_state="warm")
    prev = [cold, warm]

    # 1) Candidate missing warm → INCOMPLETE + fail-on-regression.
    cold_cand = json.loads(json.dumps(cold))
    cold_cand["release_tag"] = "cand"
    report = bench.compare_rows(prev, [cold_cand], thresholds)
    if report["summary"]["status"] != "INCOMPLETE":
        raise AssertionError(f"missing warm must be INCOMPLETE: {report}")
    if not any(
        item.get("kind") == "incomplete"
        and "no candidate row matched" in str(item.get("reason", ""))
        for item in report["skipped"]
    ):
        raise AssertionError(f"missing warm must SKIPPED prev key: {report}")
    ran = _run_compare_cli(tmp, prev_rows=prev, cand_rows=[cold_cand])
    if ran.returncode == 0:
        raise AssertionError(
            f"missing warm must exit 1 under --fail-on-regression:\n{ran.stdout}"
        )

    # 2) Warm link flipped to --dynamic → INCOMPLETE.
    warm_dyn = json.loads(json.dumps(warm))
    warm_dyn["release_tag"] = "cand"
    warm_dyn["link"] = "--dynamic"
    cold_ok = json.loads(json.dumps(cold))
    cold_ok["release_tag"] = "cand"
    report = bench.compare_rows(prev, [cold_ok, warm_dyn], thresholds)
    if report["summary"]["status"] != "INCOMPLETE":
        raise AssertionError(f"warm link mismatch must be INCOMPLETE: {report}")
    ran = _run_compare_cli(tmp / "link", prev_rows=prev, cand_rows=[cold_ok, warm_dyn])
    if ran.returncode == 0:
        raise AssertionError(
            f"warm link mismatch must exit 1:\n{ran.stdout}\n{ran.stderr}"
        )

    # 3) Prev has linux + darwin; cand linux only; no --target → INCOMPLETE.
    darwin_cold = _sample_row(
        tag="v0.1.11", os_name="darwin", arch="arm64", link="--dynamic", cache_state="cold"
    )
    darwin_warm = _sample_row(
        tag="v0.1.11", os_name="darwin", arch="arm64", link="--dynamic", cache_state="warm"
    )
    multi_prev = [cold, warm, darwin_cold, darwin_warm]
    linux_cand = []
    for src in (cold, warm):
        row = json.loads(json.dumps(src))
        row["release_tag"] = "cand"
        linux_cand.append(row)
    report = bench.compare_rows(multi_prev, linux_cand, thresholds)
    if report["summary"]["status"] != "INCOMPLETE":
        raise AssertionError(f"unscoped multi-target must be INCOMPLETE: {report}")
    ran = _run_compare_cli(tmp / "multi", prev_rows=multi_prev, cand_rows=linux_cand)
    if ran.returncode == 0:
        raise AssertionError(f"unscoped multi-target must exit 1:\n{ran.stdout}")

    # 4) --target linux-amd64 with linux cold+warm → PASS; cold-only still INCOMPLETE.
    ran = _run_compare_cli(
        tmp / "scoped",
        prev_rows=multi_prev,
        cand_rows=linux_cand,
        extra=["--target", "linux-amd64"],
    )
    if ran.returncode != 0 or "STATUS: PASS" not in ran.stdout:
        raise AssertionError(
            f"--target linux-amd64 with full linux cand must PASS:\n{ran.stdout}\n{ran.stderr}"
        )
    ran = _run_compare_cli(
        tmp / "scoped-cold",
        prev_rows=multi_prev,
        cand_rows=[linux_cand[0]],
        extra=["--target", "linux-amd64"],
    )
    if ran.returncode == 0 or "INCOMPLETE" not in ran.stdout:
        raise AssertionError(
            f"--target linux-amd64 cold-only must be INCOMPLETE:\n{ran.stdout}"
        )
    bad_target = _run_compare_cli(
        tmp / "bad-target",
        prev_rows=multi_prev,
        cand_rows=linux_cand,
        extra=["--target", "linux-ppc64"],
    )
    if bad_target.returncode == 0:
        raise AssertionError("unknown --target must fail closed")


def test_bench_baseline_compare_cli_v0111(tmp: pathlib.Path) -> None:
    """Smoke --compare against real docs/perf/baselines.jsonl without mutating it."""
    cand = tmp / "candidate.jsonl"
    rows = [
        json.loads(line)
        for line in BASELINES.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    with cand.open("w", encoding="utf-8") as fh:
        for row in rows:
            clone = json.loads(json.dumps(row))
            clone["release_tag"] = "candidate-same"
            fh.write(json.dumps(clone, sort_keys=True) + "\n")
    ran = subprocess.run(
        [
            sys.executable,
            str(BENCH_BASELINE),
            "--compare",
            "v0.1.11",
            "--baselines",
            str(BASELINES),
            "--candidate",
            str(cand),
            "--markdown",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if ran.returncode != 0:
        raise AssertionError(ran.stderr or ran.stdout)
    out = ran.stdout + ran.stderr
    if "PASS" not in out:
        raise AssertionError(f"identical candidate should PASS:\n{out}")
    if "STATUS: REGRESSION" in out:
        raise AssertionError(out)

    bad = tmp / "bad.jsonl"
    with bad.open("w", encoding="utf-8") as fh:
        for row in rows:
            clone = json.loads(json.dumps(row))
            clone["release_tag"] = "candidate-bad"
            selfhost = clone["compile"]["selfhost"]
            selfhost["maxrss_kb"] = int(selfhost["maxrss_kb"] * 1.25) + 1
            fh.write(json.dumps(clone, sort_keys=True) + "\n")
    report_only = subprocess.run(
        [
            sys.executable,
            str(BENCH_BASELINE),
            "--compare",
            "v0.1.11",
            "--baselines",
            str(BASELINES),
            "--candidate",
            str(bad),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if report_only.returncode != 0:
        raise AssertionError(
            f"report-only must exit 0 on regression:\n{report_only.stderr or report_only.stdout}"
        )
    if "REGRESSION" not in (report_only.stdout + report_only.stderr):
        raise AssertionError(report_only.stdout + report_only.stderr)
    blocking = subprocess.run(
        [
            sys.executable,
            str(BENCH_BASELINE),
            "--compare",
            "v0.1.11",
            "--baselines",
            str(BASELINES),
            "--candidate",
            str(bad),
            "--fail-on-regression",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if blocking.returncode == 0:
        raise AssertionError("fail-on-regression must exit non-zero")
