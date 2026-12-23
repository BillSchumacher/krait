# Modules, generics, and async

**Goal.** Split a program across files, write a small generic function, and run an async function.

## A file module

**Files.** [`examples/learn/greet_main.kr`](../../examples/learn/greet_main.kr) and [`examples/learn/greet.kr`](../../examples/learn/greet.kr)

`greet.kr`:

```kr
pub fn message() -> str {
    "hello"
}
```

`greet_main.kr`:

```kr
mod greet;

fn main() -> i32 {
    if str_len(greet::message()) == 5 { 0 } else { 1 }
}
```

`mod greet;` loads `greet.kr` from the same directory. `pub` makes `message` visible to the parent. Call it as `greet::message()`.

An inline module stays in one file:

```kr
mod m {
    pub fn zero() -> i32 { 0 }
}

fn main() -> i32 {
    m::zero()
}
```

```bash
krait check examples/learn/greet_main.kr
krait test examples/learn/greet_main.kr
```

## Grouped imports and renames

**Files.** [`examples/learn/pair.kr`](../../examples/learn/pair.kr) and [`examples/learn/grouped_use.kr`](../../examples/learn/grouped_use.kr)

`use pair::{a, b as c};` binds `a` and renames `b` to `c` in one statement:

```kr
mod pair;
use pair::{a, b as c};

fn main() -> i32 {
    if a() == 1 && c() == 2 { 0 } else { 1 }
}
```

```bash
krait check examples/learn/grouped_use.kr
krait test examples/learn/grouped_use.kr
```

## Glob imports (`pub` only)

**Files.** [`examples/learn/exports.kr`](../../examples/learn/exports.kr), [`examples/learn/glob_use.kr`](../../examples/learn/glob_use.kr), and [`examples/learn/glob_private.kr`](../../examples/learn/glob_private.kr)

When a module defines at least one `pub` item, `use exports::*;` imports only the `pub` surface. `helper` stays private:

```kr
mod exports;
use exports::*;

fn main() -> i32 {
    if visible() == 1 { 0 } else { 1 }
}
```

Calling `helper()` after the same glob fails with `K0102` — see `glob_private.kr`.

```bash
krait check examples/learn/glob_use.kr
krait check examples/learn/glob_private.kr
```

## Directory modules

**Files.** [`examples/learn/parity_main.kr`](../../examples/learn/parity_main.kr), [`examples/learn/parity/even.kr`](../../examples/learn/parity/even.kr), and [`examples/learn/parity/odd.kr`](../../examples/learn/parity/odd.kr)

`mod parity;` loads every `*.kr` directly under `parity/` into one namespace (nested subdirectories are not members; a bare call into them yields `K0102`). Sibling files call each other by bare name — no intra-module `use`:

`parity/even.kr`:

```kr
pub fn even(n: i32) -> bool
    requires { n >= 0 && n <= 1000 }
{
    if n == 0 { true } else { odd(n - 1) }
}
```

`parity/odd.kr`:

```kr
pub fn odd(n: i32) -> bool
    requires { n >= 0 && n <= 1000 }
{
    if n == 0 { false } else { even(n - 1) }
}
```

`parity_main.kr`:

```kr
mod parity;

fn main() -> i32 {
    if parity::even(4) { 0 } else { 1 }
}
```

```bash
krait check examples/learn/parity_main.kr
krait test examples/learn/parity_main.kr
```

## Ambiguous imports

**Files.** [`examples/learn/ambig_a.kr`](../../examples/learn/ambig_a.kr), [`examples/learn/ambig_b.kr`](../../examples/learn/ambig_b.kr), and [`examples/learn/ambiguous_import.kr`](../../examples/learn/ambiguous_import.kr)

Two globs that bind the same local name are a hard error `K0103`:

```kr
mod ambig_a;
mod ambig_b;
use ambig_a::*;
use ambig_b::*;

fn main() -> i32 {
    f()
}
```

```bash
krait check examples/learn/ambiguous_import.kr
# K0103 ... ambiguous import `f` (from `ambig_a` and `ambig_b`)
```

Grouped renames to the same local name also report `K0103` (for example `use m::{a as x}; use m::{b as x};`).

## A generic identity function

**File.** [`examples/learn/id.kr`](../../examples/learn/id.kr)

```kr
fn id<T>(x: T) -> T {
    x
}

fn main() -> i32 {
    let x: i32 = id::<i32>(7);
    if x == 7 { 0 } else { 1 }
}
```

`T` is a type parameter. `id::<i32>(7)` passes the type argument. A generic call may omit that turbofish when the argument types determine `T`.

Const generics appear in the array lesson: `at<const N: usize>`.

## Async

**File.** [`examples/learn/async_add.kr`](../../examples/learn/async_add.kr)

```kr
async fn add(a: i32, b: i32) -> i32
    requires { a >= 0 && a <= 1000 && b >= 0 && b <= 1000 }
{
    a + b
}

fn main() -> i32 {
    let f: Future = add(2, 3);
    let p: PinnedFuture = pin(f);
    let s: i32 = block_on(p);
    if s == 5 { 0 } else { 1 }
}
```

Calling an `async fn` returns a `Future`. `pin` turns that future into a linear `PinnedFuture`. `block_on` runs the pinned future and returns the function result. The future must be pinned before it runs, and the pinned future is consumed once.

```bash
krait check examples/learn/async_add.kr
krait test examples/learn/async_add.kr
```

## Where to go after this lesson

- [`examples/dot_bf16.kr`](../../examples/dot_bf16.kr) exports a proved kernel as a C ABI library.
- [`examples/gpu_dot.kr`](../../examples/gpu_dot.kr) marks a `#[gpu_kernel]` and records vendor contracts in `krait axioms`.
- [`examples/tiny_transformer.kr`](../../examples/tiny_transformer.kr) trains a tiny model on the CPU path and prints `cpu_loss_decreased`.
- [`docs/SPEC.md`](../SPEC.md) describes the full language design.
- [`docs/specs/modules-and-imports.md`](../specs/modules-and-imports.md) covers directory modules and grouped/glob `use` in full.

Next: [Writing Krait with a model](10-for-models.md).
