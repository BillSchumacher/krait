# Your first program

**Goal.** Check, build, and run a small Krait program.

**File.** [`examples/learn/first.kr`](../../examples/learn/first.kr)

```kr
fn add(a: i32, b: i32) -> i32
    requires { a >= 0 && a <= 1000 && b >= 0 && b <= 1000 }
{
    a + b
}

fn main() -> i32 {
    let s: i32 = add(2, 3);
    if s == 5 { 0 } else { 1 }
}
```

`add` takes two `i32` values and returns an `i32`. The `requires` clause tells the checker that both arguments stay between 0 and 1000, so `a + b` cannot overflow an `i32`. `main` returns `0` when the sum is 5.

## Check it

```bash
krait check examples/learn/first.kr
```

A proved file prints:

```text
ok: examples/learn/first.kr
```

## Build and run it

```bash
krait build examples/learn/first.kr --target linux-amd64 --static -o /tmp/first
/tmp/first
echo $?
```

`krait test` does the build and the run together:

```bash
krait test examples/learn/first.kr
```

Success prints `test ok: examples/learn/first.kr`.

## Print a result

**File.** [`examples/learn/print.kr`](../../examples/learn/print.kr)

```kr
fn main() -> i32 {
    print_str("sum=");
    print_i32(5);
    0
}
```

`print_str` writes the string as given. `print_i32` writes a decimal integer and a newline. This program prints `sum=5` and then a newline.

## Practice

Change `add(2, 3)` to `add(4, 4)` and make `main` return `0` only when the sum is 8. Check the file, then run it.

Next: [Values, functions, and branches](02-values-and-functions.md).
