"""Restored bounds, rejection, and module checks from the deleted Cargo tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import pathlib

from harness import assert_err_contains, assert_ok, build_and_run, run_krait, write_file

REJECT_CASES = [
    ('selfhost_array-0', 'fn main() -> i32 {\n    let xs: [i32; 4] = [10, 20, 30, 40];\n    xs[4]\n}', 'K0301'),
    ('selfhost_array-1', 'fn main() -> i32 {\n    let xs: [i32; 4] = [1, 2, 3];\n    xs[0]\n}', 'K0201'),
    ('selfhost_bounds-0', 'fn main() -> i32 {\n    let xs: [i32; 4] = [10, 20, 30, 40];\n    xs[4]\n}', 'K0301'),
    ('selfhost_bounds-2', 'fn main() -> i32 { let xs: [i32; 4] = [1, 2, 3, 4]; xs[5] }', 'K0301'),
    ('selfhost_bounds-5', 'fn n(x: i32) -> i32 ensures { x < 9 } ensures { x < 8 } { 0 }\nfn main() -> i32 { n(1) }', 'K0310'),
    ('selfhost_buf_arrays-3', 'fn main() -> i32 {\n    let xs: [Buf; 1] = [1];\n    if buf_len(&xs[0]) == 0 { 0 } else { 1 }\n}', 'K0201'),
    ('selfhost_gaps-0', 'fn main() -> i32 {\n    let mut x: i32 = 1;\n    let a: &mut i32 = &mut x;\n    let b: &mut i32 = &mut x;\n    0\n}', 'K0402'),
    ('selfhost_gaps-2', 'fn main() -> i32 {\n    let mut x: i32 = 1;\n    let a: &mut i32 = &mut x;\n    x = 2;\n    0\n}', 'K0403'),
    ('selfhost_num-1', 'fn main() -> i32 {\n    let y: f32 = 1;\n    if y == 1.0 { 0 } else { 1 }\n}', 'K0201'),
    ('selfhost_scalar-6', 'fn main() -> i32 {\n    let x: f16 = 1.0;\n    let y: f32 = x;\n    0\n}', 'K0201'),
    ('selfhost_scalar_arrays-7', 'fn main() -> i32 {\n    let xs: [i32; 2] = [1, 2];\n    let ys: [i64; 2] = xs;\n    if ys[0] == 1 { 0 } else { 1 }\n}', 'K0201'),
    ('selfhost_surface-3', 'fn main() -> i32 {\n    let x: f32 = 1.0;\n    let y: f64 = x;\n    0\n}', 'K0201'),
    ('selfhost_surface-4', 'enum Color { Red, Blue }\nenum Flag { On, Off }\nfn main() -> i32 {\n    let c: Color = Flag::On;\n    0\n}', 'K0201'),
    ('selfhost_unit-4', 'fn main() -> i32 { let u: () = 1; 0 }', 'K0201'),
    ('selfhost_unit-5', 'fn main() -> i32 { let u: () = (); 0 }', 'K0001'),
]

PROVED_REJECTS = [
    ('selfhost_bounds-4', 'fn n(xs: &[i32; 4], i: usize) -> i32 requires { i < 4 || i < 1 } { xs[i] }\nfn main() -> i32 { let a: [i32; 4] = [1, 2, 3, 4]; n(&a, 0) }', 'K0301'),
    ('selfhost_proved_refs-1', 'fn second<const N: usize>(xs: [i32; N]) -> i32 { xs[1] }\nfn main() -> i32 { 0 }', 'K0301'),
    ('selfhost_safety-0', 'fn main() -> i32 {\n    let x: i32 = 2000000000;\n    x + x\n}', 'K0302'),
    ('selfhost_safety-1', 'fn main() -> i32 {\n    let n: i32 = 0;\n    1 / n\n}', 'K0303'),
    ('selfhost_scalar-7', 'fn widen(x: i64) -> i64 { x + 1 }\nfn main() -> i32 { 0 }', 'K0302'),
]


def test_restored_programs_are_rejected(tmp: pathlib.Path) -> None:
    for name, src, code in REJECT_CASES:
        path = write_file(tmp / f"{name}.kr", src + "\n")
        assert_err_contains(run_krait("check", path, "--unproved"), code, label=name)


def test_restored_proved_checks_reject_and_unproved_runs(tmp: pathlib.Path) -> None:
    for name, src, code in PROVED_REJECTS:
        path = write_file(tmp / f"{name}.kr", src + "\n")
        assert_err_contains(run_krait("check", path), code, label=name)
        assert_ok(run_krait("check", path, "--unproved"), name + " --unproved")


def test_counted_while_increment_is_proved(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "while_step.kr",
        "fn main() -> i32 {\n    let mut step: i32 = 0;\n    while step < 40 {\n        step = step + 1;\n    }\n    if step == 40 { 0 } else { 1 }\n}\n",
    )
    build_and_run(tmp, "while_step", src)
    open_hi = write_file(
        tmp / "while_max.kr",
        "fn main() -> i32 {\n    let mut step: i32 = 0;\n    while step <= 2147483647 {\n        step = step + 1;\n    }\n    0\n}\n",
    )
    assert_err_contains(run_krait("check", open_hi), "K0302", label="while max increment")
    unbounded = write_file(
        tmp / "while_true.kr",
        "fn main() -> i32 {\n    let mut step: i32 = 0;\n    while true {\n        step = step + 1;\n    }\n    0\n}\n",
    )
    assert_err_contains(run_krait("check", unbounded), "K0302", label="while true increment")


def test_restored_missing_module_and_examples(tmp: pathlib.Path) -> None:
    assert_err_contains(run_krait("check", "examples/lex_sample.kr"), "K0002", label="lex_sample")
    for src in [
        "examples/add.kr",
        "examples/array.kr",
        "examples/at.kr",
        "examples/dot_bf16.kr",
        "examples/matmul_bf16.kr",
        "examples/nested.kr",
        "examples/tiny_transformer.kr",
    ]:
        assert_ok(run_krait("check", src), src)
    outer = tmp / "outer.kr"
    write_file(
        outer,
        "mod inner {\n    fn one() -> i32 { 1 }\n}\nfn get() -> i32 { inner::one() }\n",
    )
    main = write_file(tmp / "main.kr", "mod outer;\nfn main() -> i32 { if outer::get() == 1 { 0 } else { 1 } }\n")
    build_and_run(tmp, "mods", main, extra=["--unproved"])


def test_json_assumptions_from_requires(tmp: pathlib.Path) -> None:
    """Failed contract goals include the requires clauses as assumptions."""
    path = write_file(
        tmp / "false_ens.json.kr",
        "fn inc(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 100 }\n"
        "    ensures { x > 100 }\n"
        "{ x + 1 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    proc = run_krait("check", path, "--json")
    if proc.returncode != 1:
        raise AssertionError(proc.stderr)
    diag = next(d for d in json.loads(proc.stdout) if d.get("code") == "K0320")
    assumptions = diag.get("assumptions") or []
    if not isinstance(assumptions, list) or not assumptions:
        raise AssertionError(f"expected non-empty assumptions, got: {diag}")
    joined = " ".join(str(a) for a in assumptions)
    if "x >= 0" not in joined or "x < 100" not in joined:
        raise AssertionError(f"assumptions missing requires text: {diag}")

    oob = write_file(tmp / "oob_no_req.kr", "fn main() -> i32 {\n    let xs: [i32; 4] = [1, 2, 3, 4];\n    xs[4]\n}\n")
    oob_proc = run_krait("check", oob, "--json")
    if oob_proc.returncode != 1:
        raise AssertionError(oob_proc.stderr)
    oob_diag = next(d for d in json.loads(oob_proc.stdout) if d.get("code") == "K0301")
    if oob_diag.get("assumptions") != []:
        raise AssertionError(f"constant OOB should keep empty assumptions: {oob_diag}")


def test_json_smt_counterexample_model(tmp: pathlib.Path) -> None:
    """A sat SMT goal surfaces a solver model, not only constant OOB indices."""
    path = write_file(
        tmp / "cex_model.kr",
        "fn bad(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 100 }\n"
        "    ensures { x > 100 }\n"
        "{ x + 1 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    proc = run_krait("check", path, "--json")
    if proc.returncode != 1:
        raise AssertionError(proc.stderr)
    diag = next(d for d in json.loads(proc.stdout) if d.get("code") == "K0320")
    if diag.get("status") != "false":
        raise AssertionError(f"expected status false with a model, got: {diag}")
    counter = diag.get("counterexample") or {}
    if "x" not in counter:
        raise AssertionError(f"expected model binding for x, got: {diag}")
    x_val = counter["x"]
    if not isinstance(x_val, int) or x_val < 0 or x_val >= 100:
        raise AssertionError(f"counterexample x out of requires range: {diag}")

    cvc = run_krait("check", path, "--json", "--solver", "cvc5")
    if cvc.returncode != 1:
        raise AssertionError(cvc.stderr)
    cvc_diag = next(d for d in json.loads(cvc.stdout) if d.get("code") == "K0320")
    cvc_cx = cvc_diag.get("counterexample") or {}
    if cvc_diag.get("status") != "false" or "x" not in cvc_cx:
        raise AssertionError(f"cvc5 should also surface a model: {cvc_diag}")
