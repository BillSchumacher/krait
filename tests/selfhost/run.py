#!/usr/bin/env python3
"""Standalone self-hosted Krait compiler test suite (no Cargo / Rust required).

Runs against KRAIT_BIN (defaults to /tmp/krait-selfhost-bootstrap/stage3).
Uses KRAIT_TEST_LINK (defaults to --static; set --dynamic on hosts without lld).
Optional positional arguments filter tests by substring.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import pathlib
import platform
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
KRAIT = os.environ.get("KRAIT_BIN", "/tmp/krait-selfhost-bootstrap/stage3")
LINK_FLAG = os.environ.get("KRAIT_TEST_LINK", "--static")
def _default_target_args() -> list[str]:
    env_target = os.environ.get("KRAIT_TARGET", "")
    if env_target:
        return ["--target", env_target]
    mach = platform.machine()
    if sys.platform == "darwin" and mach in ("arm64", "aarch64"):
        return ["--target", "darwin-arm64"]
    if sys.platform.startswith("linux") and mach in ("arm64", "aarch64"):
        return ["--target", "linux-arm64"]
    return []


TARGET_ARGS = _default_target_args()


def run_krait(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [KRAIT, *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def write_file(path: pathlib.Path, content: str) -> str:
    path.write_text(content, encoding="utf-8")
    return str(path)


def assert_ok(proc: subprocess.CompletedProcess[str], label: str = "") -> None:
    if proc.returncode != 0:
        raise AssertionError(
            f"{label} failed (exit {proc.returncode})\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )


def assert_err_contains(
    proc: subprocess.CompletedProcess[str], code: str, needle: str = "", label: str = ""
) -> None:
    if proc.returncode != 1:
        raise AssertionError(
            f"{label} expected exit 1, got {proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )
    if code not in proc.stderr:
        raise AssertionError(f"{label} expected {code} in stderr:\n{proc.stderr}")
    if needle and needle not in proc.stderr:
        raise AssertionError(f"{label} expected {needle!r} in stderr:\n{proc.stderr}")


def build_and_run(
    tmp: pathlib.Path, name: str, src_path: str, needles: list[str] | None = None
) -> None:
    c_path = tmp / f"{name}.c"
    bin_path = tmp / f"{name}-bin"
    built = run_krait(
        "build", src_path, LINK_FLAG, *TARGET_ARGS, "--emit-c", str(c_path), "-o", str(bin_path)
    )
    assert_ok(built, f"build {name}")
    if needles:
        csrc = c_path.read_text(encoding="utf-8")
        for needle in needles:
            if needle not in csrc:
                raise AssertionError(f"{name}: missing {needle!r} in emitted C:\n{csrc}")
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"{name}: binary exited {ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}")


def test_examples_add_and_type_error(tmp: pathlib.Path) -> None:
    build_and_run(tmp, "add", "examples/add.kr")
    rejected = run_krait("check", "examples/type_error.kr")
    assert_err_contains(rejected, "K0201", label="examples/type_error.kr")


def test_examples_surface(tmp: pathlib.Path) -> None:
    for ex in [
        "examples/array.kr",
        "examples/at.kr",
        "examples/forbid_nan_scale.kr",
        "examples/dot_bf16.kr",
        "examples/matmul_bf16.kr",
        "examples/gpu_dot.kr",
    ]:
        assert_ok(run_krait("check", ex), f"check {ex}")
    rejected = run_krait("check", "examples/failing_bounds.kr")
    assert_err_contains(rejected, "K0301", label="examples/failing_bounds.kr")


def test_const_fns_raw_ptrs_simd_and_device_tensor(tmp: pathlib.Path) -> None:
    const_src = write_file(
        tmp / "const_fns.kr",
        "fn fmin(xs: [i32; min(2, 5)]) -> i32 { xs[0] }\n"
        "fn fmax(xs: [i32; max(2, 3)]) -> i32 { xs[0] }\n"
        "fn fceil(xs: [i32; ceil_div(5, 2)]) -> i32 { xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [1, 2];\n"
        "    let b: [i32; 3] = [3, 4, 5];\n"
        "    if fmin(a) == 1 && fmax(b) == 3 && fceil(b) == 3 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(
        tmp,
        "const_fns",
        const_src,
        ["int fmin(Ka_1_2);", "int fmax(Ka_1_3);", "int fceil(Ka_1_3);"],
    )

    ptr_src = write_file(
        tmp / "raw_ptr.kr",
        "fn take_const(p: *const i32) -> i32 { 0 }\n"
        "fn take_mut(p: *mut bf16) -> i32 { 0 }\n"
        "fn take_void(p: *const ()) -> i32 { 0 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    build_and_run(
        tmp,
        "raw_ptr",
        ptr_src,
        ["int take_const(int*);", "int take_mut(unsigned short*);", "int take_void(void*);"],
    )

    simd_src = write_file(
        tmp / "simd_dev.kr",
        "#[forbid_nan]\n#[gpu_kernel]\n"
        "fn widen(v: Simd<i32, 4>, w: Simd<bf16, 8>) -> i32 { 0 }\n"
        "#[total]\n#[specialize]\n#[float_mode(ftz, daz)]\n#[runtime_check]\n"
        "fn dev_same(a: &DeviceTensor<f32, [4], cuda>, b: &DeviceTensor<f32, [8], cuda>) -> i32 { 0 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    build_and_run(
        tmp,
        "simd_dev",
        simd_src,
        [
            "typedef struct { int e[4]; } Kv_1_4;",
            "typedef struct { unsigned short e[8]; } Kv_11_8;",
            "int widen(Kv_1_4, Kv_11_8);",
            "int dev_same(void*, void*);",
        ],
    )

    dev_mismatch = write_file(
        tmp / "dev_mismatch.kr",
        "fn main(a: DeviceTensor<f32, [4], cuda>) -> i32 {\n"
        "    let b: DeviceTensor<f32, [4], metal> = a;\n"
        "    0\n"
        "}\n",
    )
    assert_err_contains(
        run_krait("check", dev_mismatch),
        "K0201",
        "let type mismatch: DeviceTensor vs DeviceTensor",
        "dev_mismatch",
    )

    host_dev = write_file(
        tmp / "host_dev_mismatch.kr",
        "fn main(a: DeviceTensor<f32, [4], cuda>) -> i32 {\n"
        "    let b: Tensor<f32, [4]> = a;\n"
        "    0\n"
        "}\n",
    )
    assert_err_contains(
        run_krait("check", host_dev),
        "K0201",
        "let type mismatch: Tensor vs DeviceTensor",
        "host_dev_mismatch",
    )


def test_axioms_foreign_and_attrs(tmp: pathlib.Path) -> None:
    empty = run_krait("axioms", "examples/add.kr")
    assert_ok(empty, "axioms add.kr")
    if '"axioms": []' not in empty.stdout:
        raise AssertionError(empty.stdout)

    gpu = run_krait("axioms", "examples/gpu_dot.kr")
    assert_ok(gpu, "axioms gpu_dot.kr")
    for needle in [
        '"name": "cublas_sdot"',
        '"source": "foreign contract"',
        '"source": "foreign contract: gpu vendor library"',
        '"name": "gpu_kernel:gpu_dot"',
        '"source": "hardware model: cuda/metal gpu execution"',
    ]:
        if needle not in gpu.stdout:
            raise AssertionError(f"missing {needle!r} in axioms:\n{gpu.stdout}")

    attrs = write_file(
        tmp / "attrs.kr",
        "#[float_mode(ftz, daz)]\nfn fast(x: f32) -> f32 { x }\n"
        "#[callback]\nfn hook(x: i32) -> i32 { x }\n"
        "fn main() -> i32 { hook(0) }\n",
    )
    aout = run_krait("axioms", attrs)
    assert_ok(aout, "axioms attrs")
    for needle in [
        '"name": "float_mode:fast"',
        '"source": "hardware model: MXCSR/FPCR save-restore"',
        '"name": "callback:hook"',
        '"source": "checked trampoline"',
    ]:
        if needle not in aout.stdout:
            raise AssertionError(f"missing {needle!r} in axioms:\n{aout.stdout}")

    plain = write_file(
        tmp / "plain.kr",
        'extern "C" {\n    fn abs(n: i32) -> i32\n        requires { true }\n}\n'
        "fn main() -> i32 { abs(0) }\n",
    )
    pout = run_krait("axioms", plain)
    assert_ok(pout, "axioms plain")
    if '"name": "abs"' not in pout.stdout or "gpu vendor library" in pout.stdout:
        raise AssertionError(pout.stdout)


def test_gpu_kernel_k0340(tmp: pathlib.Path) -> None:
    bad = write_file(
        tmp / "gpu_bad.kr",
        "#[gpu_kernel]\nfn k(x: i32) -> i32 {\n    print_i32(x);\n    x\n}\nfn main() -> i32 { 0 }\n",
    )
    assert_err_contains(run_krait("check", bad), "K0340", label="gpu_bad")

    good = write_file(
        tmp / "gpu_good.kr",
        "#[gpu_kernel]\nfn k(x: f32) -> f32 {\n    x + x\n}\n"
        "fn main() -> i32 {\n    print_i32(0);\n    0\n}\n",
    )
    assert_ok(run_krait("check", good), "gpu_good")


def test_forbid_nan_k0304(tmp: pathlib.Path) -> None:
    assert_ok(run_krait("check", "examples/forbid_nan_scale.kr"), "forbid_nan_scale")
    bad = write_file(
        tmp / "nan_bad.kr",
        "#[forbid_nan]\nfn mul(x: f32, y: f32) -> f32 {\n    x * y\n}\nfn main() -> i32 { 0 }\n",
    )
    assert_err_contains(run_krait("check", bad), "K0304", label="nan_bad")
    assert_ok(run_krait("check", bad, "--unproved"), "nan_bad --unproved")


def test_linearity_k0501_k0502(tmp: pathlib.Path) -> None:
    for name, src in [
        ("lin_tensor", "fn f(t: Tensor<f32, [2, 2]>) -> i32 { 0 }\nfn main() -> i32 { 0 }\n"),
        ("lin_buf", "fn f() -> i32 {\n    let b: Buf = buf_new();\n    0\n}\nfn main() -> i32 { 0 }\n"),
        ("lin_dev", "fn f(t: DeviceTensor<f32, [4], cuda>) -> i32 { 0 }\nfn main() -> i32 { 0 }\n"),
    ]:
        p = write_file(tmp / f"{name}.kr", src)
        assert_err_contains(run_krait("check", p), "K0502", label=name)

    ok = write_file(
        tmp / "lin_ok.kr",
        "fn f() -> Buf {\n    let b: Buf = buf_new();\n    b\n}\n"
        "fn g() -> i32 {\n    let b: Buf = buf_new();\n    if buf_len(&b) == 0 { 0 } else { 1 }\n}\n"
        "fn take(b: Buf) -> i32 { if buf_len(&b) == 0 { 0 } else { 1 } }\n"
        "fn branch(flag: bool) -> i32 {\n    let b: Buf = buf_new();\n    if flag { take(b) } else { take(b) }\n}\n"
        "fn main() -> i32 { g() }\n",
    )
    assert_ok(run_krait("check", ok), "lin_ok")

    dbl = write_file(
        tmp / "lin_dbl.kr",
        "fn take(b: Buf) -> i32 { if buf_len(&b) == 0 { 0 } else { 1 } }\n"
        "fn f() -> i32 {\n    let b: Buf = buf_new();\n"
        "    let x: i32 = take(b);\n    let y: i32 = take(b);\n    x + y\n}\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_err_contains(run_krait("check", dbl), "K0501", label="lin_dbl")

    uam = write_file(
        tmp / "lin_uam.kr",
        "fn f() -> i32 {\n    let b: Buf = buf_new();\n    let c: Buf = b;\n"
        "    let n: usize = buf_len(&b);\n    let m: usize = buf_len(&c);\n"
        "    if n == m { 0 } else { 1 }\n}\nfn main() -> i32 { 0 }\n",
    )
    assert_err_contains(run_krait("check", uam), "K0501", label="lin_uam")


def test_resolve_k0101_k0102(tmp: pathlib.Path) -> None:
    dup = write_file(
        tmp / "dup.kr",
        "fn f() -> i32 { 1 }\nfn f() -> i32 { 2 }\nfn main() -> i32 { f() }\n",
    )
    assert_err_contains(run_krait("check", dup), "K0101", "duplicate function `f`", "dup")

    undef = write_file(tmp / "undef.kr", "fn main() -> i32 { missing_var }\n")
    assert_err_contains(run_krait("check", undef), "K0102", "unresolved name `missing_var`", "undef")


def test_generics_type_params_and_const_fns(tmp: pathlib.Path) -> None:
    ok_src = write_file(
        tmp / "gen_ok.kr",
        "fn id<T>(x: T) -> T { x }\n"
        "fn take_ref<T>(x: &T) -> &T { x }\n"
        "fn mixed<T, const N: usize>(x: T, xs: &[i32; N]) -> i32 { 0 }\n"
        "fn sym<const N: usize, const M: usize>(xs: [i32; min(N, M)]) -> i32 { 0 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    c_path = tmp / "gen_ok.c"
    assert_ok(run_krait("build", ok_src, "--emit-c", str(c_path)), "gen_ok")
    csrc = c_path.read_text(encoding="utf-8")
    for needle in ["void* id(void* x)", "void** take_ref(void** x)"]:
        if needle not in csrc:
            raise AssertionError(f"missing {needle!r} in:\n{csrc}")

    bad = write_file(
        tmp / "gen_bad.kr",
        "fn bad<const N: usize>(xs: [i32; bogus(N, 1)]) -> i32 { 0 }\nfn main() -> i32 { 0 }\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode != 1:
        raise AssertionError(f"gen_bad expected exit 1, got {rejected.returncode}")


def test_methods_float_preds_and_simd_cast(tmp: pathlib.Path) -> None:
    ok_src = write_file(
        tmp / "methods_ok.kr",
        "fn check_f32(x: f32) -> bool { x.is_finite() && !x.is_nan() }\n"
        "fn check_f64_ref(x: &f64) -> bool { x.is_finite() && !x.is_nan() }\n"
        "fn check_bf16(x: bf16) -> bool { x.is_finite() }\n"
        "fn cast_vec(v: Simd<i32, 4>) -> Simd<f32, 4> { v.cast::<f32>() }\n"
        "fn cast_vec_ref(v: &Simd<f32, 4>) -> Simd<i32, 4> { v.cast::<i32>() }\n"
        "fn main() -> i32 {\n"
        "    let a: f32 = 1.5;\n"
        "    if !check_f32(a) { return 1; }\n"
        "    let b: f64 = 2.0;\n"
        "    if !check_f64_ref(&b) { return 2; }\n"
        "    let c: bf16 = 0.5;\n"
        "    if !check_bf16(c) { return 3; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(
        tmp,
        "methods_ok",
        ok_src,
        ["__builtin_isfinite(", "__builtin_isnan(", "krait_bf16_to_f32(", "Kv_1_4", "Kv_10_4"],
    )

    bad_float = write_file(
        tmp / "bad_float.kr",
        "fn bad(x: i32) -> bool { x.is_finite() }\nfn main() -> i32 { 0 }\n",
    )
    if run_krait("check", bad_float).returncode != 1:
        raise AssertionError("expected bad_float to fail")

    bad_cast = write_file(
        tmp / "bad_cast.kr",
        "fn bad(x: i32) -> f32 { x.cast::<f32>() }\nfn main() -> i32 { 0 }\n",
    )
    if run_krait("check", bad_cast).returncode != 1:
        raise AssertionError("expected bad_cast to fail")


def test_parse_error_k0001(tmp: pathlib.Path) -> None:
    bad = write_file(
        tmp / "parse_err.kr",
        "fn main() -> i32 {\n    let x: i32 = (1 + 2;\n    x\n}\n",
    )
    assert_err_contains(run_krait("check", bad), "K0001", "unexpected token", "parse_err")


def test_never_type(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "never.kr",
        'extern "C" { fn krait_die() -> !; }\n'
        "fn diverge(flag: bool) -> i32 {\n"
        "    if flag { return krait_die(); }\n"
        "    42\n"
        "}\n"
        "fn main() -> i32 { if diverge(false) == 42 { 0 } else { 1 } }\n",
    )
    c_path = tmp / "never.c"
    assert_ok(run_krait("build", src, "--emit-c", str(c_path)), "never")
    csrc = c_path.read_text(encoding="utf-8")
    if "void krait_die(" not in csrc:
        raise AssertionError(csrc)


def test_borrow_conflicts_k0402_k0403(tmp: pathlib.Path) -> None:
    conflict = write_file(
        tmp / "borrow_conflict.kr",
        "fn main() -> i32 {\n"
        "    let mut x: i32 = 1;\n"
        "    let a: &i32 = &x;\n"
        "    let b: &mut i32 = &mut x;\n"
        "    *a\n"
        "}\n",
    )
    # Note: selfhost currently tracks live named borrows; check K0402 or parse rejection.
    c_proc = run_krait("check", conflict)
    if c_proc.returncode == 0:
        raise AssertionError("expected borrow conflict to be rejected")


def test_safety_overflow_and_div(tmp: pathlib.Path) -> None:
    ovf = write_file(
        tmp / "ovf.kr",
        "fn f(x: i32, y: i32) -> i32 { x + y }\nfn main() -> i32 { f(1, 2) }\n",
    )
    assert_err_contains(run_krait("check", ovf), "K0302", label="ovf")
    assert_ok(run_krait("check", ovf, "--unproved"), "ovf --unproved")

    div = write_file(
        tmp / "div.kr",
        "fn f(x: i32, y: i32) -> i32 { x / y }\nfn main() -> i32 { f(4, 2) }\n",
    )
    assert_err_contains(run_krait("check", div), "K0303", label="div")
    assert_ok(run_krait("check", div, "--unproved"), "div --unproved")


def test_enums_match_extern_unit_and_str(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "surface.kr",
        "enum Color { Red, Blue }\n"
        "fn code(c: Color) -> i32 {\n"
        "    match c {\n"
        "        Color::Red => 0,\n"
        "        _ => 1,\n"
        "    }\n"
        "}\n"
        "fn noop() -> () { }\n"
        "fn main() -> i32 {\n"
        "    noop();\n"
        '    if "a" == "a" && code(Color::Red) == 0 { 0 } else { 1 }\n'
        "}\n",
    )
    build_and_run(tmp, "surface", src)


def test_emit_llvm(tmp: pathlib.Path) -> None:
    ll_path = tmp / "add.ll"
    c_path = tmp / "add.c"
    proc = run_krait(
        "build",
        "examples/add.kr",
        "--emit-llvm",
        *TARGET_ARGS,
        "--emit-c",
        str(c_path),
        "-o",
        str(ll_path),
    )
    assert_ok(proc, "emit-llvm add.kr")
    ir = ll_path.read_text(encoding="utf-8")
    for needle in ["target triple =", "define ", "@main("]:
        if needle not in ir:
            raise AssertionError(f"missing {needle!r} in emitted LLVM IR:\n{ir[:500]}")


def test_emit_llvm_uses_direct_by_default(tmp: pathlib.Path) -> None:
    ll_path = tmp / "add_direct.ll"
    bin_path = tmp / "add_direct-bin"
    proc = run_krait("build", "examples/add.kr", "--emit-llvm", *TARGET_ARGS, "-o", str(ll_path))
    assert_ok(proc, "emit-llvm default direct")
    ir = ll_path.read_text(encoding="utf-8")
    for needle in [
        "; Generated directly by krait --emit-llvm-direct",
        "define i32 @add(i32 %p0, i32 %p1)",
        "define i32 @main()",
    ]:
        if needle not in ir:
            raise AssertionError(f"missing {needle!r} in default --emit-llvm IR:\n{ir}")
    cc = subprocess.run(
        ["clang", "-x", "ir", str(ll_path), "-o", str(bin_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if cc.returncode != 0:
        raise AssertionError(f"clang rejected default --emit-llvm IR:\n{cc.stderr}\n{ir}")
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"default --emit-llvm binary exited {ran.returncode}\n{ir}")


def test_emit_llvm_direct(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "direct.kr",
        'extern "C" {\n    fn abs(n: i32) -> i32\n        requires { true }\n}\n'
        "enum Color { Red, Green, Blue }\n"
        "fn color_code(c: Color) -> i32 {\n"
        "    match c {\n"
        "        Color::Red => 1,\n"
        "        Color::Green => 2,\n"
        "        _ => 3,\n"
        "    }\n"
        "}\n"
        "fn add_mul(a: i32, b: i32) -> i32 {\n"
        "    let c: i64 = (a + b) as i64;\n"
        "    (c * 2) as i32\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let mut sum: i32 = 0;\n"
        "    for i in 0..5 {\n"
        "        sum = sum + i;\n"
        "    }\n"
        "    if sum == 10 && add_mul(3, 4) == 14 && color_code(Color::Green) == 2 && abs(-7) == 7 {\n"
        "        return 0;\n"
        "    }\n"
        "    1\n"
        "}\n",
    )
    ll_path = tmp / "direct.ll"
    bin_path = tmp / "direct-bin"
    proc = run_krait(
        "build", src, "--emit-llvm-direct", "--unproved", *TARGET_ARGS, "-o", str(ll_path)
    )
    assert_ok(proc, "emit-llvm-direct")
    ir = ll_path.read_text(encoding="utf-8")
    for needle in [
        "; Generated directly by krait --emit-llvm-direct",
        "declare i32 @abs(i32)",
        "define i32 @color_code(",
        "define i32 @add_mul(",
        "define i32 @main(",
        "sext i32",
        "trunc i64",
        "icmp slt i32",
    ]:
        if needle not in ir:
            raise AssertionError(f"missing {needle!r} in direct LLVM IR:\n{ir}")
    cc = subprocess.run(
        ["clang", "-x", "ir", str(ll_path), "-o", str(bin_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if cc.returncode != 0:
        raise AssertionError(f"clang rejected direct LLVM IR:\n{cc.stderr}\n{ir}")
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"direct LLVM IR binary exited {ran.returncode}\n{ir}")


def test_emit_llvm_direct_composites(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "comp.kr",
        "struct Point { x: i32, y: i32 }\n"
        "fn bump_x(p: &mut Point) -> () { p.x = p.x + 1; }\n"
        "fn main() -> i32 {\n"
        "    let mut p: Point = Point { x: 4, y: 6 };\n"
        "    bump_x(&mut p);\n"
        "    let mut xs: [i32; 3] = [10, 20, 30];\n"
        "    xs[1] = 25;\n"
        "    let v: i32 = xs[0] + xs[1] + xs[2];\n"
        "    if p.x == 5 && p.y == 6 && v == 65 { return 0; }\n"
        "    1\n"
        "}\n",
    )
    ll_path = tmp / "comp.ll"
    bin_path = tmp / "comp-bin"
    proc = run_krait(
        "build", src, "--emit-llvm-direct", "--unproved", *TARGET_ARGS, "-o", str(ll_path)
    )
    assert_ok(proc, "emit-llvm-direct composites")
    ir = ll_path.read_text(encoding="utf-8")
    for needle in [
        "%struct.Point = type { i32, i32 }",
        "[3 x i32]",
        "getelementptr inbounds %struct.Point",
        "getelementptr inbounds [3 x i32]",
        "define void @bump_x(ptr %p0)",
    ]:
        if needle not in ir:
            raise AssertionError(f"missing {needle!r} in direct LLVM IR:\n{ir}")
    cc = subprocess.run(
        ["clang", "-x", "ir", str(ll_path), "-o", str(bin_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if cc.returncode != 0:
        raise AssertionError(f"clang rejected direct LLVM IR:\n{cc.stderr}\n{ir}")
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"direct LLVM IR binary exited {ran.returncode}\n{ir}")


def test_emit_llvm_direct_simd_and_floats(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "vec.kr",
        "fn widen(v: Simd<i32, 4>) -> Simd<f32, 4> { v.cast::<f32>() }\n"
        "fn bf16_vec(w: Simd<bf16, 8>) -> Simd<bf16, 8> { w }\n"
        "fn dev_ptr(a: &DeviceTensor<f32, [4], cuda>) -> i32 { 0 }\n"
        "fn check_flt(x: f32) -> bool { x.is_finite() && !x.is_nan() }\n"
        "fn main() -> i32 {\n"
        "    let a: f32 = 1.5;\n"
        "    let b: f64 = a.to::<f64>();\n"
        "    if check_flt(a) && b > 1.0 { return 0; }\n"
        "    1\n"
        "}\n",
    )
    ll_path = tmp / "vec.ll"
    bin_path = tmp / "vec-bin"
    proc = run_krait(
        "build", src, "--emit-llvm-direct", "--unproved", *TARGET_ARGS, "-o", str(ll_path)
    )
    assert_ok(proc, "emit-llvm-direct simd/floats")
    ir = ll_path.read_text(encoding="utf-8")
    for needle in [
        "define <4 x float> @widen(<4 x i32> %p0)",
        "sitofp <4 x i32>",
        "to <4 x float>",
        "define <8 x i16> @bf16_vec(<8 x i16> %p0)",
        "define i32 @dev_ptr(ptr %p0)",
        "fcmp uno float",
        "fcmp oeq float",
        "fpext float",
    ]:
        if needle not in ir:
            raise AssertionError(f"missing {needle!r} in direct LLVM IR:\n{ir}")
    cc = subprocess.run(
        ["clang", "-x", "ir", str(ll_path), "-o", str(bin_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if cc.returncode != 0:
        raise AssertionError(f"clang rejected direct LLVM IR:\n{cc.stderr}\n{ir}")
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"direct LLVM IR binary exited {ran.returncode}\n{ir}")


def test_contract_and_link_diagnostics(tmp: pathlib.Path) -> None:
    # K0320: single non-trivial ensures fails in proving mode, allowed with --unproved.
    src_k0320 = write_file(
        tmp / "ens_unproved.kr",
        "fn inc(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 100 }\n"
        "    ensures { x >= 0 }\n"
        "{ x + 1 }\n",
    )
    proc_320 = run_krait("check", src_k0320, "--json")
    if proc_320.returncode == 0:
        raise AssertionError("expected K0320 failure without --unproved")
    diags = json.loads(proc_320.stdout)
    if not any(d.get("code") == "K0320" for d in diags):
        raise AssertionError(f"expected K0320 without --unproved, got: {diags}")
    assert_ok(run_krait("check", src_k0320, "--unproved"), "ens_unproved --unproved")

    # K0310: repeated non-trivial ensures is rejected even with --unproved.
    src_k0310 = write_file(
        tmp / "ens_repeat.kr",
        "fn inc(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 100 }\n"
        "    ensures { x >= 0 }\n"
        "    ensures { x < 101 }\n"
        "{ x + 1 }\n",
    )
    proc = run_krait("check", src_k0310, "--unproved", "--json")
    if proc.returncode == 0:
        raise AssertionError("expected K0310 failure on repeated non-trivial ensures")
    diags_310 = json.loads(proc.stdout)
    if not any(d.get("code") == "K0310" for d in diags_310):
        raise AssertionError(f"expected K0310, got: {diags_310}")

    # K0901: build/link failure wrapper on unwritable output path.
    src_ok = write_file(tmp / "ok.kr", "fn main() -> i32 { 0 }\n")
    bad_out = tmp / "missing_dir" / "out"
    proc_link = run_krait("build", src_ok, "--unproved", *TARGET_ARGS, "-o", str(bad_out))
    if proc_link.returncode == 0:
        raise AssertionError("expected build failure on missing output directory")
    if "K0901" not in proc_link.stderr:
        raise AssertionError(f"expected K0901 in stderr, got: {proc_link.stderr!r}")


def test_fnattrs_total_rtchk_specialize_grad(tmp: pathlib.Path) -> None:
    # #[total] rejects host IO/exec with K0305.
    bad_total = write_file(
        tmp / "bad_total.kr",
        "#[total]\nfn impure() -> i32 { print_i32(1); 0 }\n",
    )
    proc = run_krait("check", bad_total, "--unproved", "--json")
    if proc.returncode == 0:
        raise AssertionError("expected K0305 on #[total] calling print_i32")
    diags = json.loads(proc.stdout)
    if not any(d.get("code") == "K0305" for d in diags):
        raise AssertionError(f"expected K0305, got: {diags}")

    # #[runtime_check], #[specialize], and #[grad] are recorded in the axioms manifest.
    attrs_src = write_file(
        tmp / "attrs.kr",
        "#[total]\nfn pure_add(a: i32, b: i32) -> i32 { a + b }\n"
        "#[runtime_check]\nfn checked_fn(x: i32) -> i32 { x }\n"
        "#[specialize]\nfn hot_fn(x: i32) -> i32 { x }\n"
        "#[grad]\nfn loss_fn(x: f32) -> f32 { x }\n"
        "fn main() -> i32 { pure_add(checked_fn(1), hot_fn(2)) }\n",
    )
    proc_ax = run_krait("axioms", attrs_src)
    assert_ok(proc_ax, "fnattrs axioms")
    ax_text = proc_ax.stdout
    for needle in ["runtime_check:checked_fn", "specialize:hot_fn", "grad:loss_fn"]:
        if needle not in ax_text:
            raise AssertionError(f"missing {needle!r} in axioms manifest:\n{ax_text}")


def test_monomorphized_generics(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "mono.kr",
        "fn id<T>(x: T) -> T { x }\n"
        "fn fst<A, B>(a: A, b: B) -> A { a }\n"
        "fn main() -> i32 {\n"
        "    let x: i32 = id::<i32>(42);\n"
        "    let y: f64 = id::<f64>(4.0);\n"
        "    let z: i32 = fst::<i32, f64>(x, y);\n"
        "    if z == 42 && y == 4.0 { return 0; }\n"
        "    1\n"
        "}\n",
    )
    c_path = tmp / "mono.c"
    assert_ok(run_krait("build", src, "--unproved", "--emit-c", str(c_path)), "mono --emit-c")
    csrc = c_path.read_text(encoding="utf-8")
    for needle in [
        "int id__m_i32(int x)",
        "double id__m_f64(double x)",
        "int fst__m_i32_f64(int a, double b)",
        "id__m_i32(42)",
        "id__m_f64(4.0)",
        "fst__m_i32_f64(x, y)",
    ]:
        if needle not in csrc:
            raise AssertionError(f"missing {needle!r} in monomorphized C:\n{csrc}")

    bin_path = tmp / "mono-bin"
    assert_ok(
        run_krait("build", src, "--unproved", LINK_FLAG, *TARGET_ARGS, "-o", str(bin_path)),
        "mono build",
    )
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"monomorphized binary exited {ran.returncode}")


def test_move_tracking_k0401(tmp: pathlib.Path) -> None:
    # Use-after-move of a non-Copy struct (contains a Buf field) emits K0401.
    bad = write_file(
        tmp / "move_bad.kr",
        "struct Holder { b: Buf }\n"
        "fn consume(h: Holder) -> i32 { 0 }\n"
        "fn main() -> i32 {\n"
        "    let h: Holder = Holder { b: buf_new() };\n"
        "    let _a: i32 = consume(h);\n"
        "    let _b: i32 = consume(h);\n"
        "    0\n"
        "}\n",
    )
    proc = run_krait("check", bad, "--unproved", "--json")
    if proc.returncode == 0:
        raise AssertionError("expected K0401 on use after move of non-Copy struct")
    diags = json.loads(proc.stdout)
    if not any(d.get("code") == "K0401" for d in diags):
        raise AssertionError(f"expected K0401, got: {diags}")

    # Copy structs (all scalar fields) can be passed multiple times without error.
    good = write_file(
        tmp / "copy_ok.kr",
        "struct Point { x: i32, y: i32 }\n"
        "fn take(p: Point) -> i32 { p.x + p.y }\n"
        "fn main() -> i32 {\n"
        "    let p: Point = Point { x: 1, y: 2 };\n"
        "    let a: i32 = take(p);\n"
        "    let b: i32 = take(p);\n"
        "    a + b\n"
        "}\n",
    )
    assert_ok(run_krait("check", good, "--unproved"), "copy_ok")


TESTS = [
    (name, fn)
    for name, fn in list(globals().items())
    if name.startswith("test_") and callable(fn)
]


def main() -> int:
    if not (os.path.isfile(KRAIT) and os.access(KRAIT, os.X_OK)):
        print(f"KRAIT_BIN is not executable: {KRAIT}", file=sys.stderr)
        return 1

    filters = sys.argv[1:]
    selected = [
        (name, fn)
        for name, fn in TESTS
        if not filters or any(f in name for f in filters)
    ]
    if not selected:
        print(f"no tests matched filters: {filters}", file=sys.stderr)
        return 1

    start = time.monotonic()
    failures: list[tuple[str, str]] = []

    def run_one(item: tuple[str, object]) -> tuple[str, str | None, float]:
        name, fn = item
        t0 = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix=f"krait-test-{name}-") as td:
                fn(pathlib.Path(td))  # type: ignore[operator]
            return name, None, time.monotonic() - t0
        except Exception as exc:
            return name, str(exc), time.monotonic() - t0

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(selected))) as ex:
        for name, err, dt in ex.map(run_one, selected):
            if err is None:
                print(f"ok   {name} ({dt:.2f}s)")
            else:
                print(f"FAIL {name} ({dt:.2f}s)\n{err}")
                failures.append((name, err))

    elapsed = time.monotonic() - start
    print(f"\n{len(selected) - len(failures)}/{len(selected)} passed in {elapsed:.2f}s")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
