"""Contract, attribute, monomorphization, and move tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess

from harness import (
    KRAIT,
    LINK_FLAG,
    ROOT,
    TARGET_ARGS,
    assert_ok,
    run_krait,
    write_file,
)


def test_contract_and_link_diagnostics(tmp: pathlib.Path) -> None:
    # SMT proves an ensures clause that follows from requires.
    src_ok = write_file(
        tmp / "ens_proved.kr",
        "fn inc(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 100 }\n"
        "    ensures { x >= 0 }\n"
        "{ x + 1 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_ok(run_krait("check", src_ok), "ens_proved")
    assert_ok(run_krait("check", src_ok, "--solver", "cvc5"), "ens_proved cvc5")

    # K0320: an ensures clause the solver cannot prove is rejected.
    src_k0320 = write_file(
        tmp / "ens_unproved.kr",
        "fn inc(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 100 }\n"
        "    ensures { x > 100 }\n"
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


def test_smt_mul_div_mod_contracts(tmp: pathlib.Path) -> None:
    ident = write_file(
        tmp / "ident.kr",
        "fn ident(k: i32) -> i32\n"
        "    requires { k >= 0 }\n"
        "    ensures { result == k }\n"
        "{ k }\n"
        "fn main() -> i32 { ident(4) }\n",
    )
    assert_ok(run_krait("check", ident), "ident")

    aligned = write_file(
        tmp / "aligned.kr",
        "fn aligned(k: i32) -> i32\n"
        "    requires { k >= 0 && k % 32 == 0 }\n"
        "    ensures { result % 32 == 0 }\n"
        "{ k }\n"
        "fn main() -> i32 { aligned(64) }\n",
    )
    assert_ok(run_krait("check", aligned), "aligned")
    assert_ok(run_krait("check", aligned, "--solver", "cvc5"), "aligned cvc5")

    twice = write_file(
        tmp / "twice.kr",
        "fn twice(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 10 }\n"
        "    ensures { result == x * 2 }\n"
        "{ x * 2 }\n"
        "fn main() -> i32 { twice(3) }\n",
    )
    assert_ok(run_krait("check", twice), "twice")

    prod = write_file(
        tmp / "prod.kr",
        "fn prod(x: i32, y: i32) -> i32\n"
        "    requires { x >= 0 && y >= 0 && x < 10 && y < 10 }\n"
        "    ensures { result == x * y }\n"
        "{ x * y }\n"
        "fn main() -> i32 { prod(3, 4) }\n",
    )
    assert_ok(run_krait("check", prod), "prod")

    half = write_file(
        tmp / "half.kr",
        "fn half(x: i32) -> i32\n"
        "    requires { x >= 0 && x < 20 && x % 2 == 0 }\n"
        "    ensures { result * 2 == x }\n"
        "{ x / 2 }\n"
        "fn main() -> i32 { half(8) }\n",
    )
    assert_ok(run_krait("check", half), "half")

    bad = write_file(
        tmp / "bad_mod.kr",
        "fn aligned(k: i32) -> i32\n"
        "    requires { k >= 0 }\n"
        "    ensures { result % 32 == 0 }\n"
        "{ k }\n"
        "fn main() -> i32 { aligned(64) }\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode == 0 or "K0320" not in rejected.stderr:
        raise AssertionError(f"expected K0320 for an unaligned remainder, got: {rejected.stderr}")


def test_smt_forall_contracts(tmp: pathlib.Path) -> None:
    bounded = write_file(
        tmp / "forall.kr",
        "fn allpos(n: i32) -> i32\n"
        "    requires { n >= 0 && n < 4 }\n"
        "    ensures { forall i in 0..4 { i >= 0 } }\n"
        "{ n }\n"
        "fn main() -> i32 { allpos(1) }\n",
    )
    assert_ok(run_krait("check", bounded), "forall")
    assert_ok(run_krait("check", bounded, "--solver", "cvc5"), "forall cvc5")

    named = write_file(
        tmp / "forall_n.kr",
        "fn below(n: i32) -> i32\n"
        "    requires { n >= 1 && n < 8 }\n"
        "    ensures { forall i in 0..n { i < n } }\n"
        "{ n }\n"
        "fn main() -> i32 { below(3) }\n",
    )
    assert_ok(run_krait("check", named), "forall n")

    pair = write_file(
        tmp / "forall_pair.kr",
        "fn grid(n: i32) -> i32\n"
        "    requires { n >= 1 && n < 4 }\n"
        "    ensures { forall i in 0..n, j in 0..2 { i < n && j < 2 } }\n"
        "{ n }\n"
        "fn main() -> i32 { grid(2) }\n",
    )
    assert_ok(run_krait("check", pair), "forall pair")

    bad = write_file(
        tmp / "forall_bad.kr",
        "fn allpos(n: i32) -> i32\n"
        "    requires { n >= 0 }\n"
        "    ensures { forall i in 0..4 { i > 0 } }\n"
        "{ n }\n"
        "fn main() -> i32 { allpos(1) }\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode == 0 or "K0320" not in rejected.stderr:
        raise AssertionError(f"expected K0320 for a false forall, got: {rejected.stderr}")


def test_smt_array_contracts(tmp: pathlib.Path) -> None:
    first = write_file(
        tmp / "arr_first.kr",
        "fn first(xs: &[i32; 4]) -> i32\n"
        "    ensures { result == xs[0] }\n"
        "{ xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 4] = [7, 2, 3, 4];\n"
        "    first(&a)\n"
        "}\n",
    )
    assert_ok(run_krait("check", first), "array first")
    assert_ok(run_krait("check", first, "--solver", "cvc5"), "array first cvc5")

    kept = write_file(
        tmp / "arr_kept.kr",
        "fn kept(xs: &[i32; 4]) -> i32\n"
        "    requires { xs[0] >= 0 }\n"
        "    ensures { xs[0] >= 0 }\n"
        "{ xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 4] = [7, 2, 3, 4];\n"
        "    kept(&a)\n"
        "}\n",
    )
    assert_ok(run_krait("check", kept), "array requires")

    same = write_file(
        tmp / "arr_forall.kr",
        "fn same(xs: &[i32; 4]) -> i32\n"
        "    ensures { forall i in 0..4 { xs[i] == xs[i] } }\n"
        "{ 0 }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 4] = [7, 2, 3, 4];\n"
        "    same(&a)\n"
        "}\n",
    )
    assert_ok(run_krait("check", same), "array forall")

    shifted = write_file(
        tmp / "arr_shift.kr",
        "fn third(xs: &[i32; 4]) -> i32\n"
        "    ensures { result == xs[1 + 1] }\n"
        "{ xs[2] }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 4] = [7, 2, 3, 4];\n"
        "    third(&a)\n"
        "}\n",
    )
    assert_ok(run_krait("check", shifted), "array index expr")

    bad = write_file(
        tmp / "arr_bad.kr",
        "fn first(xs: &[i32; 4]) -> i32\n"
        "    ensures { xs[0] == xs[1] }\n"
        "{ xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 4] = [7, 2, 3, 4];\n"
        "    first(&a)\n"
        "}\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode == 0 or "K0320" not in rejected.stderr:
        raise AssertionError(f"expected K0320 for unequal array elements, got: {rejected.stderr}")


def test_smt_float_contracts(tmp: pathlib.Path) -> None:
    pos = write_file(
        tmp / "flt_pos.kr",
        "fn pos(x: f32) -> f32\n"
        "    requires { x > 0.0 }\n"
        "    ensures { x > 0.0 }\n"
        "{ x }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_ok(run_krait("check", pos), "float pos")
    assert_ok(run_krait("check", pos, "--solver", "cvc5"), "float pos cvc5")

    kept = write_file(
        tmp / "flt_kept.kr",
        "fn kept(x: f32) -> f32\n"
        "    requires { x.is_finite() && x >= 0.0 }\n"
        "    ensures { result >= 0.0 && result.is_finite() }\n"
        "{ x }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_ok(run_krait("check", kept), "float kept")

    wide = write_file(
        tmp / "flt_f64.kr",
        "fn wide(x: f64) -> f64\n"
        "    requires { x > 1.0 }\n"
        "    ensures { result > 1.0 }\n"
        "{ x }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_ok(run_krait("check", wide), "float f64")

    scaled = write_file(
        tmp / "flt_scale.kr",
        "fn scaled(x: f32) -> f32\n"
        "    requires { x.is_finite() && x > 0.0 && x < 10.0 }\n"
        "    ensures { result > 0.0 }\n"
        "{ x * 2.0 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_ok(run_krait("check", scaled), "float scale")

    bad = write_file(
        tmp / "flt_bad.kr",
        "fn pos(x: f32) -> f32\n"
        "    requires { x > 0.0 }\n"
        "    ensures { x > 1.0 }\n"
        "{ x }\n"
        "fn main() -> i32 { 0 }\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode == 0 or "K0320" not in rejected.stderr:
        raise AssertionError(f"expected K0320 for a weak float requires, got: {rejected.stderr}")


def test_smt_counted_while_contracts(tmp: pathlib.Path) -> None:
    counted = write_file(
        tmp / "loop_count.kr",
        "fn count() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 10 {\n"
        "        i = i + 1;\n"
        "    }\n"
        "    i\n"
        "}\n"
        "fn main() -> i32 { count() }\n",
    )
    assert_ok(run_krait("check", counted), "counted while")
    assert_ok(run_krait("check", counted, "--solver", "cvc5"), "counted while cvc5")

    skipped = write_file(
        tmp / "loop_skip.kr",
        "fn count() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut i: i32 = 10;\n"
        "    while i < 10 {\n"
        "        i = i + 1;\n"
        "    }\n"
        "    i\n"
        "}\n"
        "fn main() -> i32 { count() }\n",
    )
    assert_ok(run_krait("check", skipped), "counted while skipped")

    bad = write_file(
        tmp / "loop_bad.kr",
        "fn count() -> i32\n"
        "    ensures { result == 9 }\n"
        "{\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 10 {\n"
        "        i = i + 1;\n"
        "    }\n"
        "    i\n"
        "}\n"
        "fn main() -> i32 { count() }\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode == 0 or "K0320" not in rejected.stderr:
        raise AssertionError(f"expected K0320 for a false loop ensures, got: {rejected.stderr}")

    step = write_file(
        tmp / "loop_step.kr",
        "fn count() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 10 {\n"
        "        i = i + 2;\n"
        "    }\n"
        "    i\n"
        "}\n"
        "fn main() -> i32 { count() }\n",
    )
    stepped = run_krait("check", step)
    if stepped.returncode == 0 or "K0320" not in stepped.stderr:
        raise AssertionError(f"expected K0320 for a non-unit loop step, got: {stepped.stderr}")


def test_smt_counted_for_contracts(tmp: pathlib.Path) -> None:
    counted = write_file(
        tmp / "for_count.kr",
        "fn count() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut s: i32 = 0;\n"
        "    for i in 0..10 {\n"
        "        s = i + 1;\n"
        "    }\n"
        "    s\n"
        "}\n"
        "fn main() -> i32 { count() }\n",
    )
    assert_ok(run_krait("check", counted), "counted for")
    assert_ok(run_krait("check", counted, "--solver", "cvc5"), "counted for cvc5")

    named = write_file(
        tmp / "for_named.kr",
        "fn count(n: i32) -> i32\n"
        "    requires { n >= 0 && n <= 10 }\n"
        "    ensures { result == n }\n"
        "{\n"
        "    let mut s: i32 = 0;\n"
        "    for i in 0..n {\n"
        "        s = i + 1;\n"
        "    }\n"
        "    s\n"
        "}\n"
        "fn main() -> i32 { count(3) }\n",
    )
    assert_ok(run_krait("check", named), "counted for bound")

    bad = write_file(
        tmp / "for_bad.kr",
        "fn count() -> i32\n"
        "    ensures { result == 9 }\n"
        "{\n"
        "    let mut s: i32 = 0;\n"
        "    for i in 0..10 {\n"
        "        s = i + 1;\n"
        "    }\n"
        "    s\n"
        "}\n"
        "fn main() -> i32 { count() }\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode == 0 or "K0320" not in rejected.stderr:
        raise AssertionError(f"expected K0320 for a false for ensures, got: {rejected.stderr}")

    step = write_file(
        tmp / "for_step.kr",
        "fn count() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut s: i32 = 0;\n"
        "    for i in 0..10 {\n"
        "        s = i + 2;\n"
        "    }\n"
        "    s\n"
        "}\n"
        "fn main() -> i32 { count() }\n",
    )
    stepped = run_krait("check", step)
    if stepped.returncode == 0 or "K0320" not in stepped.stderr:
        raise AssertionError(f"expected K0320 for a non-unit for step, got: {stepped.stderr}")


def test_smt_annotated_while_contracts(tmp: pathlib.Path) -> None:
    annotated = write_file(
        tmp / "loop_inv.kr",
        "fn sum() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut s: i32 = 0;\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 10\n"
        "        invariant { s == i && i >= 0 && i <= 10 }\n"
        "    {\n"
        "        s = s + 1;\n"
        "        i = i + 1;\n"
        "    }\n"
        "    s\n"
        "}\n"
        "fn main() -> i32 { sum() }\n",
    )
    assert_ok(run_krait("check", annotated), "annotated while")
    assert_ok(run_krait("check", annotated, "--solver", "cvc5"), "annotated while cvc5")

    missing = write_file(
        tmp / "loop_inv_missing.kr",
        "fn sum() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut s: i32 = 0;\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 10 {\n"
        "        s = s + 1;\n"
        "        i = i + 1;\n"
        "    }\n"
        "    s\n"
        "}\n"
        "fn main() -> i32 { sum() }\n",
    )
    absent = run_krait("check", missing)
    if absent.returncode == 0 or "K0320" not in absent.stderr:
        raise AssertionError(f"expected K0320 without an invariant, got: {absent.stderr}")

    bad = write_file(
        tmp / "loop_inv_bad.kr",
        "fn sum() -> i32\n"
        "    ensures { result == 10 }\n"
        "{\n"
        "    let mut s: i32 = 0;\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 10\n"
        "        invariant { s == 0 && i >= 0 && i <= 10 }\n"
        "    {\n"
        "        s = s + 1;\n"
        "        i = i + 1;\n"
        "    }\n"
        "    s\n"
        "}\n"
        "fn main() -> i32 { sum() }\n",
    )
    rejected = run_krait("check", bad)
    if rejected.returncode == 0 or "K0320" not in rejected.stderr:
        raise AssertionError(f"expected K0320 for a false invariant, got: {rejected.stderr}")


def test_smt_proof_cache(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "cache_ok.kr",
        "fn id(x: i32) -> i32\n"
        "    requires { x >= 0 }\n"
        "    ensures { result == x }\n"
        "{\n"
        "    x\n"
        "}\n"
        "fn main() -> i32 { id(1) }\n",
    )
    cache = tmp / "proof-cache"
    assert_ok(run_krait("check", src, "--cache-dir", str(cache)), "cache fill")
    entries = list(cache.glob("z3-*"))
    if len(entries) != 1:
        raise AssertionError(f"expected one z3 cache entry, got: {entries}")

    tools = tmp / "hash-only"
    tools.mkdir()
    sha = pathlib.Path("/usr/bin/sha256sum")
    if not sha.exists():
        sha = pathlib.Path("/usr/bin/shasum")
    (tools / sha.name).symlink_to(sha)
    env = os.environ.copy()
    env["PATH"] = str(tools)

    hit = subprocess.run(
        [KRAIT, "check", src, "--cache-dir", str(cache)],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert_ok(hit, "cache hit without solver")

    miss = subprocess.run(
        [KRAIT, "check", src, "--cache-dir", str(tmp / "empty-cache")],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if miss.returncode == 0 or "K0320" not in miss.stderr:
        raise AssertionError(f"expected K0320 on a cache miss without a solver, got: {miss.stderr}")

    changed = write_file(
        tmp / "cache_changed.kr",
        "fn id(x: i32) -> i32\n"
        "    requires { x >= 0 }\n"
        "    ensures { result == x + 1 }\n"
        "{\n"
        "    x\n"
        "}\n"
        "fn main() -> i32 { id(1) }\n",
    )
    stale = subprocess.run(
        [KRAIT, "check", changed, "--cache-dir", str(cache)],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if stale.returncode == 0 or "K0320" not in stale.stderr:
        raise AssertionError(f"expected K0320 after the contract changed, got: {stale.stderr}")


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


