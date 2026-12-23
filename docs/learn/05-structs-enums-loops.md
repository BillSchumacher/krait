# Structs, enums, and loops

**Goal.** Group fields, match an enum, and write a counted loop with a postcondition.

## Structs

**File.** [`examples/learn/point.kr`](../../examples/learn/point.kr)

```kr
struct Point { x: i32, y: i32 }

fn sum(x: i32, y: i32) -> i32
    requires { x >= 0 && x <= 1000 && y >= 0 && y <= 1000 }
{
    x + y
}

fn main() -> i32 {
    let p: Point = Point { x: 2, y: 3 };
    if sum(p.x, p.y) == 5 { 0 } else { 1 }
}
```

A struct literal names every field. `p.x` reads a field. Pass the fields into a function whose `requires` clause bounds the addition. The current checker proves overflow from those parameter bounds.

```bash
krait check examples/learn/point.kr
krait test examples/learn/point.kr
```

## Enums and match

**File.** [`examples/learn/color.kr`](../../examples/learn/color.kr)

```kr
enum Color { Red, Green, Blue }

fn code(c: Color) -> i32 {
    match c {
        Color::Red => 1,
        Color::Green => 2,
        _ => 3,
    }
}

fn main() -> i32 {
    if code(Color::Green) == 2 { 0 } else { 1 }
}
```

`Color::Red` names a variant. `match` must cover the value. `_` is the remaining case.

## A counted while and an ensures clause

**File.** [`examples/learn/count.kr`](../../examples/learn/count.kr)

```kr
fn count() -> i32
    ensures { result == 10 }
{
    let mut i: i32 = 0;
    while i < 10 {
        i = i + 1;
    }
    i
}

fn main() -> i32 {
    if count() == 10 { 0 } else { 1 }
}
```

```bash
krait check examples/learn/count.kr
krait prove examples/learn/count.kr
```

This loop starts at 0, tests `i < 10`, and increments by one. The checker uses that shape to prove `result == 10`. A step of two, or a postcondition the loop leaves unproved, fails the check.

A `for` loop uses the same unit step:

```kr
for i in 0..4 {
    v = xs[i];
}
```

## Strings

`str` is a string value. `str_len(s)` returns the length. `str_byte(s, i)` returns one byte. [`examples/nested.kr`](../../examples/nested.kr) uses both.

## Practice

Add a `Blue` arm to `code` and return `3` from that arm. Keep `_` for any later variant.

Next: [Ownership and buffers](06-ownership.md).
