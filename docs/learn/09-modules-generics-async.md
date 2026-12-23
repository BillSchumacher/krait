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

Next: [Writing Krait with a model](10-for-models.md).
