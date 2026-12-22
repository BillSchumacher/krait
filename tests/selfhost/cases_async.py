"""Async parameter and result tests that no longer fit in cases_deferred.py.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import pathlib

from harness import (
    assert_err_contains,
    assert_ok,
    build_and_run,
    build_simd_and_run,
    build_tensor_and_run,
    run_krait,
    write_file,
)


def test_async_mapped_slice_params_and_results(tmp: pathlib.Path) -> None:
    mapped = tmp / "async_slice.bin"
    mapped.write_bytes(b"hello-map")
    src = write_file(
        tmp / "async_mapped.kr",
        "async fn echo(s: MappedSlice) -> MappedSlice { s }\n"
        "async fn seal(s: MappedSlice) -> SealedSlice { slice_seal(s) }\n"
        "async fn first(s: SealedSlice) -> i32 { s[0] }\n"
        "fn main() -> i32 {\n"
        f"    let path: str = \"{mapped}\";\n"
        "    if map_open(path) == 0 { return 1; }\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    let echoed: Future = echo(slice);\n"
        "    let got: MappedSlice = block_on(pin(echoed));\n"
        "    if slice_try_u8(got, 0) != 104 { return 2; }\n"
        "    let sealed_fut: Future = seal(got);\n"
        "    let sealed: SealedSlice = block_on(pin(sealed_fut));\n"
        "    if sealed[0] != 104 { return 3; }\n"
        "    let first_fut: Future = first(sealed);\n"
        "    if block_on(pin(first_fut)) != 104 { return 4; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_mapped", src, extra=["--unproved"])


def test_async_ref_params(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_ref.kr",
        "struct Point { x: i32 }\n"
        "async fn px(p: &Point) -> i32 { p.x }\n"
        "async fn bump(p: &mut Point) -> i32 { p.x = p.x + 1; p.x }\n"
        "async fn blen(b: &Buf) -> i32 { buf_len(b) as i32 }\n"
        "fn main() -> i32 {\n"
        "    let p: Point = Point { x: 4 };\n"
        "    let seen: Future = px(&p);\n"
        "    if block_on(pin(seen)) != 4 { return 1; }\n"
        "    let mut q: Point = Point { x: 1 };\n"
        "    let bumped: Future = bump(&mut q);\n"
        "    if block_on(pin(bumped)) != 2 { return 2; }\n"
        "    let mut b: Buf = buf_new();\n"
        "    buf_push(&mut b, 7);\n"
        "    let sized: Future = blen(&b);\n"
        "    if block_on(pin(sized)) != 1 { return 3; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_ref", src, extra=["--unproved"])

    held = write_file(
        tmp / "async_ref_hold.kr",
        "struct Point { x: i32 }\n"
        "async fn bump(p: &mut Point) -> i32 { p.x = p.x + 1; p.x }\n"
        "fn main() -> i32 {\n"
        "    let mut q: Point = Point { x: 1 };\n"
        "    let fut: Future = bump(&mut q);\n"
        "    q.x = 8;\n"
        "    block_on(pin(fut))\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", held, "--unproved"), "K0403")

    ret = write_file(
        tmp / "async_ref_ret.kr",
        "struct Point { x: i32 }\n"
        "async fn id(p: &i32) -> &i32 { p }\n"
        "async fn point(p: &Point) -> &Point { p }\n"
        "async fn slot(p: &mut Point) -> &mut Point { p }\n"
        "fn main() -> i32 {\n"
        "    let x: i32 = 4;\n"
        "    let seen: Future = id(&x);\n"
        "    let got: &i32 = block_on(pin(seen));\n"
        "    if got != &x { return 1; }\n"
        "    let p: Point = Point { x: 5 };\n"
        "    let pref: Future = point(&p);\n"
        "    let viewed: &Point = block_on(pin(pref));\n"
        "    if viewed.x != 5 { return 2; }\n"
        "    let mut q: Point = Point { x: 1 };\n"
        "    let mref: Future = slot(&mut q);\n"
        "    let slot_ref: &mut Point = block_on(pin(mref));\n"
        "    slot_ref.x = 9;\n"
        "    if q.x != 9 { return 3; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_ref_ret", ret, extra=["--unproved"])


def test_async_array_ref_params(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_array_ref.kr",
        "async fn first(xs: &[i32; 2]) -> i32 { xs[0] }\n"
        "async fn bump(xs: &mut [i32; 2]) -> i32 { xs[0] = 9; xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let xs: [i32; 2] = [4, 5];\n"
        "    let seen: Future = first(&xs);\n"
        "    if block_on(pin(seen)) != 4 { return 1; }\n"
        "    let mut ys: [i32; 2] = [1, 2];\n"
        "    let bumped: Future = bump(&mut ys);\n"
        "    if block_on(pin(bumped)) != 9 { return 2; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_array_ref", src, extra=["--unproved"])

    held = write_file(
        tmp / "async_array_ref_hold.kr",
        "async fn bump(xs: &mut [i32; 2]) -> i32 { xs[0] = 9; xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let mut ys: [i32; 2] = [1, 2];\n"
        "    let fut: Future = bump(&mut ys);\n"
        "    ys[0] = 8;\n"
        "    block_on(pin(fut))\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", held, "--unproved"), "K0403")

    ret = write_file(
        tmp / "async_array_ref_ret.kr",
        "async fn id(xs: &[i32; 2]) -> &[i32; 2] { xs }\n"
        "async fn slot(xs: &mut [i32; 2]) -> &mut [i32; 2] { xs }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = id(&a);\n"
        "    let got: &[i32; 2] = block_on(pin(fut));\n"
        "    if got[0] != 3 { return 1; }\n"
        "    let mut b: [i32; 2] = [3, 4];\n"
        "    let mfut: Future = slot(&mut b);\n"
        "    let slot_ref: &mut [i32; 2] = block_on(pin(mfut));\n"
        "    slot_ref[0] = 9;\n"
        "    if b[0] != 9 { return 2; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_array_ref_ret", ret, extra=["--unproved"])



def test_async_simd_ref_params(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_simd_ref.kr",
        "extern \"C\" {\n"
        "    fn seed_simd() -> Simd<i32, 4>\n"
        "    fn simd_lane0(v: Simd<i32, 4>) -> i32\n"
        "}\n"
        "async fn widen(v: &Simd<i32, 4>) -> Simd<f32, 4> { v.cast::<f32>() }\n"
        "fn main() -> i32 {\n"
        "    let v: Simd<i32, 4> = seed_simd();\n"
        "    let fut: Future = widen(&v);\n"
        "    let out: Simd<f32, 4> = block_on(pin(fut));\n"
        "    let back: Simd<i32, 4> = out.cast::<i32>();\n"
        "    if simd_lane0(back) == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    build_simd_and_run(tmp, "async_simd_ref", src)

    ret = write_file(
        tmp / "async_simd_ref_ret.kr",
        "extern \"C\" {\n"
        "    fn seed_simd() -> Simd<i32, 4>\n"
        "    fn simd_lane0(v: Simd<i32, 4>) -> i32\n"
        "}\n"
        "async fn id(v: &Simd<i32, 4>) -> &Simd<i32, 4> { v }\n"
        "fn main() -> i32 {\n"
        "    let v: Simd<i32, 4> = seed_simd();\n"
        "    let fut: Future = id(&v);\n"
        "    let got: &Simd<i32, 4> = block_on(pin(fut));\n"
        "    let back: Simd<i32, 4> = got.cast::<i32>();\n"
        "    if simd_lane0(back) == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    build_simd_and_run(tmp, "async_simd_ref_ret", ret)



def test_async_tensor_ref_params(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_tensor_ref.kr",
        "extern \"C\" {\n"
        "    fn seed_tensor() -> &Tensor<i32, [2]>\n"
        "    fn seed_tensor_mut() -> &mut Tensor<i32, [2]>\n"
        "}\n"
        "async fn first(t: &Tensor<i32, [2]>) -> i32 { t[0] }\n"
        "async fn bump(t: &mut Tensor<i32, [2]>) -> i32 { t[0] = 9; t[0] }\n"
        "fn main() -> i32 {\n"
        "    let t: &Tensor<i32, [2]> = seed_tensor();\n"
        "    let fut: Future = first(t);\n"
        "    if block_on(pin(fut)) != 7 { return 1; }\n"
        "    let m: &mut Tensor<i32, [2]> = seed_tensor_mut();\n"
        "    let bumped: Future = bump(m);\n"
        "    if block_on(pin(bumped)) == 9 { 0 } else { 2 }\n"
        "}\n",
    )
    build_tensor_and_run(tmp, "async_tensor_ref", src)

    held = write_file(
        tmp / "async_tensor_ref_hold.kr",
        "extern \"C\" { fn seed_tensor_mut() -> &mut Tensor<i32, [2]> }\n"
        "async fn bump(t: &mut Tensor<i32, [2]>) -> i32 { t[0] = 9; t[0] }\n"
        "fn main() -> i32 {\n"
        "    let t: &mut Tensor<i32, [2]> = seed_tensor_mut();\n"
        "    let fut: Future = bump(t);\n"
        "    t[0] = 8;\n"
        "    block_on(pin(fut))\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", held, "--unproved"), "K0403")

    dev = write_file(
        tmp / "async_dev_tensor_ref.kr",
        "async fn tag(t: &DeviceTensor<f32, [4], cuda>) -> i32 { 0 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_ok(run_krait("check", dev, "--unproved"), "async device tensor ref")

    ret = write_file(
        tmp / "async_tensor_ref_ret.kr",
        "extern \"C\" {\n"
        "    fn seed_tensor() -> &Tensor<i32, [2]>\n"
        "    fn seed_tensor_mut() -> &mut Tensor<i32, [2]>\n"
        "}\n"
        "async fn id(t: &Tensor<i32, [2]>) -> &Tensor<i32, [2]> { t }\n"
        "async fn slot(t: &mut Tensor<i32, [2]>) -> &mut Tensor<i32, [2]> { t }\n"
        "fn main() -> i32 {\n"
        "    let t: &Tensor<i32, [2]> = seed_tensor();\n"
        "    let fut: Future = id(t);\n"
        "    let got: &Tensor<i32, [2]> = block_on(pin(fut));\n"
        "    if got[0] != 7 { return 1; }\n"
        "    let m: &mut Tensor<i32, [2]> = seed_tensor_mut();\n"
        "    let mfut: Future = slot(m);\n"
        "    let slot_ref: &mut Tensor<i32, [2]> = block_on(pin(mfut));\n"
        "    slot_ref[0] = 9;\n"
        "    if m[0] != 9 { return 2; }\n"
        "    0\n"
        "}\n",
    )
    build_tensor_and_run(tmp, "async_tensor_ref_ret", ret)

    dev_ret = write_file(
        tmp / "async_tensor_ref_dev_ret.kr",
        "async fn id(t: &DeviceTensor<f32, [4], cuda>) -> &DeviceTensor<f32, [4], cuda> { t }\n"
        "async fn slot(t: &mut DeviceTensor<f32, [4], cuda>) -> &mut DeviceTensor<f32, [4], cuda> { t }\n"
        "fn main(t: &DeviceTensor<f32, [4], cuda>, m: &mut DeviceTensor<f32, [4], cuda>) -> i32 {\n"
        "    let fut: Future = id(t);\n"
        "    let got: &DeviceTensor<f32, [4], cuda> = block_on(pin(fut));\n"
        "    let mfut: Future = slot(m);\n"
        "    let slot_ref: &mut DeviceTensor<f32, [4], cuda> = block_on(pin(mfut));\n"
        "    0\n"
        "}\n",
    )
    assert_ok(run_krait("check", dev_ret, "--unproved"), "async device tensor ref result")

    dev_mismatch = write_file(
        tmp / "async_tensor_ref_dev_mismatch.kr",
        "async fn id(t: &DeviceTensor<f32, [4], cuda>) -> &DeviceTensor<f32, [4], cuda> { t }\n"
        "fn main(t: &DeviceTensor<f32, [4], cuda>) -> i32 {\n"
        "    let fut: Future = id(t);\n"
        "    let got: &DeviceTensor<f32, [4], metal> = block_on(pin(fut));\n"
        "    0\n"
        "}\n",
    )
    assert_err_contains(
        run_krait("check", dev_mismatch, "--unproved"),
        "K0201",
        "let type mismatch: &DeviceTensor vs &DeviceTensor",
    )

    ptr_arr = write_file(
        tmp / "async_tensor_ref_ptr_arr.kr",
        "async fn id(p: *mut [u8; 2]) -> *mut [u8; 2] { p }\n"
        "fn main() -> i32 {\n"
        "    let p: *mut [u8; 2] = 0 as *mut [u8; 2];\n"
        "    let fut: Future = id(p);\n"
        "    let got: *mut [u8; 2] = block_on(pin(fut));\n"
        "    if as_addr(got) == as_addr(p) { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_tensor_ref_ptr_arr", ptr_arr, extra=["--unproved"])


def test_async_tensor_params_and_results(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_tensor.kr",
        "extern \"C\" { fn seed_owned() -> Tensor<i32, [2]> }\n"
        "fn head(t: Tensor<i32, [2]>) -> i32 { t[0] }\n"
        "async fn first(t: Tensor<i32, [2]>) -> i32 { t[0] }\n"
        "async fn echo(t: Tensor<i32, [2]>) -> Tensor<i32, [2]> { t }\n"
        "fn main() -> i32 {\n"
        "    let t: Tensor<i32, [2]> = seed_owned();\n"
        "    if head(t) != 7 { return 1; }\n"
        "    let u: Tensor<i32, [2]> = seed_owned();\n"
        "    let fut: Future = first(u);\n"
        "    if block_on(pin(fut)) != 7 { return 2; }\n"
        "    let v: Tensor<i32, [2]> = seed_owned();\n"
        "    let echoed: Future = echo(v);\n"
        "    let got: Tensor<i32, [2]> = block_on(pin(echoed));\n"
        "    if got[0] != 7 { return 3; }\n"
        "    if got[1] != 8 { return 4; }\n"
        "    0\n"
        "}\n",
    )
    build_tensor_and_run(tmp, "async_tensor", src)

    moved = write_file(
        tmp / "async_tensor_moved.kr",
        "extern \"C\" { fn seed_owned() -> Tensor<i32, [2]> }\n"
        "async fn first(t: Tensor<i32, [2]>) -> i32 { t[0] }\n"
        "fn main() -> i32 {\n"
        "    let t: Tensor<i32, [2]> = seed_owned();\n"
        "    let fut: Future = first(t);\n"
        "    t[0]\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", moved, "--unproved"), "K0501")


def test_async_cg_array_params(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_cg_array.kr",
        "async fn first<const N: usize>(xs: [i32; N]) -> i32 { xs[0] }\n"
        "async fn head<const N: usize>(xs: &[i32; N]) -> i32 { xs[0] }\n"
        "async fn bump<const N: usize>(xs: &mut [i32; N]) -> i32 { xs[0] = 9; xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = first(a);\n"
        "    if block_on(pin(fut)) != 3 { return 1; }\n"
        "    let lit: Future = first([5, 6]);\n"
        "    if block_on(pin(lit)) != 5 { return 2; }\n"
        "    let href: Future = head(&a);\n"
        "    if block_on(pin(href)) != 3 { return 3; }\n"
        "    let mut b: [i32; 2] = [3, 4];\n"
        "    let bumped: Future = bump(&mut b);\n"
        "    if block_on(pin(bumped)) != 9 { return 4; }\n"
        "    if b[0] != 9 { return 5; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_cg_array", src, extra=["--unproved"])

    held = write_file(
        tmp / "async_cg_array_hold.kr",
        "async fn bump<const N: usize>(xs: &mut [i32; N]) -> i32 { xs[0] = 9; xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let mut a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = bump(&mut a);\n"
        "    a[0] = 8;\n"
        "    block_on(pin(fut))\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", held, "--unproved"), "K0403")


def test_async_cg_array_results(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_cg_array_ret.kr",
        "async fn id<const N: usize>(xs: [i32; N]) -> [i32; N] { xs }\n"
        "async fn head<const N: usize>(xs: &[i32; N]) -> &[i32; N] { xs }\n"
        "async fn slot<const N: usize>(xs: &mut [i32; N]) -> &mut [i32; N] { xs }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = id(a);\n"
        "    let got: [i32; 2] = block_on(pin(fut));\n"
        "    if got[0] != 3 { return 1; }\n"
        "    if got[1] != 4 { return 2; }\n"
        "    let lit: Future = id([5, 6]);\n"
        "    let lit_got: [i32; 2] = block_on(pin(lit));\n"
        "    if lit_got[0] != 5 { return 3; }\n"
        "    let href: Future = head(&a);\n"
        "    let seen: &[i32; 2] = block_on(pin(href));\n"
        "    if seen[1] != 4 { return 4; }\n"
        "    let mut b: [i32; 2] = [3, 4];\n"
        "    let mfut: Future = slot(&mut b);\n"
        "    let slot_ref: &mut [i32; 2] = block_on(pin(mfut));\n"
        "    slot_ref[0] = 9;\n"
        "    if b[0] != 9 { return 5; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_cg_array_ret", src, extra=["--unproved"])

    held = write_file(
        tmp / "async_cg_array_ret_hold.kr",
        "async fn slot<const N: usize>(xs: &mut [i32; N]) -> &mut [i32; N] { xs }\n"
        "fn main() -> i32 {\n"
        "    let mut a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = slot(&mut a);\n"
        "    a[0] = 8;\n"
        "    block_on(pin(fut))[0]\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", held, "--unproved"), "K0403")


def test_async_slice_ref_params(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_slice_ref.kr",
        "fn head(xs: &[i32]) -> i32 { xs[0] }\n"
        "fn head_again(xs: &[i32]) -> i32 { head(xs) }\n"
        "async fn first(xs: &[i32]) -> i32 { xs[0] }\n"
        "async fn bump(xs: &mut [i32]) -> i32 { xs[0] = 9; xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    let mut b: [i32; 2] = [3, 4];\n"
        "    if head_again(&a) != 3 { return 1; }\n"
        "    let fut: Future = first(&a);\n"
        "    if block_on(pin(fut)) != 3 { return 2; }\n"
        "    let bumped: Future = bump(&mut b);\n"
        "    if block_on(pin(bumped)) != 9 { return 3; }\n"
        "    if b[0] != 9 { return 4; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_slice_ref", src, extra=["--unproved"])

    held = write_file(
        tmp / "async_slice_ref_hold.kr",
        "async fn bump(xs: &mut [i32]) -> i32 { xs[0] = 9; xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let mut a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = bump(&mut a);\n"
        "    a[0] = 8;\n"
        "    block_on(pin(fut))\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", held, "--unproved"), "K0403")

    plain = write_file(
        tmp / "slice_ref_ret.kr",
        "fn id(xs: &[i32]) -> &[i32] { xs }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    let got: &[i32] = id(&a);\n"
        "    if got[0] != 3 { return 1; }\n"
        "    if got[1] != 4 { return 2; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "slice_ref_ret", plain, extra=["--unproved"])

    ret = write_file(
        tmp / "async_slice_ref_ret.kr",
        "async fn id(xs: &[i32]) -> &[i32] { xs }\n"
        "async fn slot(xs: &mut [i32]) -> &mut [i32] { xs }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = id(&a);\n"
        "    let got: &[i32] = block_on(pin(fut));\n"
        "    if got[0] != 3 { return 1; }\n"
        "    if got[1] != 4 { return 2; }\n"
        "    let mut b: [i32; 2] = [3, 4];\n"
        "    let mfut: Future = slot(&mut b);\n"
        "    let slot_ref: &mut [i32] = block_on(pin(mfut));\n"
        "    slot_ref[0] = 9;\n"
        "    if b[0] != 9 { return 3; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_slice_ref_ret", ret, extra=["--unproved"])


def test_async_byval_slices(tmp: pathlib.Path) -> None:
    plain = write_file(
        tmp / "slice_byval.kr",
        "fn first(xs: [i32]) -> i32 { xs[0] }\n"
        "fn again(xs: [i32]) -> i32 { first(xs) }\n"
        "fn id(xs: [i32]) -> [i32] { xs }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    if first(a) != 3 { return 1; }\n"
        "    if first(&a) != 3 { return 2; }\n"
        "    if again(a) != 3 { return 3; }\n"
        "    let xs: [i32] = a;\n"
        "    if xs[1] != 4 { return 4; }\n"
        "    let got: [i32] = id(a);\n"
        "    if got[0] != 3 { return 5; }\n"
        "    if got[1] != 4 { return 6; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "slice_byval", plain, extra=["--unproved"])

    src = write_file(
        tmp / "async_slice_byval.kr",
        "async fn first(xs: [i32]) -> i32 { xs[0] }\n"
        "async fn id(xs: [i32]) -> [i32] { xs }\n"
        "fn main() -> i32 {\n"
        "    let a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = first(a);\n"
        "    if block_on(pin(fut)) != 3 { return 1; }\n"
        "    let ref_fut: Future = first(&a);\n"
        "    if block_on(pin(ref_fut)) != 3 { return 2; }\n"
        "    let lit: Future = first([5, 6]);\n"
        "    if block_on(pin(lit)) != 5 { return 3; }\n"
        "    let id_fut: Future = id(a);\n"
        "    let got: [i32] = block_on(pin(id_fut));\n"
        "    if got[0] != 3 { return 4; }\n"
        "    if got[1] != 4 { return 5; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_slice_byval", src, extra=["--unproved"])

    held = write_file(
        tmp / "async_slice_byval_hold.kr",
        "async fn first(xs: [i32]) -> i32 { xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let mut a: [i32; 2] = [3, 4];\n"
        "    let fut: Future = first(a);\n"
        "    a[0] = 8;\n"
        "    block_on(pin(fut))\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", held, "--unproved"), "K0403")

    bad = write_file(
        tmp / "async_slice_byval_bad.kr",
        "async fn first(xs: [i32]) -> i32 { xs[0] }\n"
        "fn main() -> i32 {\n"
        "    let a: [u8; 2] = [3, 4];\n"
        "    let fut: Future = first(a);\n"
        "    block_on(pin(fut))\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", bad, "--unproved"), "K0201")


def test_async_raw_ptr_aggregates(tmp: pathlib.Path) -> None:
    plain = write_file(
        tmp / "slice_ptr.kr",
        "fn id(p: *const [u8]) -> *const [u8] { p }\n"
        "fn main() -> i32 {\n"
        "    let p: *const [u8] = 0 as *const [u8];\n"
        "    let got: *const [u8] = id(p);\n"
        "    if as_addr(got) == as_addr(p) { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "slice_ptr", plain, extra=["--unproved"])

    src = write_file(
        tmp / "async_raw_ptr_agg.kr",
        "async fn slice_id(p: *const [u8]) -> *const [u8] { p }\n"
        "async fn simd_id(p: *mut Simd<i32, 4>) -> *mut Simd<i32, 4> { p }\n"
        "async fn tensor_id(p: *const Tensor<i32, [2]>) -> *const Tensor<i32, [2]> { p }\n"
        "fn main() -> i32 {\n"
        "    let s: *const [u8] = 0 as *const [u8];\n"
        "    let sf: Future = slice_id(s);\n"
        "    let sg: *const [u8] = block_on(pin(sf));\n"
        "    if as_addr(sg) != as_addr(s) { return 1; }\n"
        "    let v: *mut Simd<i32, 4> = 0 as *mut Simd<i32, 4>;\n"
        "    let vf: Future = simd_id(v);\n"
        "    let vg: *mut Simd<i32, 4> = block_on(pin(vf));\n"
        "    if as_addr(vg) != as_addr(v) { return 2; }\n"
        "    let t: *const Tensor<i32, [2]> = 0 as *const Tensor<i32, [2]>;\n"
        "    let tf: Future = tensor_id(t);\n"
        "    let tg: *const Tensor<i32, [2]> = block_on(pin(tf));\n"
        "    if as_addr(tg) != as_addr(t) { return 3; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_raw_ptr_agg", src, extra=["--unproved"])

    bad = write_file(
        tmp / "async_raw_ptr_agg_bad.kr",
        "async fn id(p: *const [u8; 2]) -> *const [u8; 2] { p }\n"
        "fn main() -> i32 {\n"
        "    let p: *const [i32; 2] = 0 as *const [i32; 2];\n"
        "    let fut: Future = id(p);\n"
        "    block_on(pin(fut));\n"
        "    0\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", bad, "--unproved"), "K0201")



