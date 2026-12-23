# Values, functions, and branches

**Goal.** Bind values, write a function, and return a result from `if`.

**File.** [`examples/learn/values.kr`](../../examples/learn/values.kr)

```kr
fn max2(a: i32, b: i32) -> i32 {
    if a > b { a } else { b }
}

fn main() -> i32 {
    let mut n: i32 = 1;
    n = n + 1;
    let best: i32 = max2(n, 5);
    let ok: bool = best == 5 && true;
    if ok { 0 } else { 1 }
}
```

## What this program uses

- `let n: i32 = 1` binds an immutable `i32`.
- `let mut n: i32 = 1` binds a value you can assign later.
- `fn max2(a: i32, b: i32) -> i32` is a function. The last expression is the return value.
- `if a > b { a } else { b }` is an expression. Both arms have type `i32`.
- `bool` values are `true` and `false`. `&&` joins two conditions.
- `//` starts a line comment.

Integer types used in these lessons include `i32`, `i64`, `u8`, and `usize`. Array indexes use `usize`.

A function with no useful result returns `()`:

```kr
fn noop() -> () { }
```

Call it as a statement: `noop();`.

## Check it

```bash
krait check examples/learn/values.kr
krait test examples/learn/values.kr
```

## A type error

**File.** [`examples/learn/type_error.kr`](../../examples/learn/type_error.kr)

This program stores an `i32` in a `bool` binding:

```kr
fn add(a: i32, b: i32) -> i32 {
    a + b
}

fn main() -> i32 {
    let s: bool = add(2, 3);
    if s { 0 } else { 1 }
}
```

```bash
krait check examples/learn/type_error.kr
```

The compiler reports `K0201` and `let type mismatch: bool vs i32`. Lesson 8 shows the JSON form of that diagnostic.

## Practice

Write `min2` in the same style as `max2`. Return `0` from `main` when `min2(2, 5)` is 2.

Next: [Contracts and proofs](03-contracts.md).
