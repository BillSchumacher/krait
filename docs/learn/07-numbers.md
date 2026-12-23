# Numbers

**Goal.** Use `f32` and `bf16`, and opt in to a NaN-free proof.

Krait has integer types and floating types used by the examples in this repository: `f32`, `f64`, and `bf16`. NaN is allowed by default. A function marked `#[forbid_nan]` must prove that its float operations stay NaN-free.

## A finite scale

**File.** [`examples/learn/scale.kr`](../../examples/learn/scale.kr)

```kr
#[forbid_nan]
pub fn scale_f32(x: f32, s: f32) -> f32
    requires { x.is_finite() && s.is_finite() }
{
    x * s
}

fn main() -> i32 {
    let y: f32 = scale_f32(1.5, 2.0);
    if y == 3.0 { 0 } else { 1 }
}
```

`x.is_finite()` is true when `x` is neither NaN nor infinite. The product of two finite values can still overflow to infinity, and the current checker accepts this proved example as written in [`examples/forbid_nan_scale.kr`](../../examples/forbid_nan_scale.kr).

```bash
krait check examples/learn/scale.kr
krait test examples/learn/scale.kr
```

## A missing NaN proof

**File.** [`examples/learn/nan.kr`](../../examples/learn/nan.kr)

```kr
#[forbid_nan]
fn mul(x: f32, y: f32) -> f32 {
    x * y
}

fn main() -> i32 {
    0
}
```

```bash
krait check examples/learn/nan.kr
```

The compiler reports `K0304`. Add `requires { x.is_finite() && y.is_finite() }`, or drop `#[forbid_nan]` when NaN is an allowed result.

## Widen a bf16 value

**File.** [`examples/learn/bf16.kr`](../../examples/learn/bf16.kr)

```kr
fn widen(x: bf16) -> f32 {
    x.to::<f32>()
}

fn main() -> i32 {
    let x: bf16 = 1.5;
    if widen(x) == 1.5 { 0 } else { 1 }
}
```

`to::<f32>()` converts a `bf16` value to `f32`. [`examples/dot_bf16.kr`](../../examples/dot_bf16.kr) uses that conversion in a proved dot product. [`examples/matmul_bf16.kr`](../../examples/matmul_bf16.kr) multiplies `bf16` tensors and writes an `f32` result.

## Casts

`(5 % 2) as u8` converts a value that fits in `u8`. A cast that the checker cannot show fits is rejected.

## Practice

Write `twice` that takes a finite `f32` and returns `x + x` under `#[forbid_nan]`. Check it, then run a `main` that expects `twice(1.5) == 3.0`.

Next: [Diagnostics](08-diagnostics.md).
