#!/usr/bin/env python3
"""End-to-end: load the proved Krait bf16 cdylib and check numerics + boundaries."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from krait_runtime import KraitBoundaryError, dot_bf16, dot_bf16_checked


def main() -> int:
    lib = os.environ.get("KRAIT_CDYLIB", "/tmp/libkrait_dot_bf16.so")
    got = dot_bf16([1.0] * 8, [2.0] * 8, lib)
    if abs(got - 16.0) > 1e-3:
        print(f"numerical mismatch: {got}", file=sys.stderr)
        return 1
    mixed = dot_bf16([1.0, 2.0, 3.0, 4.0, 0.5, 0.25, 8.0, 1.5], [1.0] * 8, lib)
    expect = 1 + 2 + 3 + 4 + 0.5 + 0.25 + 8 + 1.5
    if abs(mixed - expect) > 1e-2:
        print(f"mixed mismatch: {mixed} vs {expect}", file=sys.stderr)
        return 1
    try:
        dot_bf16_checked(7, lib)
        print("expected boundary failure for n != 8", file=sys.stderr)
        return 1
    except KraitBoundaryError:
        pass
    if dot_bf16_checked(8, lib) != 8:
        print("checked kernel failed for n == 8", file=sys.stderr)
        return 1
    manifest_candidates = [
        Path(str(lib) + ".axioms.json"),
        Path(lib).with_suffix(".axioms.json"),
        Path("/tmp/libkrait_dot_bf16.axioms.json"),
    ]
    found = next((p for p in manifest_candidates if p.exists()), None)
    if found is None:
        print("axiom manifest missing", file=sys.stderr)
        return 1
    data = json.loads(found.read_text())
    if "axioms" not in data:
        print("axiom manifest missing axioms key", file=sys.stderr)
        return 1
    print("python bf16 kernel ok", got, mixed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
