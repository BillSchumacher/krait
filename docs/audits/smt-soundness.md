# SMT verification soundness audit

License: MITNC-1.0 (`LicenseRef-MITNC-1.0`), source-available (not OSI-approved open source).

Scope: `selfhost/smt.kr`, `selfhost/smt_loop.kr`, `selfhost/range.kr`, `selfhost/diag.kr`, `selfhost/smt_cache.kr`, plus the `krait prove --deep` CLI alias. Goal: record reduced-form shortcuts, VC/solver gaps, Z3/CVC5 parity, proof-cache risks, and a concrete path from Tier-1-aliased `--deep` to a Krait-native Tier 2 checker.

Verdict: Tier 1 is **conservative for proved unsat** when the VC builds (unsupported bodies become `K0320`, not silent accept). Several **reduced-form shortcuts** and **encoding gaps** limit completeness and, in a few places, need follow-ups before widening the surface (bit-vectors, wrapping arithmetic) or trusting `--deep` as Tier 2.

---

## 1. Reduced-form shortcuts

| Shortcut | Where | Risk | Follow-up |
|---|---|---|---|
| Counted `while` closed form (`result = BOUND` when `INIT < BOUND`) | `smt_loop.kr:104-132` (`emit_counted`) | Sound only if `counted_scan` / `counted_step` match a unit increment exactly (`smt_loop.kr:32-83`). A mis-parse would invent a false equality. | Add a regression that rejects non-unit steps (already partially covered) and keep the matcher minimal; do not generalize the closed form without an inductive encoding. |
| Counted `for` closed form (`acc = HI` when `LO < HI`) | `smt_loop.kr:204-234` (`emit_for`) | Same class as counted `while`; pattern is `acc = idx + 1` only (`smt_loop.kr:173-191`). | Same as above. |
| Expression-only bodies | `smt.kr:645-650` | Non-expression bodies without a counted/annotated pattern return `0` from `build_vc` → discharge fails → `K0320`. Conservative. | Expand VC generation (MIR/WP) before claiming general functional proofs. |
| Annotated `while` initiation/preservation/exit | `smt_loop.kr:404-476` | Reduced: only straight-line assignments in the body; `rhs_uses_assigned` rejects dependent updates (`smt_loop.kr:501-517`). | Document as Tier 1b fragment; Tier 2 for richer loops. |
| Interval overflow discharge | `range.kr:551-574`, `discharge_mul` at `range.kr:648-659` | Non-negative intervals only; unknown/negative bounds refuse discharge (`range.kr:560-564`). Conservative for proofs. | Keep refuse-on-unknown; do not treat interval success as a substitute for SMT on contracts. |
| First `requires` only in SMT VC | `emit.kr:251-254` (`if c.req_b == 0`) | Extra `requires` clauses still feed `range::take_requires`, but only the first spans `req_a..req_b` for SMT. Completeness gap (harder to prove), not a false unsat from extra assumptions. | Concatenate / conjoin all `requires` into the VC and into JSON `assumptions`. |
| `forbid_nan` vs SMT floats | `ex.kr:164-166` (`K0304`); SMT `is_finite` at `smt.kr:513-516` | `#[forbid_nan]` rejects float ops unless the separate requires/`is_finite` path is satisfied; SMT float goals are a different surface. Finite×finite may still overflow to infinity (documented). | Unify: either discharge NaN obligations through SMT or keep the syntactic `is_finite` gate and state it in diagnostics `assumptions`. |

---

## 2. VC / solver soundness gaps

### 2.1 Arithmetic

- Parameters and `result` are mathematical `Int` without type-range axioms (`smt.kr:426-437`, `smt.kr:652-654`). Proving unsat over all `Int` is **stronger** than over `i32`, so proved goals remain sound for overflow-free bodies. Counterexample models may lie outside the host type; clamp or annotate range in JSON.
- `/` and `%` become SMT-LIB `div` / `mod` (`smt.kr:317-318`). The file header states agreement with Krait on **non-negative** operands only. Negative operands are a known semantic mismatch risk if a `requires` allows them.
- **Follow-up:** Emit range assumptions for each integer parameter (`0 ≤ x < 2^w` or signed bounds), and refuse or bit-blast `%`/`/` when signs are unknown.

### 2.2 Arrays

- Array parameters are `(Array Int Int)` with `select` (`smt.kr:410-433`, `smt.kr:emit_select`). No length constant is declared, so out-of-bounds is only constrained when `requires` mentions indices.
- Element values from the program body are not connected unless the ensures/body expression uses `select`.
- **Follow-up:** Declare `len_xs` (or use fixed `[T; N]` as `N`) and assert `forall` frame conditions only with explicit patterns; keep default refuse when length is unknown.

### 2.3 Bounded `forall`

- Encoding: `(forall ((i Int)) (=> (and (>= i lo) (< i hi)) body))` (`smt.kr:567-617`, `emit_forall`). Logic upgrades to `ALL` (`smt.kr:631-632`).
- Quantifier instantiation can yield `unknown` (completeness), not false unsat, if the solver does not prove the goal.
- **Follow-up:** Prefer finite unrolling when `hi - lo` is a small constant; attach patterns when leaving quantifiers in place.

### 2.4 Floats / `forbid_nan`

- `f32`/`f64` use SMT-LIB FloatingPoint with RNE (`smt.kr:370-376`, `smt.kr:304-320`).
- `is_nan` / `is_finite` map to `fp.isNaN` / not-NaN∧not-Inf (`smt.kr:502-516`).
- No bit-precise link between reduced float types (`f16`, `bf16`, fp8) and SMT in this path.
- **Follow-up:** Keep reduced floats out of Tier 1 SMT until a documented theory encoding exists; continue `K0304` for `forbid_nan` ops that are not discharged.

### 2.5 Z3 / CVC5 parity

- One port: `run_solver` (`smt.kr`) chooses `z3 -smt2` or `cvc5 --lang smt2 --produce-models`; the VC text is identical.
- Parity risk is **completeness** (timeouts / `unknown`), not dual encodings. Cache keys include the solver tag (`smt_cache.kr:87-96`), so a Z3 proof is not reused for CVC5.
- **Follow-up:** CI matrix job that runs contract tests under both solvers; treat `unknown` differences as non-blocking, `sat`/`unsat` disagreements as blockers.

---

## 3. Proof cache (`smt_cache.kr`)

| Topic | Finding | Follow-up |
|---|---|---|
| Key | SHA-256 of the `.smt2` file path contents plus `solver_tag` (`smt_cache.kr:74-96`). | Include solver **version** in the key when available (`z3 --version` / `cvc5 --version`) so upgrades cannot reuse stale unsat. |
| Hit check | Byte-compare stored VC to `c.vc` (`smt_cache.kr:99-110`). Good integrity check. | Keep; do not trust hash alone. |
| What is cached | Only proved unsat (`smt.kr:710-712`). Sat/unknown are not stored. | Keep. |
| Disk / RAM | Full VC text per entry under `.krait-cache/` (or `--cache-dir`); no eviction, no size cap (`smt_cache.kr:113-118`). | Add soft size/entry limits and a `krait cache gc` later; document that large `ALL` goals bloat disk. |
| Soundness | Safe if the VC bytes match and only unsat is cached. Caller contracts are only reflected when inlined into the VC (current reduced form). | When callee contracts are referenced by name, hash them into the key (SPEC §4.1). |

---

## 4. Diagnostics (`diag.kr`)

- JSON `assumptions` are populated from the active `requires` span, split on top-level `&&` (`diag.kr` `assumptions_of`).
- Constant OOB still uses a hand-built `{"index","len"}` counterexample (`arr.kr` `mark_const_oob`).
- Sat SMT goals record Int `define-fun` bindings via `(get-model)` (`smt.kr` `note_sat_model` / `model_json`). Float/array model values are not yet parsed.
- **Follow-up:** Parse FloatingPoint and select-based array models; surface `unknown` reasons (quantifiers, nonlinear, missing invariant) in `status`/`message`.

---

## 5. Scoping `krait prove --deep` → Tier 2

### Today

- `cli.kr:430-432`: `--deep` is `is_skip` — accepted and ignored.
- `cmd_prove` (`cli.kr:578-595`) always runs the same proved Tier 1 compile as `check` with `c.proved = 1`.
- `docs/REMAINING.md` already states `--deep` aliases Tier 1.

### Target (SPEC §4.1)

Tier 2 is a **small auditable Krait-native proof checker** for explicit proof terms (separation logic / hard functional specs), run in CI, not the edit loop.

### Proposed stages (no calendar estimates)

1. **Keep `--deep` as Tier 1** until a proof-term IR exists. Do not claim deep checking in help text without an engine.
2. **Define a minimal proof IR** (goal id, assumptions, steps, Qed) checked by a trusted kernel written in Krait, independent of Z3/CVC5.
3. **Gate `--deep`**: if no proof term is present, emit a clear diagnostic that Tier 2 is unavailable and fall back to Tier 1 (or fail closed in CI mode).
4. **Never** treat SMT `unsat` as a Tier 2 certificate; SMT stays Tier 1b behind the existing solver port.
5. **Acceptance for flipping the alias:** kernel checks a golden proof fixture; bootstrap still fixed-points; Tier 1 tests unchanged.

---

## 6. Concrete follow-up items

1. **Conjoin every `requires` clause into the SMT VC and JSON assumptions** (`emit.kr:251-254`).
2. **Add integer range axioms** to `declare_params` for host widths.
3. **Refuse or specially encode signed `div`/`mod`** until semantics match Krait.
4. **Pin solver version in the proof-cache key**; add cache size bounds.
5. **Extend model parsing** beyond Int for float/array counterexamples.
6. **Document `--deep` as Tier 1 alias** in CLI help until stage 3 above lands; open a dedicated Tier 2 IR issue when starting the kernel.
7. **CI both solvers** on the contract selfhost cases for sat/unsat agreement.

---

## 7. Related change in this audit PR

- Populate JSON `assumptions` from `requires`.
- On SMT `sat`, request `(get-model)` (CVC5: `--produce-models`) and expose Int bindings in `counterexample` with `status: false`.
