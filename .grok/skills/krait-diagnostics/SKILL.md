---
name: krait-diagnostics
description: Check Krait programs, read JSON proof diagnostics, and repair failed or unknown goals. Use when editing .kr files, when krait check fails, or when a language-server diagnostic reports a Krait obligation.
when-to-use: krait check, .kr, proof diagnostic, K0301, K0302, hover, definition
---

# Krait diagnostics

Krait proves shapes, borrows, bounds, and overflow. A failed check is a goal to repair. `krait` must already be on `PATH`. The plugin does not install the compiler.

## Check a file

```bash
krait check path.kr --json
```

`krait check` exits 1 when a goal fails. Read stdout as a JSON array. Each record can include:

- `code`: diagnostic code such as `K0201`, `K0301`, `K0302`, or `K0303`
- `kind`: `type`, `bounds`, `overflow`, `division`, or `contract`
- `status`: `false` when a counterexample exists, otherwise `unknown`
- `function`, `span`, `obligation`, `assumptions`
- `counterexample`: concrete values when the goal is false
- `suggested_fixes`: hints, never applied automatically
- `trust`, `message`

A constant index outside an array length is `K0301` with `status` `false`. An overflow the checker cannot discharge is `K0302`.

## Repair loop

1. Run `krait check path.kr --json`.
2. Read `status`, `obligation`, `counterexample`, and `suggested_fixes`.
3. Change the program, a `requires` clause, or a loop `invariant` so the obligation holds.
4. Run `krait check` again. Stop when it prints `ok`.
5. Use `krait mutate` when a contract may be too weak. The mutated program must fail the proved check.

`--unproved` keeps runtime checks and skips proof discharge. Use it only when the task asks for an unproved build.

## Language server

`krait lsp` speaks LSP on stdin and stdout and stays alive until the client closes the pipe. It publishes diagnostics on `textDocument/didOpen` and `textDocument/didChange`, and it answers hover, definition, references, implementation, document symbols, workspace symbols, completion, and `textDocument/diagnostic`.

Grok Build loads the server from project `.grok/lsp.json` or from this plugin's `.lsp.json`. Passive diagnostics need that config and `krait` on `PATH`. The model-visible `lsp` tool also needs `GROK_LSP_TOOLS=1` or `[features] lsp_tools = true`.
