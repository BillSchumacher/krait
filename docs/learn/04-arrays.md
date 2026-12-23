# Arrays and bounds

**Goal.** Index an array only when the index is proved to be in range.

An array type is `[T; N]`. A shared borrow of that array is `&[T; N]`. Indexing `xs[i]` creates a bounds obligation: `i` must be below `N`.

## A proved accessor

**File.** [`examples/learn/at.kr`](../../examples/learn/at.kr)

```kr
pub fn at<const N: usize>(xs: &[i32; N], i: usize) -> i32
    requires { i < N }
{
    xs[i]
}

fn main() -> i32 {
    let xs: [i32; 4] = [10, 20, 30, 40];
    let v: i32 = at(&xs, 2);
    if v == 30 { 0 } else { 1 }
}
```

`N` is a const generic. The same function works for any array length. `requires { i < N }` is the fact the body uses to prove `xs[i]`.

```bash
krait check examples/learn/at.kr
krait test examples/learn/at.kr
```

A proved build of this accessor emits no bounds panic. You can see that with `--emit-c`: the proved C has no `krait_panic_bounds`.

## A missing proof

**File.** [`examples/learn/missing_bounds.kr`](../../examples/learn/missing_bounds.kr)

```kr
fn get(xs: &[i32; 4], i: usize) -> i32 {
    xs[i]
}

fn main() -> i32 {
    let xs: [i32; 4] = [1, 2, 3, 4];
    get(&xs, 1)
}
```

```bash
krait check examples/learn/missing_bounds.kr --json
```

The compiler reports `K0301` with `status` `unknown`. The suggested fixes are to add a `requires` that the index is below the length, or to use a counted loop whose bound is the array length.

## An index that is always out of range

**File.** [`examples/learn/oob.kr`](../../examples/learn/oob.kr)

```kr
fn main() -> i32 {
    let xs: [i32; 4] = [1, 2, 3, 4];
    xs[4]
}
```

`krait check --json` reports `K0301` with `status` `false` and a counterexample `{"index": 4, "len": 4}`.

## Scan with a counted loop

**File.** [`examples/learn/scan.kr`](../../examples/learn/scan.kr)

```kr
fn max_of(xs: &[i32; 4]) -> i32 {
    let mut v: i32 = xs[0];
    let mut i: usize = 1;
    while i < 4 {
        v = if xs[i] > v { xs[i] } else { v };
        i = i + 1;
    }
    v
}

fn main() -> i32 {
    let xs: [i32; 4] = [1, 4, 8, 2];
    if max_of(&xs) == 8 { 0 } else { 1 }
}
```

The comparison `i < 4` is the bounds proof for `xs[i]`. Use `while` when the body branches. A counted `for i in 0..4` can assign and index, and it can use an `if` expression on the right of an assignment.

## Practice

Write `at` for `[i32; 8]` without a const generic: `requires { i < 8 }`. Return `xs[3]` from `main`.

Next: [Structs, enums, and loops](05-structs-enums-loops.md).
