# Learn Krait

This guide teaches the Krait language from complete programs. Each lesson names a goal, shows a program that the current compiler accepts, and gives the command that checks it. Programs that should fail are included on purpose: the diagnostic is part of the lesson.

The self-hosted compiler in this repository is the source of truth for what the language accepts today. [`docs/SPEC.md`](../SPEC.md) is the longer design blueprint. [`docs/REMAINING.md`](../REMAINING.md) lists work that is still open. When a lesson and the blueprint differ, follow the lesson and the compiler.

Krait files use the `.kr` extension. `main` returns `i32`. `krait test` treats exit code `0` as success.

## Start here

1. [Your first program](01-first-program.md)
2. [Values, functions, and branches](02-values-and-functions.md)
3. [Contracts and proofs](03-contracts.md)
4. [Arrays and bounds](04-arrays.md)
5. [Structs, enums, and loops](05-structs-enums-loops.md)
6. [Ownership and buffers](06-ownership.md)
7. [Numbers](07-numbers.md)
8. [Diagnostics](08-diagnostics.md)
9. [Modules, generics, and async](09-modules-generics-async.md)
10. [Writing Krait with a model](10-for-models.md)
11. [Packages and version ranges](11-packages.md)

## Commands used in every lesson

```bash
krait check examples/learn/first.kr
krait check examples/learn/first.kr --json
krait build examples/learn/first.kr --target linux-amd64 --static -o /tmp/first
krait test examples/learn/first.kr
krait prove examples/learn/contracts.kr
krait axioms examples/gpu_dot.kr
```

- `krait check` type-checks, borrow-checks, and discharges proof obligations.
- `krait build` emits a native binary.
- `krait test` builds a `.kr` file and runs it. A directory run uses parallel child workers by default (`--jobs`, `KRAIT_JOBS`) and accepts `--shard K/N`.
- `krait prove` discharges integer `ensures` clauses.
- `krait axioms` prints the axiom manifest.

A proved build drops bounds and overflow checks that were discharged. `krait build --unproved` keeps those checks as panics, so safe code stays memory-safe while you are still writing the proof.

## Runnable examples

Every program named in these lessons lives under [`examples/learn/`](../../examples/learn/). The suite in `tests/selfhost/cases_learn.py` checks each file against [`lessons.json`](lessons.json).

## Training corpus

One goal of this guide is to train a model that writes Krait. [`train.jsonl`](train.jsonl) stores instruction and completion pairs. Each line names the lesson, the prompt, the expected program or repair, and the compiler result. Completions are the same files the lessons show, so a training run and a human reader share one set of programs.

Use [`lessons.json`](lessons.json) as the index. A completion is correct when `krait check` matches the recorded result: `ok` for a proved program, or the recorded diagnostic code for a rejected program.

The repository license is MITNC-1.0 (`LicenseRef-MITNC-1.0`). See [LICENSE](../../LICENSE). Programs written in Krait are not restricted by that license.

## GitHub Pages

`python3 scripts/build_pages.py --out site` builds this guide as a static site. The Pages workflow publishes that site from `main`. The project site is `https://billschumacher.github.io/krait/` after Pages is enabled with GitHub Actions as the source.
