"""Direct and default LLVM emission tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import pathlib
import subprocess

from harness import (
    TARGET_ARGS,
    assert_ok,
    run_krait,
    write_file,
)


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


