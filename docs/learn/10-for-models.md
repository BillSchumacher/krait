# Writing Krait with a model

**Goal.** Produce programs the current compiler accepts, and repair the ones it rejects.

This page is the checklist for a person or a model writing Krait from the lessons. The programs in [`examples/learn/`](../../examples/learn/) are the reference style.

## Write a complete file

A training completion is a whole `.kr` file:

- Functions are declared with `fn name(...) -> Type`.
- `main` returns `i32`, and `0` means success.
- Types are written on `let` bindings and on parameters.
- The last expression in a block is the value of that block.

Start from the nearest lesson program. Keep the same contract style, the same `main` shape, and the same names for runtime helpers: `print_str`, `print_i32`, `str_len`, `str_byte`, `buf_new`, `buf_push`, `buf_len`.

## Prove the operation in the function that performs it

- Integer `+`, `-`, and `*` need bounds that keep the result inside the type.
- `/` and `%` need a nonzero divisor.
- `xs[i]` needs `i` below the length, from `requires`, from a constant index, or from a counted loop bound.
- `#[forbid_nan]` needs finite inputs on the float operation.
- `ensures` needs a body the checker can follow. Counted loops that start at 0, test `<`, and increment by one are the shape `krait prove` accepts for a result count.

`requires` is the fact the body uses. Write that fact on the function that indexes, divides, or adds.

## Repair from the diagnostic

Run `krait check file.kr --json` and use the record:

- `K0201`: make both sides of the binding or the `if` arms the same type.
- `K0301` with `unknown`: add a bounds `requires`, or scan with a counted loop.
- `K0301` with `false`: the counterexample index is outside the length. Use an index inside the array.
- `K0302`: add a `requires` bound, or narrow the inputs in `main`.
- `K0303`: require a nonzero divisor.
- `K0304`: require `is_finite()` on each float input, or remove `#[forbid_nan]` when NaN is allowed.
- `K0320`: weaken the `ensures` clause, or change the body so the clause holds.
- `K0501`: stop using a linear value after it moves. Borrow it, or create a new one.
- `K0502`: consume the linear value. Return it, or use it through the last borrow.

Suggested fixes are hints. Apply a hint only when the repaired file checks.

## What a correct answer looks like

A proved program:

```bash
krait check examples/learn/first.kr
```

prints `ok: examples/learn/first.kr`.

A rejected program used as a lesson:

```bash
krait check examples/learn/overflow.kr
```

prints `K0302`.

[`train.jsonl`](train.jsonl) records those outcomes. [`lessons.json`](lessons.json) lists every lesson file and the expected check result.

## Stay inside the current surface

Write the constructs these lessons and the files under `examples/` already use. [`docs/REMAINING.md`](../REMAINING.md) names features that are still planned, including trait contracts, `unsafe`, and verified `asm fn` kernels. Leave those forms out of a program until a lesson shows a file that checks.

When a task asks for an unproved build, pass `--unproved`. A default check is a proved check.
