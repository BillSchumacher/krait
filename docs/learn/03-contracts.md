# Contracts and proofs

**Goal.** Give a function the facts it needs, and prove a postcondition.

Krait checks operations that can be undefined:

| Operation | Obligation |
|---|---|
| `a + b`, `a - b`, `a * b` on integers | The result fits the type |
| `a / b`, `a % b` | The divisor is nonzero, and `MIN / -1` stays in range |
| `xs[i]` | `i` is below the length |
| A call with `requires` | The body may use those facts |
| `ensures { Q }` | The function proves `Q` |

`requires { P }` is a precondition. The body may assume `P`. `ensures { Q }` is a postcondition. `result` in an `ensures` clause is the value the function returns.

## A proved increment

**File.** [`examples/learn/contracts.kr`](../../examples/learn/contracts.kr)

```kr
fn inc(x: i32) -> i32
    requires { x >= 0 && x < 100 }
    ensures { result == x + 1 }
{
    x + 1
}

fn main() -> i32 {
    if inc(4) == 5 { 0 } else { 1 }
}
```

```bash
krait check examples/learn/contracts.kr
krait prove examples/learn/contracts.kr
```

`krait prove` prints `proved: examples/learn/contracts.kr` when the `ensures` clause holds. A proved non-trivial `ensures` clause needs `z3` or `cvc5` on `PATH`.

## Overflow needs a bound

**File.** [`examples/learn/overflow.kr`](../../examples/learn/overflow.kr)

```kr
fn add(a: i32, b: i32) -> i32 {
    a + b
}

fn main() -> i32 {
    add(2, 3)
}
```

```bash
krait check examples/learn/overflow.kr
```

The compiler reports `K0302` and `no overflow of a + b`. The first program in this guide adds the bound:

```kr
requires { a >= 0 && a <= 1000 && b >= 0 && b <= 1000 }
```

## Division needs a nonzero divisor

**File.** [`examples/learn/div.kr`](../../examples/learn/div.kr)

```kr
fn div(a: i32, b: i32) -> i32
    requires { a >= 0 && a <= 1000 && b >= 1 && b <= 1000 }
{
    a / b
}

fn main() -> i32 {
    if div(8, 2) == 4 { 0 } else { 1 }
}
```

**File.** [`examples/learn/div0.kr`](../../examples/learn/div0.kr) divides by zero and reports `K0303`.

## A false postcondition

**File.** [`examples/learn/false_ensures.kr`](../../examples/learn/false_ensures.kr)

```kr
fn inc(x: i32) -> i32
    requires { x >= 0 && x < 100 }
    ensures { x > 100 }
{
    x + 1
}
```

`krait check examples/learn/false_ensures.kr --json` reports `K0320` with:

- `assumptions` listing the `requires` clauses (`x >= 0`, `x < 100`)
- `status` `false` and a `counterexample` model for `x` when Z3 or CVC5 finds the goal sat

The body returns a value below 100, so `x > 100` is false under those assumptions.

## Unproved builds

```bash
krait check examples/learn/overflow.kr --unproved
krait build examples/learn/first.kr --unproved -o /tmp/first-debug
```

`--unproved` skips proof discharge and keeps runtime checks. Use a proved build when the contracts are ready.

## Practice

Write `dec` that takes `x` with `requires { x > 0 && x <= 100 }` and `ensures { result == x - 1 }`. Prove it.

Next: [Arrays and bounds](04-arrays.md).
