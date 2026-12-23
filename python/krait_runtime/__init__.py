"""Thin Python wrapper over a proved Krait cdylib C ABI.

Krait is source-available under MITNC-1.0 (not OSI-approved open source).

ABI: `krait_dot_bf16(a: uint16*, b: uint16*) -> float32` reads eight bf16 lanes.
ABI: `krait_dot_bf16_boundary(a, b, len, out) -> int32` returns 0, or 1/2 on error.
ABI: `krait_dot_bf16_checked(n: int32) -> int32` requires `n == 8`.
ABI: bf16 bits are the high 16 bits of IEEE float32 (truncation, not rounding).
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path


class KraitBoundaryError(RuntimeError):
    """Raised when a C ABI boundary check fails."""


def _load(path: str | os.PathLike[str] | None = None) -> ctypes.CDLL:
    candidate = Path(path or os.environ.get("KRAIT_CDYLIB", "libkrait_dot_bf16.so"))
    lib = ctypes.CDLL(str(candidate))
    if hasattr(lib, "krait_dot_bf16"):
        lib.krait_dot_bf16.argtypes = [
            ctypes.POINTER(ctypes.c_uint16),
            ctypes.POINTER(ctypes.c_uint16),
        ]
        lib.krait_dot_bf16.restype = ctypes.c_float
    if hasattr(lib, "krait_dot_bf16_boundary"):
        lib.krait_dot_bf16_boundary.argtypes = [
            ctypes.POINTER(ctypes.c_uint16),
            ctypes.POINTER(ctypes.c_uint16),
            ctypes.c_int64,
            ctypes.POINTER(ctypes.c_float),
        ]
        lib.krait_dot_bf16_boundary.restype = ctypes.c_int32
    if hasattr(lib, "krait_dot_bf16_checked"):
        lib.krait_dot_bf16_checked.argtypes = [ctypes.c_int32]
        lib.krait_dot_bf16_checked.restype = ctypes.c_int32
    if hasattr(lib, "krait_dot_bf16_checked_boundary"):
        lib.krait_dot_bf16_checked_boundary.argtypes = [
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_int32),
        ]
        lib.krait_dot_bf16_checked_boundary.restype = ctypes.c_int32
    return lib


def _bf16_bits(value: float) -> int:
    bits = ctypes.c_uint32.from_buffer_copy(ctypes.c_float(value)).value
    return (bits >> 16) & 0xFFFF


def dot_bf16(a: list[float], b: list[float], lib_path: str | None = None) -> float:
    if len(a) != 8 or len(b) != 8:
        raise KraitBoundaryError("dot_bf16 expects length 8")
    lib = _load(lib_path)
    aa = (ctypes.c_uint16 * 8)(*[_bf16_bits(x) for x in a])
    bb = (ctypes.c_uint16 * 8)(*[_bf16_bits(x) for x in b])
    if hasattr(lib, "krait_dot_bf16_boundary"):
        out = ctypes.c_float()
        rc = lib.krait_dot_bf16_boundary(aa, bb, 8, ctypes.byref(out))
        if rc != 0:
            raise KraitBoundaryError(f"boundary error {rc}")
        return float(out.value)
    return float(lib.krait_dot_bf16(aa, bb))


def dot_bf16_checked(n: int, lib_path: str | None = None) -> int:
    lib = _load(lib_path)
    if hasattr(lib, "krait_dot_bf16_checked_boundary"):
        out = ctypes.c_int32()
        rc = lib.krait_dot_bf16_checked_boundary(n, ctypes.byref(out))
        if rc != 0:
            raise KraitBoundaryError(f"precondition failed: n == 8 (got {n})")
        return int(out.value)
    return int(lib.krait_dot_bf16_checked(n))
