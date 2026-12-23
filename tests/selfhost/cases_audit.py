"""Regression tests for the self-host audit findings.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import pathlib
import subprocess

from harness import (
    KRAIT,
    ROOT,
    TARGET_ARGS,
    assert_err_contains,
    assert_ok,
    build_and_run,
    compile_ir_and_run,
    run_krait,
    write_file,
)


def test_audit_emit_llvm_const_generic_and_compiler(tmp: pathlib.Path) -> None:
    for src, name in [("examples/at.kr", "at"), ("selfhost/krait.kr", "krait")]:
        ll_path = tmp / f"{name}.ll"
        # Darwin CI compiles the compiler near this budget while the suite runs
        # other tests in parallel. Keep a hang cap, with room above that cost.
        limit = 180 if src == "selfhost/krait.kr" else 60
        proc = subprocess.run(
            [
                KRAIT,
                "build",
                src,
                "--emit-llvm",
                "--unproved",
                *TARGET_ARGS,
                "-o",
                str(ll_path),
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=limit,
            check=False,
        )
        assert_ok(proc, f"emit-llvm {src}")
        ir = ll_path.read_text(encoding="utf-8")
        if "define " not in ir:
            raise AssertionError(f"{src}: emitted LLVM IR has no functions")

    direct = subprocess.run(
        [
            KRAIT,
            "build",
            "examples/at.kr",
            "--emit-llvm-direct",
            "--unproved",
            *TARGET_ARGS,
            "-o",
            str(tmp / "at-direct.ll"),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if direct.returncode == 0:
        raise AssertionError("const-generic --emit-llvm-direct should fail quickly")


def test_audit_unproved_llvm_keeps_panics(tmp: pathlib.Path) -> None:
    ovf = write_file(
        tmp / "ovf.kr",
        "fn main() -> i32 {\n    let x: i32 = 2000000000;\n    x + x\n}\n",
    )
    ovf_ll = tmp / "ovf.ll"
    assert_ok(
        run_krait("build", ovf, "--emit-llvm-direct", "--unproved", *TARGET_ARGS, "-o", str(ovf_ll)),
        "llvm overflow",
    )
    ovf_ir = ovf_ll.read_text(encoding="utf-8")
    if "krait_panic_overflow" not in ovf_ir or "with.overflow" not in ovf_ir:
        raise AssertionError(ovf_ir)
    ran = compile_ir_and_run(ovf_ll, tmp / "ovf-bin", "overflow")
    if ran.returncode not in (134, -6):
        raise AssertionError(f"overflow binary exited {ran.returncode}")

    oob = write_file(
        tmp / "oob.kr",
        "fn idx() -> usize { 5 }\n"
        "fn main() -> i32 {\n"
        "    let xs: [i32; 4] = [1, 2, 3, 4];\n"
        "    xs[idx()]\n"
        "}\n",
    )
    oob_ll = tmp / "oob.ll"
    assert_ok(
        run_krait("build", oob, "--emit-llvm-direct", "--unproved", *TARGET_ARGS, "-o", str(oob_ll)),
        "llvm oob",
    )
    oob_ir = oob_ll.read_text(encoding="utf-8")
    if "krait_panic_bounds" not in oob_ir:
        raise AssertionError(oob_ir)
    ran_oob = compile_ir_and_run(oob_ll, tmp / "oob-bin", "bounds")
    if ran_oob.returncode not in (134, -6):
        raise AssertionError(f"bounds binary exited {ran_oob.returncode}")


def test_audit_nested_turbofish_and_implicit_generic(tmp: pathlib.Path) -> None:
    nested = write_file(
        tmp / "nested.kr",
        "fn id<T>(x: T) -> T { x }\n"
        "fn wrap<T>(x: T) -> T { id::<T>(x) }\n"
        "fn main() -> i32 {\n"
        "    let x: i32 = wrap::<i32>(7);\n"
        "    if x == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    assert_ok(run_krait("check", nested, "--unproved"), "nested turbofish")
    build_and_run(tmp, "nested", nested, extra=["--unproved"])

    implicit = write_file(
        tmp / "implicit.kr",
        "fn id<T>(x: T) -> T { x }\nfn main() -> i32 { if id(7) == 7 { 0 } else { 1 } }\n",
    )
    build_and_run(tmp, "implicit", implicit, ["id__m_i32"], extra=["--unproved"])
    missing = write_file(
        tmp / "missing_ty.kr",
        "fn make<T>() -> i32 { 0 }\nfn main() -> i32 { make() }\n",
    )
    assert_err_contains(
        run_krait("check", missing, "--unproved"),
        "K0201",
        "generic call needs explicit type arguments",
        "uninferred generic",
    )


def test_audit_struct_field_order_and_tail_type(tmp: pathlib.Path) -> None:
    fields = write_file(
        tmp / "fields.kr",
        "struct P { x: i32, y: i32 }\n"
        "fn main() -> i32 {\n"
        "    let p: P = P { y: 2, x: 1 };\n"
        "    if p.x == 1 && p.y == 2 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "fields", fields, [".y = 2", ".x = 1"], extra=["--unproved"])

    tail = write_file(tmp / "tail.kr", "fn main() -> i32 { true }\n")
    assert_err_contains(run_krait("check", tail, "--unproved"), "K0201", "type mismatch", "tail")


def test_audit_noncopy_moves_and_branches(tmp: pathlib.Path) -> None:
    unused = write_file(
        tmp / "unused.kr",
        "struct Holder { b: Buf }\n"
        "fn main() -> i32 {\n"
        "    let h: Holder = Holder { b: buf_new() };\n"
        "    0\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", unused, "--unproved"), "K0401", "was not consumed", "unused")

    arr = write_file(
        tmp / "arrbuf.kr",
        "fn take(b: Buf) -> i32 { if buf_len(&b) == 0 { 0 } else { 1 } }\n"
        "fn main() -> i32 {\n"
        "    let xs: [Buf; 1] = [buf_new()];\n"
        "    let a: i32 = take(xs[0]);\n"
        "    let b: i32 = take(xs[0]);\n"
        "    a + b\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", arr, "--unproved"), "K0401", label="array move")

    one = write_file(
        tmp / "one.kr",
        "struct Holder { b: Buf }\n"
        "fn consume(h: Holder) -> i32 { if buf_len(&h.b) == 0 { 0 } else { 1 } }\n"
        "fn main() -> i32 {\n"
        "    let h: Holder = Holder { b: buf_new() };\n"
        "    if true { consume(h) } else { 0 }\n"
        "}\n",
    )
    rejected = run_krait("check", one, "--unproved")
    if rejected.returncode != 1 or ("K0401" not in rejected.stderr and "K0501" not in rejected.stderr):
        raise AssertionError(f"one-sided consume was not rejected:\n{rejected.stderr}")

    both = write_file(
        tmp / "both.kr",
        "struct Holder { b: Buf }\n"
        "fn consume(h: Holder) -> i32 { if buf_len(&h.b) == 0 { 0 } else { 1 } }\n"
        "fn main() -> i32 {\n"
        "    let h: Holder = Holder { b: buf_new() };\n"
        "    if true { consume(h) } else { consume(h) }\n"
        "}\n",
    )
    assert_ok(run_krait("check", both, "--unproved"), "both branches consume")

    used = write_file(
        tmp / "used.kr",
        "struct Holder { b: Buf }\n"
        "fn consume(h: Holder) -> i32 { if buf_len(&h.b) == 0 { 0 } else { 1 } }\n"
        "fn main() -> i32 {\n"
        "    let h: Holder = Holder { b: buf_new() };\n"
        "    consume(h)\n"
        "}\n",
    )
    assert_ok(run_krait("check", used, "--unproved"), "used holder")


def test_audit_axioms_rejects_type_error(tmp: pathlib.Path) -> None:
    bad = run_krait("axioms", "examples/type_error.kr")
    if bad.returncode != 1:
        raise AssertionError(f"axioms type_error exit {bad.returncode}\n{bad.stdout}\n{bad.stderr}")
    if "K0201" not in bad.stderr:
        raise AssertionError(bad.stderr)
    good = run_krait("axioms", "examples/add.kr")
    assert_ok(good, "axioms add")


def test_audit_unproved_ref_array_literal(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "refarr.kr",
        "fn id(x: &i32) -> &i32 { x }\n"
        "fn main() -> i32 {\n"
        "    let x: i32 = 4;\n"
        "    let xs: [&i32; 1] = [&x];\n"
        "    let ys: [&i32; 1] = [id(xs[0])];\n"
        "    if ys[0] == xs[0] { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "refarr", src, extra=["--unproved"])
