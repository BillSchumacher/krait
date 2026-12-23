"""Baseline JSONL compare / regression gate helpers.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

DEFAULT_RSS_PCT = 10.0
DEFAULT_DISK_PCT = 10.0
DEFAULT_WALL_PCT = 15.0
DEFAULT_WALL_FLOOR_MS = 5.0


class CompareThresholds:
    """Configurable regression thresholds for --compare."""

    def __init__(
        self,
        rss_pct: float = DEFAULT_RSS_PCT,
        disk_pct: float = DEFAULT_DISK_PCT,
        wall_pct: float = DEFAULT_WALL_PCT,
        wall_floor_ms: float = DEFAULT_WALL_FLOOR_MS,
    ) -> None:
        if rss_pct < 0 or disk_pct < 0 or wall_pct < 0 or wall_floor_ms < 0:
            raise SystemExit("compare thresholds must be non-negative")
        self.rss_pct = float(rss_pct)
        self.disk_pct = float(disk_pct)
        self.wall_pct = float(wall_pct)
        self.wall_floor_ms = float(wall_floor_ms)


def load_jsonl(path: pathlib.Path) -> list[dict]:
    if not path.is_file():
        raise SystemExit(f"missing JSONL: {path}")
    rows: list[dict] = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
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
    """Strict compare key: (os, arch, link, cache_state, n)."""
    runtime = row.get("runtime") if isinstance(row.get("runtime"), dict) else {}
    return (
        row.get("os"),
        row.get("arch"),
        row.get("link"),
        row.get("cache_state"),
        _n_key(runtime.get("n")),
    )


def _disk_binary_bytes(block: dict) -> int | None:
    disk = block.get("disk_bytes")
    if isinstance(disk, dict) and "binary_bytes" in disk:
        try:
            return int(disk["binary_bytes"])
        except (TypeError, ValueError):
            return None
    if "binary_bytes" in block:
        try:
            return int(block["binary_bytes"])
        except (TypeError, ValueError):
            return None
    return None


def extract_metrics(row: dict) -> list[dict]:
    """Flatten comparable wall/RSS/disk metrics from one baseline row."""
    metrics: list[dict] = []

    def add(path: str, block: dict) -> None:
        if not isinstance(block, dict):
            return
        entry: dict = {"path": path}
        if "wall_ms" in block:
            entry["wall_ms"] = float(block["wall_ms"])
        if "maxrss_kb" in block:
            entry["maxrss_kb"] = int(block["maxrss_kb"])
        binary = _disk_binary_bytes(block)
        if binary is not None:
            entry["binary_bytes"] = binary
        if entry.keys() - {"path"}:
            metrics.append(entry)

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
                # Only gate Krait runtime rows; skip rust/pytorch peers.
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
    # Never flag improvements (cand <= prev).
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


def compare_rows(
    prev_rows: list[dict],
    cand_rows: list[dict],
    thresholds: CompareThresholds,
) -> dict:
    """Compare candidate rows to previous rows; only regressions are flagged."""
    prev_by_key: dict[tuple, dict] = {}
    for row in prev_rows:
        key = match_key(row)
        prev_by_key[key] = row

    passes: list[dict] = []
    regressions: list[dict] = []
    skipped: list[dict] = []

    for cand in cand_rows:
        key = match_key(cand)
        prev = prev_by_key.get(key)
        if prev is None:
            skipped.append(
                {
                    "status": "SKIPPED",
                    "key": key,
                    "reason": (
                        "no previous row matched (os, arch, link, cache_state, n); "
                        "skipping rather than false-flagging"
                    ),
                    "candidate_tag": cand.get("release_tag"),
                }
            )
            continue
        prev_metrics = {m["path"]: m for m in extract_metrics(prev)}
        for metric_row in extract_metrics(cand):
            path = metric_row["path"]
            prev_metric = prev_metrics.get(path)
            if prev_metric is None:
                skipped.append(
                    {
                        "status": "SKIPPED",
                        "key": key,
                        "path": path,
                        "reason": "metric path missing in previous row",
                    }
                )
                continue
            for metric in ("wall_ms", "maxrss_kb", "binary_bytes"):
                if metric not in metric_row or metric not in prev_metric:
                    continue
                prev_v = float(prev_metric[metric])
                cand_v = float(metric_row[metric])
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

    if regressions:
        status = "REGRESSION"
    elif not passes and skipped:
        status = "SKIPPED"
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
        lines.append("Legend: PASS · REGRESSION · SKIPPED")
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
        if not report.get("regressions") and not report.get("skipped"):
            lines.append("PASS all matched metrics within thresholds")
        elif not report.get("regressions"):
            lines.append("PASS no regressions (see SKIPPED rows)")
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
    fail = bool(args.fail_on_regression)
    if not fail:
        env = os.environ.get("KRAIT_BASELINE_FAIL_ON_REGRESSION", "").strip()
        fail = env in ("1", "true", "TRUE", "yes", "YES")
    if fail and report["summary"]["status"] == "REGRESSION":
        return 1
    return 0
