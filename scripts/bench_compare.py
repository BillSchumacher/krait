"""Baseline JSONL compare / regression gate helpers.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import re
import sys

DEFAULT_RSS_PCT = 10.0
DEFAULT_DISK_PCT = 10.0
DEFAULT_WALL_PCT = 15.0
DEFAULT_WALL_FLOOR_MS = 5.0
METRIC_NAMES = ("wall_ms", "maxrss_kb", "binary_bytes")

# Match scripts/release.sh SemVer: vMAJOR.MINOR.PATCH with optional -rc.N (N >= 1).
SEMVER_TAG_RE = re.compile(
    r"^v(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"
    r"(-rc\.[1-9][0-9]{0,8})?$"
)


def require_semver_tag(tag: str) -> str:
    """Accept a SemVer release tag or exit non-zero."""
    if not isinstance(tag, str) or not tag:
        raise SystemExit("baseline tag must be a non-empty SemVer string (e.g. v0.1.12)")
    if SEMVER_TAG_RE.fullmatch(tag) is None:
        raise SystemExit(
            f"baseline tag {tag!r} is not SemVer "
            f"(want vMAJOR.MINOR.PATCH[-rc.N], N>=1)"
        )
    return tag


def _require_finite(name: str, value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise SystemExit(f"{name} must be numeric, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise SystemExit(f"{name} must be finite, got {value!r}")
    return number


class CompareThresholds:
    """Configurable regression thresholds for --compare."""

    def __init__(
        self,
        rss_pct: float = DEFAULT_RSS_PCT,
        disk_pct: float = DEFAULT_DISK_PCT,
        wall_pct: float = DEFAULT_WALL_PCT,
        wall_floor_ms: float = DEFAULT_WALL_FLOOR_MS,
    ) -> None:
        self.rss_pct = _require_finite("rss_pct", rss_pct)
        self.disk_pct = _require_finite("disk_pct", disk_pct)
        self.wall_pct = _require_finite("wall_pct", wall_pct)
        self.wall_floor_ms = _require_finite("wall_floor_ms", wall_floor_ms)
        if self.rss_pct < 0 or self.disk_pct < 0 or self.wall_pct < 0 or self.wall_floor_ms < 0:
            raise SystemExit("compare thresholds must be non-negative")


def load_jsonl(path: pathlib.Path) -> list[dict]:
    if not path.is_file():
        raise SystemExit(f"missing JSONL: {path}")
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return []
    rows: list[dict] = []
    for i, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            raise SystemExit(f"blank JSONL line {i} in {path}")
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"malformed JSONL line {i} in {path}: {exc}") from exc
        if not isinstance(row, dict):
            raise SystemExit(f"JSONL line {i} in {path} is not an object")
        rows.append(row)
    return rows


def _n_key(n: object) -> object:
    if isinstance(n, dict):
        return tuple(sorted((str(k), n[k]) for k in n))
    return n


def match_key(row: dict) -> tuple:
    """Strict compare key including quick / rss_method / schema_version."""
    runtime = row.get("runtime") if isinstance(row.get("runtime"), dict) else {}
    return (
        row.get("os"),
        row.get("arch"),
        row.get("link"),
        row.get("cache_state"),
        _n_key(runtime.get("n")),
        bool(row.get("quick", False)),
        row.get("rss_method"),
        row.get("schema_version"),
    )


def _parse_nonneg_number(name: str, raw: object) -> float:
    """Reject bools, strings, negatives, overflow, and non-finite values."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise SystemExit(f"{name} must be a numeric int/float, got {raw!r}")
    if raw < 0:
        raise SystemExit(f"{name} must be non-negative, got {raw!r}")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise SystemExit(f"{name} is not convertible to float: {raw!r}") from exc
    return _require_finite(name, value)


def _disk_binary_bytes(block: dict) -> int | None:
    raw = None
    disk = block.get("disk_bytes")
    if isinstance(disk, dict) and "binary_bytes" in disk:
        raw = disk["binary_bytes"]
    elif "binary_bytes" in block:
        raw = block["binary_bytes"]
    if raw is None:
        return None
    return int(_parse_nonneg_number("binary_bytes", raw))


def _metric_value(block: dict, metric: str) -> float | None:
    if metric == "binary_bytes":
        binary = _disk_binary_bytes(block)
        return None if binary is None else float(binary)
    if metric not in block:
        return None
    return _parse_nonneg_number(metric, block[metric])


def extract_metrics(row: dict) -> dict[str, dict]:
    """Flatten comparable wall/RSS/disk metrics keyed by path."""
    metrics: dict[str, dict] = {}

    def add(path: str, block: dict) -> None:
        if not isinstance(block, dict):
            return
        entry: dict = {"path": path}
        for metric in METRIC_NAMES:
            value = _metric_value(block, metric)
            if value is not None:
                entry[metric] = value
        if entry.keys() - {"path"}:
            metrics[path] = entry

    compile_block = row.get("compile")
    if isinstance(compile_block, dict):
        selfhost = compile_block.get("selfhost")
        if isinstance(selfhost, dict):
            add("compile.selfhost", selfhost)
        incremental = compile_block.get("incremental")
        if isinstance(incremental, dict):
            for name, block in incremental.items():
                if isinstance(block, dict):
                    add(f"compile.incremental.{name}", block)
        examples = compile_block.get("examples")
        if isinstance(examples, list):
            for i, block in enumerate(examples):
                if not isinstance(block, dict):
                    continue
                label = block.get("target") or block.get("example") or str(i)
                add(f"compile.examples.{label}", block)

    runtime = row.get("runtime")
    if isinstance(runtime, dict) and runtime.get("skipped") is not True:
        results = runtime.get("results")
        if isinstance(results, list):
            for block in results:
                if not isinstance(block, dict):
                    continue
                if block.get("runtime") != "krait":
                    continue
                kernel = block.get("kernel", "kernel")
                add(f"runtime.krait.{kernel}", block)

    prove = row.get("prove")
    if isinstance(prove, dict) and prove.get("skipped") is not True:
        add("prove", prove)
    return metrics


def _pct_delta(prev: float, cand: float) -> float:
    if prev == 0:
        return 0.0 if cand == 0 else float("inf")
    return ((cand - prev) / abs(prev)) * 100.0


def _is_regression(
    metric: str,
    prev: float,
    cand: float,
    thresholds: CompareThresholds,
) -> bool:
    if cand <= prev:
        return False
    delta_pct = _pct_delta(prev, cand)
    if metric == "maxrss_kb":
        return delta_pct > thresholds.rss_pct
    if metric in ("binary_bytes", "disk_bytes"):
        return delta_pct > thresholds.disk_pct
    if metric == "wall_ms":
        if (cand - prev) < thresholds.wall_floor_ms:
            return False
        return delta_pct > thresholds.wall_pct
    return False


def _date_key(row: dict) -> str:
    value = row.get("date_utc")
    return value if isinstance(value, str) else ""


def _index_prev_rows(prev_rows: list[dict]) -> dict[tuple, dict]:
    """Index previous rows by match key; warn and keep latest date_utc on dupes."""
    prev_by_key: dict[tuple, dict] = {}
    for row in prev_rows:
        key = match_key(row)
        existing = prev_by_key.get(key)
        if existing is None:
            prev_by_key[key] = row
            continue
        sys.stderr.write(
            "bench_compare: duplicate previous row for match key "
            f"{key!r}; keeping latest date_utc\n"
        )
        if _date_key(row) >= _date_key(existing):
            prev_by_key[key] = row
    return prev_by_key


def _compare_matched_pair(
    prev: dict,
    cand: dict,
    key: tuple,
    thresholds: CompareThresholds,
    passes: list[dict],
    regressions: list[dict],
    skipped: list[dict],
) -> None:
    prev_metrics = extract_metrics(prev)
    cand_metrics = extract_metrics(cand)
    for path in sorted(set(prev_metrics) | set(cand_metrics)):
        prev_metric = prev_metrics.get(path)
        cand_metric = cand_metrics.get(path)
        if prev_metric is None:
            skipped.append(
                {
                    "status": "SKIPPED",
                    "key": key,
                    "path": path,
                    "reason": "metric path missing in previous row",
                    "kind": "incomplete",
                }
            )
            continue
        if cand_metric is None:
            skipped.append(
                {
                    "status": "SKIPPED",
                    "key": key,
                    "path": path,
                    "reason": "metric path missing in candidate row",
                    "kind": "incomplete",
                }
            )
            continue
        for metric in METRIC_NAMES:
            prev_has = metric in prev_metric
            cand_has = metric in cand_metric
            if prev_has and cand_has:
                prev_v = float(prev_metric[metric])
                cand_v = float(cand_metric[metric])
                item = {
                    "path": path,
                    "metric": metric,
                    "prev": prev_v,
                    "cand": cand_v,
                    "delta_pct": round(_pct_delta(prev_v, cand_v), 3),
                    "key": key,
                    "prev_tag": prev.get("release_tag"),
                    "candidate_tag": cand.get("release_tag"),
                }
                if _is_regression(metric, prev_v, cand_v, thresholds):
                    item["status"] = "REGRESSION"
                    regressions.append(item)
                else:
                    item["status"] = "PASS"
                    passes.append(item)
            elif prev_has or cand_has:
                side = "candidate" if prev_has else "previous"
                skipped.append(
                    {
                        "status": "SKIPPED",
                        "key": key,
                        "path": path,
                        "metric": metric,
                        "reason": f"{metric} missing in {side} row",
                        "kind": "incomplete",
                    }
                )


TARGET_OS_ARCH: dict[str, tuple[str, str]] = {
    "linux-amd64": ("linux", "x86_64"),
    "linux-arm64": ("linux", "aarch64"),
    "darwin-arm64": ("darwin", "arm64"),
}


def resolve_target_os_arch(target: str) -> tuple[str, str]:
    """Map CI matrix target names to (os, arch) from platform.machine()."""
    if not target:
        raise SystemExit("--target must be a non-empty matrix target name")
    mapped = TARGET_OS_ARCH.get(target)
    if mapped is None:
        known = ", ".join(sorted(TARGET_OS_ARCH))
        raise SystemExit(f"unknown --target {target!r}; want one of: {known}")
    return mapped


def filter_rows_by_target(
    rows: list[dict],
    target: str,
    *,
    reject_other: bool = False,
) -> list[dict]:
    """Keep rows whose (os, arch) match the matrix target.

    Previous ledger rows from other targets are dropped silently. Candidate
    rows from a different (os, arch) fail closed when reject_other=True.
    """
    want_os, want_arch = resolve_target_os_arch(target)
    kept: list[dict] = []
    for row in rows:
        os_name = row.get("os")
        arch = row.get("arch")
        if os_name == want_os and arch == want_arch:
            kept.append(row)
            continue
        if reject_other:
            raise SystemExit(
                f"--target {target} expects os={want_os!r} arch={want_arch!r}, "
                f"got os={os_name!r} arch={arch!r} "
                f"in release_tag={row.get('release_tag')!r}"
            )
    return kept


def compare_rows(
    prev_rows: list[dict],
    cand_rows: list[dict],
    thresholds: CompareThresholds,
) -> dict:
    """Compare candidate rows to previous rows; only regressions are flagged."""
    prev_by_key = _index_prev_rows(prev_rows)
    passes: list[dict] = []
    regressions: list[dict] = []
    skipped: list[dict] = []
    matched_prev_keys: set[tuple] = set()

    for cand in cand_rows:
        key = match_key(cand)
        prev = prev_by_key.get(key)
        if prev is None:
            skipped.append(
                {
                    "status": "SKIPPED",
                    "key": key,
                    "reason": (
                        "no previous row matched "
                        "(os, arch, link, cache_state, n, quick, rss_method, "
                        "schema_version); skipping rather than false-flagging"
                    ),
                    "candidate_tag": cand.get("release_tag"),
                    "kind": "nomatch",
                }
            )
            continue
        matched_prev_keys.add(key)
        _compare_matched_pair(
            prev, cand, key, thresholds, passes, regressions, skipped
        )

    for key in sorted(prev_by_key.keys(), key=lambda item: repr(item)):
        if key in matched_prev_keys:
            continue
        skipped.append(
            {
                "status": "SKIPPED",
                "key": key,
                "reason": "no candidate row matched previous baseline row",
                "prev_tag": prev_by_key[key].get("release_tag"),
                "kind": "incomplete",
            }
        )

    incomplete = any(item.get("kind") == "incomplete" for item in skipped)
    if regressions:
        status = "REGRESSION"
    elif not passes and not regressions:
        status = "NO_MATCH"
    elif incomplete:
        status = "INCOMPLETE"
    else:
        status = "PASS"
    return {
        "passes": passes,
        "regressions": regressions,
        "skipped": skipped,
        "summary": {
            "status": status,
            "pass": len(passes),
            "regression": len(regressions),
            "skipped": len(skipped),
        },
    }


def format_compare_report(report: dict, markdown: bool = False) -> str:
    summary = report.get("summary", {})
    status = summary.get("status", "PASS")
    lines: list[str] = []
    if markdown:
        lines.append("## Baseline compare")
        lines.append("")
        lines.append(
            f"**Status:** `{status}` · "
            f"PASS={summary.get('pass', 0)} · "
            f"REGRESSION={summary.get('regression', 0)} · "
            f"SKIPPED={summary.get('skipped', 0)}"
        )
        lines.append("")
        lines.append("| status | path | metric | prev | cand | delta_% |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: |")
        for item in report.get("regressions", []):
            lines.append(
                f"| REGRESSION | `{item.get('path')}` | `{item.get('metric')}` | "
                f"{item.get('prev')} | {item.get('cand')} | {item.get('delta_pct')} |"
            )
        for item in report.get("skipped", []):
            reason = str(item.get("reason", "")).replace("|", "/")
            lines.append(
                f"| SKIPPED | `{item.get('path', item.get('key'))}` |  |  |  | {reason} |"
            )
        lines.append("")
        lines.append("Legend: PASS · REGRESSION · SKIPPED · NO_MATCH · INCOMPLETE")
    else:
        lines.append(
            f"STATUS: {status}  PASS={summary.get('pass', 0)}  "
            f"REGRESSION={summary.get('regression', 0)}  "
            f"SKIPPED={summary.get('skipped', 0)}"
        )
        for item in report.get("regressions", []):
            lines.append(
                f"REGRESSION {item.get('path')} {item.get('metric')} "
                f"prev={item.get('prev')} cand={item.get('cand')} "
                f"delta_pct={item.get('delta_pct')}"
            )
        for item in report.get("skipped", []):
            lines.append(
                f"SKIPPED key={item.get('key')} path={item.get('path', '')} "
                f"reason={item.get('reason')}"
            )
        if status == "PASS":
            lines.append("PASS all matched metrics within thresholds")
        elif status == "NO_MATCH":
            lines.append("NO_MATCH zero metrics compared (empty or all SKIPPED)")
        elif status == "INCOMPLETE":
            lines.append("INCOMPLETE missing prev/candidate metrics (see SKIPPED)")
    return "\n".join(lines) + "\n"


def resolve_candidate_rows(
    candidate: str,
    baselines_path: pathlib.Path,
    baseline_rows: list[dict] | None = None,
) -> list[dict]:
    """Load candidate rows from a JSONL path or a release_tag in baselines."""
    path = pathlib.Path(candidate)
    if path.is_file():
        return load_jsonl(path)
    rows = baseline_rows if baseline_rows is not None else load_jsonl(baselines_path)
    matched = [row for row in rows if row.get("release_tag") == candidate]
    if not matched:
        alt = candidate[1:] if candidate.startswith("v") else f"v{candidate}"
        matched = [row for row in rows if row.get("release_tag") == alt]
    if not matched:
        raise SystemExit(
            f"--candidate {candidate!r} is neither a JSONL file nor a release_tag "
            f"in {baselines_path}"
        )
    return matched


def rows_for_tag(rows: list[dict], tag: str) -> tuple[str, list[dict]]:
    matched = [row for row in rows if row.get("release_tag") == tag]
    resolved = tag
    if not matched:
        alt = tag[1:] if tag.startswith("v") else f"v{tag}"
        matched = [row for row in rows if row.get("release_tag") == alt]
        if matched:
            resolved = alt
    return resolved, matched


def _fail_on_regression_requested(args: argparse.Namespace) -> bool:
    if bool(args.fail_on_regression):
        return True
    env = os.environ.get("KRAIT_BASELINE_FAIL_ON_REGRESSION", "").strip()
    return env in ("1", "true", "TRUE", "yes", "YES")


def _blocking_status(status: str) -> bool:
    return status in ("REGRESSION", "NO_MATCH", "INCOMPLETE")


def run_compare(args: argparse.Namespace) -> int:
    baselines_path = pathlib.Path(args.baselines)
    baseline_rows = load_jsonl(baselines_path)
    _prev_tag, prev_rows = rows_for_tag(baseline_rows, args.compare)
    if not prev_rows:
        raise SystemExit(f"no baseline rows for --compare tag {args.compare!r}")

    candidate = args.candidate
    if not candidate:
        raise SystemExit("--candidate is required with --compare (JSONL path or tag)")
    cand_rows = resolve_candidate_rows(candidate, baselines_path, baseline_rows)
    target = getattr(args, "target", "") or ""
    if target:
        # Scope multi-target ledgers to one CI matrix job (cold+warm for one OS/arch).
        prev_rows = filter_rows_by_target(prev_rows, target, reject_other=False)
        cand_rows = filter_rows_by_target(cand_rows, target, reject_other=True)
        if not prev_rows:
            raise SystemExit(
                f"no previous baseline rows for --compare {args.compare!r} "
                f"with --target {target!r}"
            )
        if not cand_rows:
            raise SystemExit(
                f"no candidate rows for --target {target!r} "
                f"(empty after os/arch filter)"
            )
    thresholds = CompareThresholds(
        rss_pct=args.rss_pct,
        disk_pct=args.disk_pct,
        wall_pct=args.wall_pct,
        wall_floor_ms=args.wall_floor_ms,
    )
    report = compare_rows(prev_rows, cand_rows, thresholds)
    text = format_compare_report(report, markdown=bool(args.markdown))
    sys.stdout.write(text)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(format_compare_report(report, markdown=True))
    if _fail_on_regression_requested(args) and _blocking_status(
        report["summary"]["status"]
    ):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) == 2 and argv[0] == "--check-tag":
        require_semver_tag(argv[1])
        return 0
    raise SystemExit(
        "usage: bench_compare.py --check-tag <vMAJOR.MINOR.PATCH[-rc.N]>"
    )


if __name__ == "__main__":
    raise SystemExit(main())
