"""Metric parsing and regression helpers for baseline JSONL compare.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import math

DEFAULT_RSS_PCT = 10.0
DEFAULT_DISK_PCT = 10.0
DEFAULT_WALL_PCT = 15.0
DEFAULT_WALL_FLOOR_MS = 5.0
DEFAULT_DISK_FLOOR_BYTES = 65536

DISK_BYTE_METRICS = ("binary_bytes", "cache_bytes", "temp_bytes", "total_bytes")
METRIC_NAMES = ("wall_ms", "maxrss_kb", *DISK_BYTE_METRICS)


def _require_finite(name: str, value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise SystemExit(f"{name} must be numeric, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise SystemExit(f"{name} must be finite, got {value!r}")
    return number


def _format_raw(raw: object, limit: int = 64) -> str:
    """Summarize oversized values so stderr stays readable (e.g. 10**400)."""
    try:
        text = repr(raw)
    except Exception:  # noqa: BLE001 — repr can fail on exotic objects
        text = f"<unreprable {type(raw).__name__}>"
    if len(text) <= limit:
        return text
    head = max(16, limit // 2)
    return f"{text[:head]}...<{len(text)} chars>"


class CompareThresholds:
    """Configurable regression thresholds for --compare."""

    def __init__(
        self,
        rss_pct: float = DEFAULT_RSS_PCT,
        disk_pct: float = DEFAULT_DISK_PCT,
        wall_pct: float = DEFAULT_WALL_PCT,
        wall_floor_ms: float = DEFAULT_WALL_FLOOR_MS,
        disk_floor_bytes: float = DEFAULT_DISK_FLOOR_BYTES,
    ) -> None:
        self.rss_pct = _require_finite("rss_pct", rss_pct)
        self.disk_pct = _require_finite("disk_pct", disk_pct)
        self.wall_pct = _require_finite("wall_pct", wall_pct)
        self.wall_floor_ms = _require_finite("wall_floor_ms", wall_floor_ms)
        self.disk_floor_bytes = _require_finite("disk_floor_bytes", disk_floor_bytes)
        if (
            self.rss_pct < 0
            or self.disk_pct < 0
            or self.wall_pct < 0
            or self.wall_floor_ms < 0
            or self.disk_floor_bytes < 0
        ):
            raise SystemExit("compare thresholds must be non-negative")


def _parse_nonneg_number(name: str, raw: object) -> float:
    """Reject bools, strings, negatives, overflow, and non-finite values."""
    shown = _format_raw(raw)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise SystemExit(f"{name} must be a numeric int/float, got {shown}")
    if raw < 0:
        raise SystemExit(f"{name} must be non-negative, got {shown}")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise SystemExit(f"{name} is not convertible to float: {shown}") from exc
    return _require_finite(name, value)


def _parse_byte_count(name: str, raw: object) -> int:
    """Strict non-negative integer bytes; reject bool/str/NaN/Inf/non-int floats."""
    shown = _format_raw(raw)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise SystemExit(f"{name} must be a non-negative integer, got {shown}")
    if isinstance(raw, float):
        if not math.isfinite(raw) or raw != math.trunc(raw):
            raise SystemExit(f"{name} must be a non-negative integer, got {shown}")
        if raw < 0:
            raise SystemExit(f"{name} must be non-negative, got {shown}")
        return int(raw)
    if raw < 0:
        raise SystemExit(f"{name} must be non-negative, got {shown}")
    # Reject ints that cannot convert to float (e.g. 10**400) so compare_rows
    # raises a truncated SystemExit instead of an OverflowError traceback.
    try:
        _require_finite(name, float(raw))
    except (OverflowError, ValueError) as exc:
        raise SystemExit(f"{name} is not convertible to float: {shown}") from exc
    return int(raw)


def _disk_field(block: dict, field: str) -> int | None:
    raw = None
    disk = block.get("disk_bytes")
    if isinstance(disk, dict) and field in disk:
        raw = disk[field]
    elif field in block:
        raw = block[field]
    if raw is None:
        return None
    return _parse_byte_count(field, raw)


def _metric_value(block: dict, metric: str) -> float | None:
    if metric in DISK_BYTE_METRICS:
        value = _disk_field(block, metric)
        if value is None:
            return None
        try:
            return float(value)
        except OverflowError as exc:
            shown = _format_raw(value)
            raise SystemExit(
                f"{metric} is not convertible to float: {shown}"
            ) from exc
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


def is_regression(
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
    if metric in DISK_BYTE_METRICS or metric == "disk_bytes":
        # Pair relative disk growth with an absolute noise floor so small
        # fixtures (e.g. add.kr cache_bytes ~4 KiB) do not flake.
        if (cand - prev) < thresholds.disk_floor_bytes:
            return False
        return delta_pct > thresholds.disk_pct
    if metric == "wall_ms":
        if (cand - prev) < thresholds.wall_floor_ms:
            return False
        return delta_pct > thresholds.wall_pct
    return False


# Keep the private name used by older call sites / tests.
_is_regression = is_regression
