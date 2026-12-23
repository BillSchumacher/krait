"""Restored self-host programs from the deleted Cargo integration tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import pathlib

from harness import build_and_run, write_file

RUN_CASES = [
    ('selfhost_array_abi-0', 'fn pair() -> [i32; 2] { [1, 2] }\nfn first(xs: [i32; 2]) -> i32 { xs[0] }\nfn bump(xs: [i32; 2]) -> i32 {\n    xs[0] = 9;\n    xs[0]\n}\nfn main() -> i32 {\n    let xs: [i32; 2] = pair();\n    let mut ys: [i32; 2] = [0, 0];\n    ys = [4, 5];\n    let a: i32 = first(xs);\n    let b: i32 = first([7, 8]);\n    let c: i32 = bump(xs);\n    if a == 1 && b == 7 && c == 9 && xs[0] == 1 && ys[0] == 4 && ys[1] == 5 { 0 } else { 1 }\n}'),
    ('selfhost_array_abi-1', 'fn pair() -> [i64; 2] { [1, 2] }\nfn first(xs: [i64; 2]) -> i64 { xs[0] }\nfn main() -> i32 {\n    let xs: [i64; 2] = pair();\n    let y: i64 = first([3, 4]);\n    if xs[1] == 2 && y == 3 { 0 } else { 1 }\n}'),
    ('selfhost_array_abi-2', 'fn pair() -> [i32; 2] { return [1, 2]; }\nfn copy(xs: [i32; 2]) -> [i32; 2] { xs }\nfn pick(flag: bool) -> [i32; 2] {\n    if flag { [3, 4] } else { [5, 6] }\n}\nenum Side { Left, Right }\nfn choose(s: Side) -> [i32; 2] {\n    match s {\n        Side::Left => [7, 8],\n        Side::Right => [9, 10],\n    }\n}\nfn main() -> i32 {\n    let a: [i32; 2] = pair();\n    let b: [i32; 2] = copy(a);\n    let mut c: [i32; 2] = [0, 0];\n    c = b;\n    let d: [i32; 2] = pick(true);\n    let e: [i32; 2] = choose(Side::Right);\n    if a[0] == 1 && b[1] == 2 && c[0] == 1 && d[0] == 3 && e[1] == 10 { 0 } else { 1 }\n}'),
    ('selfhost_array_abi-3', 'fn first(xs: &[i64; 2]) -> i64 { xs[0] }\nfn main() -> i32 {\n    let mut xs: [i64; 2] = [1, 2];\n    xs[0] = 7;\n    let y: i64 = first(&xs);\n    if y == 7 { 0 } else { 1 }\n}'),
    ('selfhost_array_fields-0', 'struct Bag { xs: [i32; 2] }\nfn take(b: Bag) -> i32 { b.xs[1] }\nfn main() -> i32 {\n    let mut b: Bag = Bag { xs: [1, 2] };\n    let ys: [i32; 2] = b.xs;\n    b.xs = [4, 5];\n    b.xs[0] = 7;\n    if take(b) == 5 && ys[0] == 1 && b.xs[0] == 7 && b.xs[1] == 5 { 0 } else { 1 }\n}'),
    ('selfhost_array_fields-1', 'fn row(xs: [[i32; 2]; 2]) -> [i32; 2] { xs[1] }\nfn main() -> i32 {\n    let mut xs: [[i32; 2]; 2] = [[1, 2], [3, 4]];\n    xs[1][0] = 9;\n    let got: [i32; 2] = row(xs);\n    if got[0] == 9 && got[1] == 4 && xs[0][1] == 2 { 0 } else { 1 }\n}'),
    ('selfhost_array_fields-2', 'fn first<const N: usize>(xs: [i32; N]) -> i32 { xs[0] }\nfn bump<const N: usize>(xs: [i32; N]) -> i32 {\n    xs[0] = 9;\n    xs[0]\n}\nfn at<const N: usize>(xs: [i32; N], i: usize) -> i32 requires { i < N } { xs[i] }\nfn main() -> i32 {\n    let xs: [i32; 2] = [4, 5];\n    let a: i32 = first(xs);\n    let b: i32 = bump(xs);\n    let c: i32 = at(xs, 1);\n    if a == 4 && b == 9 && c == 5 && xs[0] == 4 { 0 } else { 1 }\n}'),
    ('selfhost_array_ref-0', 'fn first(xs: &[i32; 1]) -> i32 { xs[0] }\nfn main() -> i32 {\n    let xs: &[i32; 1] = &[4];\n    if first(&[4]) == 4 && first(&([4])) == 4 && xs[0] == 4 && (&[4])[0] == 4 { 0 } else { 1 }\n}'),
    ('selfhost_array_ref-1', 'fn first_len(xs: &[Buf; 1]) -> i32 { buf_len(&xs[0]) as i32 }\nfn main() -> i32 { if first_len(&[buf_new()]) == 0 { 0 } else { 1 } }'),
    ('selfhost_array_ref-2', 'fn bump(xs: &mut [i32; 1]) -> i32 { xs[0] = 9; xs[0] }\nfn main() -> i32 { if bump(&mut [4]) == 9 { 0 } else { 1 } }'),
    ('selfhost_array_ref-3', 'fn pair() -> [i32; 1] { [4] }\nfn first(xs: &[i32; 1]) -> i32 { xs[0] }\nfn main() -> i32 {\n    if first(&pair()) == 4 && first(&(if true { [4] } else { [5] })) == 4 { 0 } else { 1 }\n}'),
    ('selfhost_array_ref-4', 'fn first(xs: &[i32; 2]) -> i32 { xs[1] }\nfn bump(xs: &mut [i32; 2]) { xs[0] = 9; }\nfn main() -> i32 {\n    let mut named: [i32; 2] = [1, 2];\n    let mut xss: [[i32; 2]; 1] = [[3, 4]];\n    named[0] = 7;\n    bump(&mut xss[0]);\n    if first(&named) == 2 && first(&xss[0]) == 4 && named[0] == 7 && xss[0][0] == 9 { 0 } else { 1 }\n}'),
    ('selfhost_array_ref-5', 'fn first<const N: usize>(xs: &[i32; N]) -> i32 { xs[0] }\nfn main() -> i32 { if first(&[4]) == 4 { 0 } else { 1 } }'),
    ('selfhost_block_nplusm-0', 'fn four() -> i32 { { let x: i32 = 4; x } }\nfn main() -> i32 {\n    let x: i32 = { 4 };\n    let z: i32 = { 1; 2 };\n    let y: i32 = { let w: i32 = x; w };\n    if four() == 4 && y == 4 && z == 2 && { let v: i32 = y; v } == 4 { 0 } else { 1 }\n}'),
    ('selfhost_block_nplusm-1', 'fn main() -> i32 {\n    let x: i32 = { let y: i32 = 3; y + 1 };\n    if x == 4 { 0 } else { 1 }\n}'),
    ('selfhost_block_nplusm-2', 'fn n<const N: usize, const M: usize>(xs: [i32; N+M]) -> i32 { 0 }\nfn r<const N: usize, const M: usize>(xs: &[i32; N+M]) -> i32 { 0 }\nfn t<const N: usize, const M: usize>(x: &Tensor<f32, [N+M]>) -> i32 { 0 }\nfn main() -> i32 {\n    let a: [i32; 3] = [1, 2, 3];\n    if n(a) == 0 && r(&a) == 0 { 0 } else { 1 }\n}'),
    ('selfhost_bounds-1', 'fn n(xs: &mut [i32; 4], i: usize) -> i32 requires { i < 4 } { xs[i] = 9; xs[i] }\nfn g<const N: usize>(xs: &mut [i32; N], i: usize) -> i32 requires { i < N } { xs[i] = 8; xs[i] }\nfn main() -> i32 {\n    let mut a: [i32; 4] = [1, 2, 3, 4];\n    let mut b: [i32; 2] = [1, 2];\n    if n(&mut a, 1) == 9 && a[1] == 9 && g(&mut b, 0) == 8 && b[0] == 8 { 0 } else { 1 }\n}'),
    ('selfhost_bounds-3', 'fn two(xs: &[i32; 4], i: usize, j: usize) -> i32 requires { i < 4 } requires { j < 4 } { xs[j] }\nfn swapped(xs: &[i32; 4], i: usize) -> i32 ensures { true } requires { i < 4 } { xs[i] }\nfn tight(xs: &[i32; 4], i: usize) -> i32 requires { i < 5 && i < 4 } { xs[i] }\nfn again(xs: &[i32; 4], i: usize) -> i32 requires { i < 8 } requires { i < 4 } { xs[i] }\nfn wrapped(xs: &[i32; 4], i: usize) -> i32 requires { forall k in 0..1 { i < 8 && i < 4 } } { xs[i] }\nfn main() -> i32 {\n    let a: [i32; 4] = [9, 8, 7, 6];\n    if two(&a, 0, 2) == 7 && swapped(&a, 1) == 8 && tight(&a, 1) == 8 && again(&a, 3) == 6 && wrapped(&a, 0) == 9 { 0 } else { 1 }\n}'),
    ('selfhost_buf_arrays-0', 'fn first_len(xs: [Buf; 2]) -> i32 { buf_len(&xs[0]) as i32 }\nfn main() -> i32 {\n    let mut xs: [Buf; 2] = [buf_new(), buf_new()];\n    buf_push(&mut xs[1], 3);\n    if buf_len(&xs[0]) == 0 && buf_len(&xs[1]) == 1 && first_len(xs) == 0 { 0 } else { 1 }\n}'),
    ('selfhost_buf_arrays-1', 'fn second_len(xs: &[Buf; 2]) -> i32 { buf_len(&xs[1]) as i32 }\nfn main() -> i32 {\n    let mut xs: [Buf; 2] = [buf_new(), buf_new()];\n    buf_push(&mut xs[1], 9);\n    if second_len(&xs) == 1 { 0 } else { 1 }\n}'),
    ('selfhost_buf_arrays-2', 'struct Bag { xs: [Buf; 2] }\nfn main() -> i32 {\n    let mut b: Bag = Bag { xs: [buf_new(), buf_new()] };\n    buf_push(&mut b.xs[1], 4);\n    if buf_len(&b.xs[0]) == 0 && buf_len(&b.xs[1]) == 1 { 0 } else { 1 }\n}'),
    ('selfhost_buf_cg-0', 'fn n<const N: usize>(xs: [Buf; N]) -> i32 { buf_len(&xs[0]) as i32 }\nfn main() -> i32 { if n([buf_new()]) == 0 { 0 } else { 1 } }'),
    ('selfhost_buf_cg-1', 'fn n<const N: usize>(xs: [Buf; N]) -> i32 { buf_len(&xs[0]) as i32 }\nfn main() -> i32 {\n    let a: i32 = n([buf_new()]);\n    let b: i32 = n([buf_new(), buf_new()]);\n    if a == 0 && b == 0 { 0 } else { 1 }\n}'),
    ('selfhost_buf_cg-2', 'fn id(x: i32) -> i32 { x }\nfn n<const N: usize>(xs: [i32; N], y: i32) -> i32 { y }\nfn m<const N: usize>(y: i32, xs: [i32; N]) -> i32 { y }\nfn main() -> i32 {\n    if n([4, 5], id(7)) == 7 && m(id(8), [1]) == 8 { 0 } else { 1 }\n}'),
    ('selfhost_cg_slices_forall-0', 'fn n<const N: usize>(xs: [i32; N+1]) -> i32 { 0 }\nfn r<const N: usize>(xs: &[i32; (N+1)]) -> i32 { 0 }\nfn t(x: &Tensor<f32, [2+1]>) -> i32 { 0 }\nfn main() -> i32 {\n    let a: [i32; 2] = [1, 2];\n    if n(a) == 0 && r(&a) == 0 { 0 } else { 1 }\n}'),
    ('selfhost_cg_slices_forall-1', 'fn n(xs: &[i32]) -> i32 { 0 }\nfn m(xs: &mut [i32]) -> i32 { 0 }\nfn main() -> i32 {\n    let mut a: [i32; 2] = [1, 2];\n    if n(&a) == 0 && m(&mut a) == 0 { 0 } else { 1 }\n}'),
    ('selfhost_cg_slices_forall-2', 'fn main() -> i32 {\n    let b: bool = forall i in 0..1, j in 0..1 { true };\n    if b && forall k in 0..1 { true } { 0 } else { 1 }\n}'),
    ('selfhost_enum_arrays-0', 'enum E { A, B }\nfn pick(xs: [E; 2]) -> E { xs[1] }\nfn bump(xs: [E; 2]) -> E {\n    xs[0] = E::B;\n    xs[0]\n}\nfn main() -> i32 {\n    let mut xs: [E; 2] = [E::A, E::B];\n    let a: E = pick(xs);\n    let b: E = bump(xs);\n    xs[0] = E::B;\n    let left: i32 = match a { E::B => 0, _ => 1 };\n    let copied: i32 = match b { E::B => 0, _ => 1 };\n    let stored: i32 = match xs[0] { E::B => 0, _ => 1 };\n    let kept: i32 = match xs[1] { E::A => 1, _ => 0 };\n    if left == 0 && copied == 0 && stored == 0 && kept == 0 { 0 } else { 1 }\n}'),
    ('selfhost_enum_arrays-1', 'enum E { A, B }\nfn second(xs: &[E; 2]) -> E { xs[1] }\nfn main() -> i32 {\n    let xs: [E; 2] = [E::A, E::B];\n    match second(&xs) {\n        E::B => 0,\n        _ => 1,\n    }\n}'),
    ('selfhost_enum_arrays-2', 'enum E { A, B }\nstruct Bag { xs: [E; 2] }\nfn main() -> i32 {\n    let b: Bag = Bag { xs: [E::A, E::B] };\n    match b.xs[1] {\n        E::B => 0,\n        _ => 1,\n    }\n}'),
    ('selfhost_gaps-1', 'fn main() -> i32 {\n    let mut x: i32 = 1;\n    let a: &i32 = &x;\n    let b: &i32 = &x;\n    0\n}'),
    ('selfhost_gaps-3', 'fn bump(x: &mut i32) { }\nfn main() -> i32 {\n    let mut x: i32 = 1;\n    bump(&mut x);\n    bump(&mut x);\n    0\n}'),
    ('selfhost_gaps-5', 'fn main() -> i32 {\n    let mut w: [i32; 2] = [1, 2];\n    w[0] = 7;\n    if w[0] == 7 { 0 } else { 1 }\n}'),
    ('selfhost_inline_mods-0', 'mod m {\n    fn helper() -> i32 { 0 }\n    fn zero() -> i32 { helper() }\n}\nmod n {\n    fn one() -> i32 { 1 }\n}\nuse m::zero;\nfn main() -> i32 {\n    if zero() != 0 { return 1; }\n    if n::one() != 1 { return 2; }\n    0\n}'),
    ('selfhost_inline_mods-1', 'mod m {\n    struct P { x: i32 }\n    fn zero() -> P { P { x: 0 } }\n}\nfn main() -> i32 { m::zero().x }'),
    ('selfhost_inline_mods-2', 'mod m {\n    enum E { A, B }\n    fn tag() -> E { E::B }\n}\nuse m::E;\nfn main() -> i32 {\n    match m::tag() {\n        E::B => 0,\n        _ => 1,\n    }\n}'),
    ('selfhost_num-0', 'fn main() -> i32 {\n    let mut acc: f32 = 0.0;\n    for i in 0..3 {\n        acc = acc + 1.5;\n    }\n    if acc == 4.5 { 0 } else { 1 }\n}'),
    ('selfhost_proved_refs-0', 'fn first<const N: usize>(xs: [i32; N]) -> i32 { xs[0] }\nfn first_ref<const N: usize>(xs: &[i32; N]) -> i32 { xs[0] }\nfn main() -> i32 {\n    let xs: [i32; 2] = [4, 5];\n    if first(xs) == 4 && first_ref(&xs) == 4 { 0 } else { 1 }\n}'),
    ('selfhost_proved_refs-2', 'fn at(xs: &[i32; 4], i: usize) -> i32 requires { forall k in 0..1 { i < 4 } } { xs[i] }\nfn main() -> i32 {\n    let xs: [i32; 4] = [1, 2, 3, 4];\n    if at(&xs, 2) == 3 { 0 } else { 1 }\n}'),
    ('selfhost_proved_refs-3', 'fn id(x: &i32) -> &i32 { x }\nfn main() -> i32 {\n    let x: i32 = 4;\n    let xs: [&i32; 1] = [&x];\n    let ys: [&i32; 1] = [id(xs[0])];\n    if ys[0] == xs[0] { 0 } else { 1 }\n}'),
    ('selfhost_proved_refs-4', 'fn main() -> i32 {\n    let mut x: i32 = 4;\n    let xs: [&mut i32; 1] = [&mut x];\n    let _ = xs;\n    0\n}'),
    ('selfhost_scalar-0', 'fn widen(x: i64) -> i64 { x }\nfn main() -> i32 {\n    let y: i64 = widen(7);\n    if y == 7 { 0 } else { 1 }\n}'),
    ('selfhost_scalar-1', 'fn main() -> i32 {\n    let x: bf16 = 1.0;\n    let y: f32 = x.to::<f32>();\n    if y == 1.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar-2', 'fn main() -> i32 {\n    let x: f16 = 1.0;\n    let y: f32 = x.to::<f32>();\n    if y == 1.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar-3', 'fn main() -> i32 {\n    let x: fp8_e4m3 = 1.0;\n    let y: f32 = x.to::<f32>();\n    if y == 1.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar-4', 'fn main() -> i32 {\n    let x: f32 = 1.0;\n    let y: f64 = x.to::<f64>();\n    if y == 1.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar-5', 'fn main() -> i32 {\n    let x: f64 = 1.5;\n    let y: f32 = x.to::<f32>();\n    if y == 1.5 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-0', 'fn first(xs: &[i64; 2]) -> i64 { xs[0] }\nfn main() -> i32 {\n    let mut xs: [i64; 2] = [1, 2];\n    xs[0] = 7;\n    let y: i64 = first(&xs);\n    if y == 7 && xs[1] == 2 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-1', 'fn main() -> i32 {\n    let xs: [f64; 2] = [1.0, 2.0];\n    if xs[0] == 1.0 && xs[1] == 2.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-2', 'fn main() -> i32 {\n    let xs: [u8; 2] = [1, 2];\n    if xs[0] == 1 && xs[1] == 2 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-3', 'fn main() -> i32 {\n    let xs: [bool; 2] = [true, false];\n    if xs[0] && xs[1] == false { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-4', 'fn main() -> i32 {\n    let xs: [f16; 2] = [1.0, 2.0];\n    let a: f32 = xs[0].to::<f32>();\n    let b: f32 = xs[1].to::<f32>();\n    if a == 1.0 && b == 2.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-5', 'fn main() -> i32 {\n    let mut xs: [bf16; 2] = [1.0, 0.0];\n    xs[1] = 2.0;\n    let a: f32 = xs[0].to::<f32>();\n    let b: f32 = xs[1].to::<f32>();\n    if a == 1.0 && b == 2.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-6', 'fn set(t: &mut Tensor<f64, [2]>, i: usize)\n    requires { i < 2 }\n{\n    t[i] = 1.5;\n}\nfn get(t: &Tensor<i64, [2]>, i: usize) -> i64\n    requires { i < 2 }\n{\n    t[i]\n}\nfn main() -> i32 { 0 }'),
    ('selfhost_scalar_arrays-8', 'fn main() -> i32 {\n    let x: i32 = 7;\n    let y: i64 = x.to::<i64>();\n    if y == 7 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-9', 'fn main() -> i32 {\n    let x: i32 = 3;\n    let y: f32 = x.to::<f32>();\n    if y == 3.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-10', 'fn main() -> i32 {\n    let x: f32 = 3.9;\n    let y: i32 = x.to::<i32>();\n    if y == 3 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-11', 'fn main() -> i32 {\n    let x: f32 = 1.0;\n    let y: f16 = x.to::<f16>();\n    let z: f32 = y.to::<f32>();\n    if z == 1.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-12', 'fn main() -> i32 {\n    let x: i64 = 16777217;\n    let y: f64 = x.to::<f64>();\n    if y == 16777217.0 { 0 } else { 1 }\n}'),
    ('selfhost_scalar_arrays-13', 'fn main() -> i32 {\n    let mut x: bf16 = 1.0;\n    x = 2.0;\n    let y: f32 = x.to::<f32>();\n    if y == 2.0 { 0 } else { 1 }\n}'),
    ('selfhost_str_eq-0', 'fn same(a: str, b: str) -> i32 { if a == b { 0 } else { 1 } }\nfn main() -> i32 {\n    let a: str = "a";\n    let b: str = "a";\n    if "a" == "a" && "a" != "b" && a == b && same("hello", "hello") == 0 { 0 } else { 1 }\n}'),
    ('selfhost_str_eq-1', 'fn main() -> i32 { if "" == "" && "hello" == "hello" && "ab" == "ab" && "hello" != "hell" { 0 } else { 1 } }'),
    ('selfhost_str_eq-2', 'fn main() -> i32 {\n    let mut b: Buf = buf_new();\n    buf_push(&mut b, 97);\n    let s: str = buf_str(&b);\n    let t: str = buf_str(&b);\n    if s == t { 1 } else { 0 }\n}'),
    ('selfhost_struct_str_arrays-0', 'struct P { x: i32 }\nfn first(xs: [P; 2]) -> i32 { xs[0].x }\nfn bump(xs: [P; 2]) -> i32 {\n    xs[0].x = 9;\n    xs[0].x\n}\nfn main() -> i32 {\n    let mut xs: [P; 2] = [P { x: 4 }, P { x: 5 }];\n    let p: P = xs[1];\n    let a: i32 = first(xs);\n    let b: i32 = bump(xs);\n    xs[0].x = 7;\n    if a == 4 && b == 9 && p.x == 5 && xs[0].x == 7 && xs[1].x == 5 { 0 } else { 1 }\n}'),
    ('selfhost_struct_str_arrays-1', 'struct P { x: i32 }\nfn first(xs: &[P; 2]) -> i32 { xs[0].x }\nfn main() -> i32 {\n    let xs: [P; 2] = [P { x: 4 }, P { x: 5 }];\n    if first(&xs) == 4 { 0 } else { 1 }\n}'),
    ('selfhost_struct_str_arrays-2', 'struct P { x: i32 }\nstruct Bag { xs: [P; 2] }\nfn main() -> i32 {\n    let b: Bag = Bag { xs: [P { x: 1 }, P { x: 2 }] };\n    if b.xs[1].x == 2 { 0 } else { 1 }\n}'),
    ('selfhost_struct_str_arrays-3', 'struct Bag { xs: [str; 2] }\nfn main() -> i32 {\n    let xs: [str; 2] = ["a", "bb"];\n    let b: Bag = Bag { xs: ["ok", "no"] };\n    if str_len(xs[1]) == 2 && str_len(b.xs[0]) == 2 { 0 } else { 1 }\n}'),
    ('selfhost_surface-0', 'enum Color { Red, Blue }\nfn tag(c: Color) -> i32 {\n    match c {\n        Color::Red => 1,\n        Color::Blue => 2,\n    }\n}\nfn wild(c: Color) -> i32 {\n    match c {\n        Color::Red => 1,\n        _ => 0,\n    }\n}\nfn main() -> i32 {\n    if tag(Color::Red) != 1 { return 1; }\n    if tag(Color::Blue) != 2 { return 2; }\n    if wild(Color::Red) != 1 { return 3; }\n    if wild(Color::Blue) != 0 { return 4; }\n    0\n}'),
    ('selfhost_surface-1', 'fn main() -> i32 {\n    let x: f64 = 1.5;\n    let y: f64 = x + 2.5;\n    if y == 4.0 { 0 } else { 1 }\n}'),
    ('selfhost_surface-2', 'extern "C" {\n    fn abs(n: i32) -> i32\n        requires { true }\n}\nfn main() -> i32 {\n    if abs(0 - 3) == 3 { 0 } else { 1 }\n}'),
    ('selfhost_unit-0', 'fn nop() -> () { print_i32(1); }\nfn main() -> i32 { nop(); 0 }'),
    ('selfhost_unit-1', 'fn nop() -> () { print_i32(1); }\nfn main() -> i32 {\n    let u: () = nop();\n    let v: () = u;\n    print_i32(2);\n    0\n}'),
    ('selfhost_unit-2', 'fn take(u: ()) -> i32 { print_i32(3); 0 }\nfn main() -> i32 { take(print_i32(1)) }'),
    ('selfhost_unit-3', 'fn main() -> () { print_i32(0); }'),
]


def _restored_test(name: str, src: str):
    def test(tmp: pathlib.Path) -> None:
        path = write_file(tmp / f"{name}.kr", src + "\n")
        build_and_run(tmp, name, path, extra=["--unproved"])

    test.__name__ = "test_restored_" + name.replace("-", "_")
    return test


for _name, _src in RUN_CASES:
    globals()[_restored_test(_name, _src).__name__] = _restored_test(_name, _src)
