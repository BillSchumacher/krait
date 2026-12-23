# Ownership and buffers

**Goal.** Create a linear buffer, borrow it, and consume it once.

Most scalar values can be copied. A `Buf` is linear: the program must consume it exactly once. Passing a `Buf` by value moves it. After the move, the old name is gone.

## Build a buffer

**File.** [`examples/learn/buf.kr`](../../examples/learn/buf.kr)

```kr
fn main() -> i32 {
    let mut b: Buf = buf_new();
    buf_push(&mut b, 7);
    if buf_len(&b) == 1 { 0 } else { 1 }
}
```

- `buf_new()` creates an empty buffer.
- `&mut b` is an exclusive borrow, used by `buf_push`.
- `&b` is a shared borrow, used by `buf_len`.
- The last use of `b` consumes the buffer, so the linear value is finished.

```bash
krait check examples/learn/buf.kr
krait test examples/learn/buf.kr
```

## A moved buffer used twice

**File.** [`examples/learn/moved_buf.kr`](../../examples/learn/moved_buf.kr)

```kr
fn take(b: Buf) -> i32 {
    if buf_len(&b) == 0 { 0 } else { 1 }
}

fn main() -> i32 {
    let b: Buf = buf_new();
    let x: i32 = take(b);
    let y: i32 = take(b);
    x + y
}
```

```bash
krait check examples/learn/moved_buf.kr
```

The compiler reports `K0501` and `use of moved linear value `b``. The first call to `take` moved `b`.

A function that creates a `Buf` and returns without consuming it reports `K0502`: the linear value was not consumed. Return the buffer, or borrow it and let the last use finish it.

## Borrows

`&T` is a shared borrow. `&mut T` is an exclusive borrow. While an exclusive borrow is live, that value has one writer. Pass `&xs` into a function that takes `&[i32; 4]`, as the array lesson does.

## Practice

Write `push_two` that takes `&mut Buf`, pushes `1`, then pushes `2`, and returns `buf_len` of that borrow. Call it from `main` and return `0` when the length is 2.

Next: [Numbers](07-numbers.md).
