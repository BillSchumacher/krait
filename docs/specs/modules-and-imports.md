# Multi-file modules and concise imports

**Status:** accepted for implementation (issue #161). Spec-only; no `selfhost/` changes in the PR that lands this document.

**License:** MITNC-1.0 (`LicenseRef-MITNC-1.0`), source-available (not OSI-approved open source).

**Grounding:** today's loader in `selfhost/cc.kr` (`walk_collect`, `scan_use`, `c.prefix`, `qualify_def` / `qualify`) plus `sibling_path` in `selfhost/util.kr` and aliases in `selfhost/tab.kr` (`add_alias`, `already_loaded`).

---

## 1. Goals

- Keep files small for LLM/agent context: split one module across several `.kr` files.
- Cut import boilerplate: grouped and glob `use` forms.
- Preserve mutual file and module references (no Python/Go cyclic-import failures).
- Stay backwards compatible with `mod foo;` → `foo.kr` and `use foo::item;`.

---

## 2. Today's behavior (must keep)

| Mechanism | Behavior |
|---|---|
| `mod foo;` | Loads sibling `foo.kr` via `sibling_path`. Missing file → `K0002`. |
| Inline `mod foo { ... }` | Nested prefix via `push_prefix` / `leave_inline`. |
| `c.prefix` | File/module items are defined as `prefix::name` (`qualify_def`). |
| Unqualified call in a prefixed file | `qualify` prefers `prefix::name` when that fn/struct exists, else an alias. |
| `use foo::item;` | `add_alias(item → foo::item)`. Only this single form is parsed today. |
| Load order | `walk_collect` loads child modules first (`already_loaded`), then the parent. Two passes: structs, then items. |
| Mutual modules | Work because names live in one table and children load before parent bodies run. |

Intra-module calls already need no `use` when both names share `c.prefix`. Multi-file modules extend that fact across files.

---

## 3. Multi-file modules

### 3.1 Path resolution for `mod name;`

Given parent file path `P` and module name `N`, let `file = sibling_path(P, N)` (`…/N.kr`) and `dir =` the path of directory `…/N/`.

1. **File only** (`file` exists, `dir` does not): load `file` (today's behavior).
2. **Directory only** (`dir` exists, `file` does not): treat `dir` as a multi-file module (below).
3. **Both exist:** hard error `K0003` — `module \`N\` has both \`N.kr\` and \`N/\``.
4. **Neither:** hard error `K0002` — `cannot read module \`N\`` (unchanged).

Inline `mod name { ... }` is unchanged and does not look at the filesystem.

### 3.2 Directory-as-module

- Every `*.kr` file directly under `N/` is a **member file** of module `N`.
- Member files are loaded in **lexicographic path order** (byte-wise UTF-8 / ASCII order of the basename). Deterministic; no `mod.kr` privilege.
- Each member is scanned with **`c.prefix = N`** (same `set_prefix` / `qualify_def` path as a single-file module).
- Member files **share one namespace**. A function in `math/add.kr` may call a function in `math/mul.kr` by bare name; no intra-module `use` is required.
- Nested `mod child;` inside a member resolves relative to that member's directory (`sibling_path(member_path, child)`), so `math/nested.kr` or `math/nested/` both work.
- `already_loaded` still keys on the **module name** `N` once. Member files of `N` are not separate modules.
- Empty directory (no `*.kr`) → `K0002`.

### 3.3 Visibility

- Items in the same module prefix (any member file, or the single `N.kr`) see each other without `pub`.
- **`pub`** marks an item as part of the module's **export surface** when the module is in explicit mode (below).
- Today `selfhost/*.kr` has **zero** `pub` items; every cross-module `use` / `mod::item` targets a plain `fn` / `struct` / `enum`. #161 must not break that.

**Direct export set of module `M` (compatibility rule for #161):**

1. **Legacy-open** — if `M` defines **no** `pub` items, every top-level `fn` / `struct` / `enum` **defined** in `M` is a direct export. Cross-module `M::item` and `use M::…` of those names succeed (today's selfhost behavior).
2. **Explicit** — if `M` defines **at least one** `pub` item, only `pub` items are direct exports. An outside path or `use` of a non-`pub` item in `M` is `K0102`.

Intra-module access (same prefix) never requires `pub`. Aliases created by `use` inside `M` are never direct exports (no re-export chasing).

**Migration / bootstrap safety:**

- #161 implements the rule above. It does **not** require annotating `selfhost/` (or existing multi-module tests) with `pub` before the `v0.1.12` pin.
- Learn docs and new examples that want private items must place the module in **explicit** mode (include ≥1 `pub` item) so `K0102` on non-`pub` is testable (matrix N6).
- After `v0.1.12` is pinned, `selfhost/` may add `pub` per module and thereby opt that module into explicit mode. A later change may require crate-wide explicit mode; that is out of scope for #161.
- Until #161 lands, `pub` remains accepted and ignored for C emit.

### 3.4 Duplicates

Two `fn` / `struct` / `enum` definitions with the same unqualified name under one module prefix remain `K0101` (duplicate), even across member files.

---

## 4. Concise imports

### 4.1 Grammar

Extend `scan_use` beyond `use PathIdent :: Ident ;`.

```text
UseItem     := 'use' UseTree ';'
UseTree     := PathIdent '::' UseTail
UseTail     := Ident UseRename?
             | Ident '::' UseTail          # use a::b::c; / use a::{b::c};
             | '*'
             | '{' UseList '}'
UseList     := UseListItem (',' UseListItem)* ','?
UseListItem := Ident UseRename?
             | Ident '::' UseTail
UseRename   := 'as' Ident
PathIdent   := Ident ('::' Ident)*         # multi-segment module path
```

`PathIdent` may be one or more segments. Prefer the longest `PathIdent` such that a following `:: UseTail` remains; equivalently, a recursive `Ident '::' UseTail` in `UseTail` accepts the same strings. Both styles must parse identically for:

- `use a::b::c;`
- `use a::b::*;`
- `use a::b::{c, d};`
- `use a::{b::c};`

Accepted forms:

```kr
use util::sibling_path;           // today
use util::{sibling_path, read_u32};
use util::{emit_str as es, emit_nl};
use util::*;
use tab::{Ty, intern_join as join};
use cx::{Cc, peek, bump};
use outer::inner::item;           // multi-segment path
use outer::inner::*;
use outer::inner::{a, b as c};
```

Rejected (parse `K0001`): empty group `use mod::{};`, trailing `::` without a tail, `use *;`, `use {a, b};` without a module path.

### 4.2 Grouped import semantics

For each `Ident` (or `Ident as Alias`) in the group, bind exactly as today's `add_alias`:

- `use m::{a, b};` ≡ `use m::a; use m::b;`
- `use m::{a as x};` binds local name `x` → `m::a`
- Nested `use m::{n::f};` binds `f` → `m::n::f` (path must resolve to a known fn/struct/enum)

Each listed name must exist as a **direct export** of that module under §3.3 (legacy-open or explicit). Otherwise `K0102`.

### 4.3 Glob import semantics

`use m::*;` (and `use a::b::*;`) binds every **direct export** of the named module under §3.3:

- Legacy-open `m` (no `pub` items): every top-level `fn` / `struct` / `enum` **defined** in `m`.
- Explicit `m` (≥1 `pub` item): only those `pub` defs.
- **Does not** import:
  - non-`pub` items when `m` is explicit
  - names that exist only as `use` aliases inside `m` (no re-export chasing)
  - child module names themselves unless a defined item is named that way
  - **reserved names** that would shadow language builtins, primitive types, or proof/spec names (§4.3.1)

This keeps globs finite and avoids re-export loops (`a` globs `b` which globs `a`).

Binding order: sort export names lexicographically, then `add_alias` each eligible name. Order matters only for diagnostics when a conflict is reported.

#### 4.3.1 Glob must not shadow builtins / primitives / proof names

A glob **must not** install an alias for any name in the **reserved import set** below. Formal verification stays sound when `selfhost/` splits into multi-file modules after `v0.1.12`: a `use util::*;` (or similar) must never quietly replace `requires` / `ensures` / `forall` / `result` / a builtin / a primitive type in the importing file.

**Reserved import set (normative for glob expansion):**

1. **Language keywords** (lexer keywords), including at least: `fn`, `let`, `if`, `else`, `return`, `requires`, `ensures`, `true`, `false`, `mut`, `while`, `struct`, `mod`, `use`, `as`, `enum`, `match`, `pub`, `const`, `for`, `in`, `extern`, `invariant`, `async`.
2. **Proof / spec names** used in contracts and VCs, including at least: `requires`, `ensures`, `invariant`, `forall`, `old`, `result`.
3. **Primitive / built-in type names**, including at least: `i8`, `i16`, `i32`, `i64`, `u8`, `u16`, `u32`, `u64`, `usize`, `isize`, `bool`, `str`, `f16`, `bf16`, `f32`, `f64`, `fp8_e4m3`, `fp8_e5m2`, `Buf`, `Tensor`, `DeviceTensor`, `Simd`.
4. **Language builtins** recognized by `is_builtin` / the runtime surface (e.g. `str_len`, `print_str`, `buf_new`, `exec`, `block_on`, `pin`, and the other names in `selfhost/tab.kr` `builtin_ret` / `builtin_low`). The implementation uses the live builtin table, not a frozen copy of this paragraph.

**Required behavior when a glob export name is reserved:**

- The alias **must not** be installed (`add_alias` is skipped for that name).
- The implementation **must** either:
  - **ignore** the name silently (skip only; other exports still bind), or
  - **diagnose** cleanly with `K0104` (`glob import skips reserved name \`N\``) and still skip the bind.
- It **must not** treat the collision as a successful bind, and **must not** let the imported item shadow the language meaning of that name in the importing file.
- Explicit single-item or grouped imports of a reserved name (`use m::requires;`, `use m::{result};`) are outside this glob rule; implementations MAY reject those with `K0104` as well for consistency, but that is not required for #161.

Soundness intent: after `v0.1.12`, splitting `selfhost/` must not make `use foo::*;` turn a proved `requires` / `ensures` clause, a `forall` binder, `old`/`result` in postconditions, a primitive type, or a runtime builtin into an ordinary alias to a user function.

### 4.4 Ambiguity (hard error)

A bind of local name `L` is ambiguous when an alias for `L` already exists and points at a **different** qualified target.

| Situation | Code | Message |
|---|---|---|
| Second `use` / glob rebinds `L` to another target | `K0103` | `ambiguous import \`L\`` |
| Two globs both export `L` into the same file | `K0103` | `ambiguous import \`L\` (from \`a\` and \`b\`)` |
| Group lists the same local name twice with different targets | `K0103` | same |
| Identical rebind (same `from` → same `to`) | OK (idempotent) | — |

`K0103` is a hard compile error. No silent shadowing.

Qualified paths `m::item` never go through aliases and are never ambiguous with imports.

---

## 5. Mutual references

### 5.1 Same module, two files

```kr
// math/even.kr
pub fn even(n: i32) -> bool {
    if n == 0 { true } else { odd(n - 1) }
}

// math/odd.kr
pub fn odd(n: i32) -> bool {
    if n == 0 { false } else { even(n - 1) }
}

// app.kr
mod math;
fn main() -> i32 {
    if math::even(4) { 0 } else { 1 }
}
```

Both files share prefix `math`. `qualify` resolves `odd` / `even` without imports. Collection still runs in two passes (structs, then items) so signatures exist before bodies.

### 5.2 Two modules

```kr
// a.kr
mod b;
pub fn from_a() -> i32 { b::from_b() }

// b.kr
mod a;
pub fn from_b() -> i32 { 1 }
```

`already_loaded` prevents infinite filesystem walks. Both modules' items land in one table before emit. **Do not** introduce a cycle error for this pattern.

### 5.3 Globs and mutual modules

Globs only see direct defs, so mutual `use a::*;` / `use b::*;` cannot recurse. If both export the same local name into one file, that file gets `K0103`.

---

## 6. Incremental cache impact

Native object cache keys already include function text and preamble. Multi-file modules add:

- Cache identity of module `N` = sorted list of member paths plus each file's text hash.
- Editing one member invalidates that module's object set and any importer whose preamble recorded a glob or grouped bind from `N` (glob expansion is part of the importer preamble).
- Single-file `N.kr` keeps today's one-path key.

No new global invalidation: unchanged modules stay cache hits.

---

## 7. Bootstrap staging

`selfhost/` is compiled by the **pinned** bootstrap binary (`scripts/ci-bootstrap.sh`, today `v0.1.10`).

1. Land this spec (issue #160).
2. Implement parser/resolution/tests in a compiler that still bootstraps from the old pin (issue #161). New syntax may appear in **tests and examples**, not yet in `selfhost/` sources. Visibility follows §3.3 **legacy-open** for modules with no `pub` (including all of today's `selfhost/`), so stage2/stage3 keep compiling without a mass `pub` annotation.
3. Cut release **`v0.1.12`** whose binary understands multi-file modules and grouped/glob `use` (and the §3.3 export rule).
4. Pin `KRAIT_BOOTSTRAP_TAG=v0.1.12` in `scripts/ci-bootstrap.sh`.
5. Only then may `selfhost/` adopt the new syntax (split oversized files, shorten import blocks) and optionally opt modules into explicit mode with `pub`.

Using the new syntax in `selfhost/` before step 4 breaks bootstrap: stage0 cannot parse the tree it must compile. Enforcing explicit-only exports on legacy-open `selfhost/` modules before they gain `pub` likewise breaks stage2/stage3.

---

## 8. Canonical examples (learn / training)

### Single-file (unchanged)

```kr
// greet.kr
pub fn message() -> str { "hello" }

// main.kr
mod greet;
fn main() -> i32 {
    if str_len(greet::message()) == 5 { 0 } else { 1 }
}
```

### Multi-file module

```kr
// util/emit.kr
pub fn emit_ok(out: &mut Buf) { /* ... */ }

// util/path.kr
pub fn sibling(path: str, name: str) -> str { /* ... */ }

// main.kr
mod util;
use util::{emit_ok, sibling};
fn main() -> i32 { 0 }
```

### Grouped and glob

```kr
mod tab;
mod util;
use tab::{Ty, intern_join};
use util::*;
fn main() -> i32 { 0 }
```

### Ambiguity (must fail)

```kr
mod a; // pub fn f() -> i32 { 1 }
mod b; // pub fn f() -> i32 { 2 }
use a::*;
use b::*; // K0103 ambiguous import `f`
fn main() -> i32 { f() }
```

---

## 9. TDD matrix for issue #161

Strict TDD: each case is a failing test before production code. Prefer `tests/selfhost/` case style (temp files + `check` / `build`).

### Positive

| ID | Case |
|---|---|
| P1 | `use m::{a, b};` resolves both; `main` returns 0 |
| P2 | `use m::{a as x};` — call `x()`, not `a` |
| P3 | Explicit `m` (≥1 `pub`): `use m::*;` brings `pub` items; bare non-`pub` is `K0102` |
| P3b | Legacy-open `m` (no `pub`): `use m::*;` and `m::item` bind all top-level defs |
| P4 | Directory module `mod m;` with `m/a.kr` + `m/b.kr`, bare cross-calls, parent uses `m::a` |
| P5 | Nested group `use m::{n::f};` and path forms `use m::n::f;`, `use m::n::*;`, `use m::n::{f, g}` |
| P6 | Idempotent double `use m::a;` / glob overlap of the same target |

### Mutual reference

| ID | Case |
|---|---|
| M1 | `m/even.kr` ↔ `m/odd.kr` recursion via bare names; `check` ok |
| M2 | Modules `a.kr` / `b.kr` each `mod` the other; qualified calls; `check` ok |
| M3 | Mutual modules each `use other::item;` (single-item form); `check` ok |
| M4 | Mutual modules with `use other::*;` where export sets are disjoint; `check` ok |

### Negative / ambiguity

| ID | Case | Expect |
|---|---|---|
| N1 | `foo.kr` and `foo/` both exist | `K0003` |
| N2 | `mod missing;` | `K0002` |
| N3 | `use a::*; use b::*;` both export `f` | `K0103` |
| N4 | `use m::{a as x}; use m::{b as x};` | `K0103` |
| N5 | Duplicate `fn f` in two member files | `K0101` |
| N6 | Explicit `m` (`pub fn a` + non-`pub fn b`): `use m::*;` then bare `b` | `K0102` |
| N7 | Empty group `use m::{};` | `K0001` |
| N8 | Glob does not pull re-exports: `m` only `use n::f;`, `use m::*;` does not bind `f` | `K0102` on bare `f` |
| N9 | Module exports `fn requires()` (or `ensures` / `forall` / `result` / `str_len` / `i32`); importer `use m::*;` then uses a real `requires { ... }` (or builtin / primitive) | reserved name not bound; contract/builtin/type still resolves; optional `K0104` |

### LSP / cache (smoke)

| ID | Case |
|---|---|
| L1 | `krait lsp` definition on a bare name from a glob jumps to the defining member file |
| L2 | Edit one member file; incremental rebuild recompiles that module, not an unrelated crate file |

---

## 10. Implementation touchpoints (for #161, not this PR)

| Area | Files (indicative) |
|---|---|
| Path resolve | `selfhost/util.kr` (`sibling_path` + dir probe), `selfhost/cc.kr` (`need_mod`, `walk_collect`, `walk_emit`) |
| Use parse | `selfhost/cc.kr` `scan_use` (+ brace / star / `as`) |
| Aliases / ambiguity | `selfhost/tab.kr` `add_alias` (reject conflicting `to`) |
| Export set | record `pub` on fn/struct/enum during collect; glob reads that set |
| Diagnostics | `K0003`, `K0103`, optional `K0104` (reserved glob name) in `diag` / JSON |
| LSP | `selfhost/lsp.kr` symbol paths for member files |
| Docs / train | `docs/learn/09-modules-generics-async.md`, `examples/learn/`, `train.jsonl` |

Do not edit these in the spec-only PR for #160.

---

## 11. Summary for agents

- Prefer directory modules when a file would exceed ~400–800 lines or mix unrelated helpers.
- Prefer `use m::{a, b};` over long single-item lists; use `use m::*;` only for small, stable export sets.
- Never rely on re-exports for globs; put the defs in the module you glob (and use `pub` once the module is explicit).
- Do not expect a glob to import names that collide with keywords, proof/spec names (`requires`, `ensures`, `invariant`, `forall`, `old`, `result`, …), primitives, or builtins — those binds are skipped (§4.3.1).
- Modules with no `pub` stay legacy-open (all top-level defs export) so `selfhost/` keeps compiling under #161.
- After `v0.1.12` is pinned, split `selfhost/` with directory modules and grouped imports; not before.
