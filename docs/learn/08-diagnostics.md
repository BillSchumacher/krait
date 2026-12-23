# Diagnostics

**Goal.** Read a failed check, repair the program, and check again.

```bash
krait check examples/learn/missing_bounds.kr --json
```

A failed check exits `1`. With `--json`, stdout is a JSON array. Each record can include:

- `code`: a stable code such as `K0201` or `K0301`
- `kind`: `type`, `bounds`, `overflow`, `division`, or `contract`
- `status`: `false` when a counterexample exists, `unknown` when the checker has no proof, `error` for a type or parse failure
- `function`, `span`, `obligation`
- `assumptions`: `requires` facts in scope for the failed goal (empty when there are none)
- `counterexample`: concrete values when the goal is false (constant OOB indices, or SMT Int model bindings)
- `suggested_fixes`: hints for the repair
- `message`

## Codes used in these lessons

| Code | Meaning | Example |
|---|---|---|
| `K0001` | Parse error | unexpected token |
| `K0101` | Duplicate function | two functions named `f` |
| `K0102` | Unresolved name | `missing_var` |
| `K0201` | Type error | `examples/learn/type_error.kr` |
| `K0301` | Bounds | `examples/learn/missing_bounds.kr`, `examples/learn/oob.kr` |
| `K0302` | Overflow | `examples/learn/overflow.kr` |
| `K0303` | Division | `examples/learn/div0.kr` |
| `K0304` | NaN under `#[forbid_nan]` | `examples/learn/nan.kr` |
| `K0320` | Unproved `ensures` | `examples/learn/false_ensures.kr` |
| `K0501` | Use of a moved linear value | `examples/learn/moved_buf.kr` |
| `K0502` | Linear value was not consumed | a `Buf` left unused |

## Repair loop

1. Run `krait check path.kr --json`.
2. Read `code`, `status`, `obligation`, `counterexample`, and `suggested_fixes`.
3. Change the program, a `requires` clause, or a loop so the obligation holds.
4. Run `krait check` again. Stop when it prints `ok`.

For `examples/learn/missing_bounds.kr`, the repair is the accessor in `examples/learn/at.kr`: add `requires { i < N }` on the function that indexes.

For `examples/learn/overflow.kr`, the repair is the bound on `examples/learn/first.kr`.

For `examples/learn/oob.kr`, the counterexample shows index 4 in an array of length 4. Use an index below 4.

## JSON for a false bounds goal

`krait check examples/learn/oob.kr --json` includes:

```json
{
  "code": "K0301",
  "kind": "bounds",
  "status": "false",
  "obligation": "4 < 4",
  "assumptions": [],
  "counterexample": {"index": 4, "len": 4}
}
```

## JSON for a false ensures goal

`krait check examples/learn/false_ensures.kr --json` includes `K0320` with non-empty `assumptions` from `requires` and a solver `counterexample` for parameter `x` when the negated VC is sat.

## Practice

Run `krait check examples/learn/nan.kr --json`. Repair the file in a copy so the check prints `ok`. Keep `#[forbid_nan]`.

Next: [Modules, generics, and async](09-modules-generics-async.md).
