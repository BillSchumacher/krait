"""Deferred post-retirement compiler features.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

from harness import (
    KRAIT,
    LINK_FLAG,
    TARGET_ARGS,
    assert_err_contains,
    assert_ok,
    build_and_run,
    run_krait,
    write_file,
)


def lsp_frame(payload: dict) -> bytes:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body


def lsp_messages(raw: bytes) -> list[dict]:
    messages: list[dict] = []
    rest = raw
    while rest:
        header, sep, rest = rest.partition(b"\r\n\r\n")
        if not sep:
            raise AssertionError(raw)
        length = int(header.split(b":", 1)[1])
        messages.append(json.loads(rest[:length]))
        rest = rest[length:]
    return messages


def test_specialize_and_grad(tmp: pathlib.Path) -> None:
    spec = write_file(
        tmp / "spec.kr",
        "#[specialize]\nfn id<T>(x: T) -> T { x }\n"
        "fn main() -> i32 { if id(3) == 3 { 0 } else { 1 } }\n",
    )
    build_and_run(tmp, "spec", spec, ["id_specialized_i32"], extra=["--unproved"])

    grad = write_file(
        tmp / "grad.kr",
        "#[grad]\nfn sq(x: f32) -> f32 { x * x }\n"
        "fn main() -> i32 {\n"
        "    let g: f32 = sq_grad0(3.0);\n"
        "    if g > 5.9 && g < 6.1 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "grad", grad, ["sq_grad0"], extra=["--unproved"])
    bad = write_file(tmp / "grad_bad.kr", "#[grad]\nfn bad(x: i32) -> i32 { x + 1 }\nfn main() -> i32 { 0 }\n")
    assert_err_contains(run_krait("check", bad, "--unproved"), "K0330", "f32", "grad bad")


def test_total_termination_and_prove(tmp: pathlib.Path) -> None:
    spin = write_file(
        tmp / "spin.kr",
        "#[total]\nfn spin() -> i32 {\n    let mut i: i32 = 0;\n    while i < 3 { i = i + 1; }\n    i\n}\n"
        "fn main() -> i32 { spin() }\n",
    )
    assert_err_contains(run_krait("check", spin, "--unproved"), "K0305", "termination", "total while")

    proved = write_file(
        tmp / "proved.kr",
        "fn inc(x: i32) -> i32\n    requires { x >= 0 && x < 10 }\n    ensures { result == x + 1 }\n{ x + 1 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    proc = run_krait("prove", proved, "--deep")
    assert_ok(proc, "prove")
    if "proved:" not in proc.stdout:
        raise AssertionError(proc.stdout)


def test_cdylib_gpu_and_tools(tmp: pathlib.Path) -> None:
    lib = tmp / "libdot.so"
    built = run_krait(
        "build",
        "examples/dot_bf16.kr",
        "--crate-type",
        "cdylib",
        "-o",
        str(lib),
    )
    assert_ok(built, "cdylib")
    if not lib.is_file():
        raise AssertionError("cdylib output missing")
    kind = subprocess.run(["file", str(lib)], capture_output=True, text=True, check=False)
    if "shared object" not in kind.stdout and "shared library" not in kind.stdout:
        raise AssertionError(kind.stdout)

    gpu_out = tmp / "gpu_dot"
    gpu = run_krait("build", "examples/gpu_dot.kr", "--unproved", *TARGET_ARGS, "-o", str(gpu_out))
    assert_ok(gpu, "gpu build")
    ptx = pathlib.Path(str(gpu_out) + ".ptx")
    metal = pathlib.Path(str(gpu_out) + ".metal")
    ptx_text = ptx.read_text(encoding="utf-8") if ptx.is_file() else ""
    metal_text = metal.read_text(encoding="utf-8") if metal.is_file() else ""
    if "gpu_dot" not in ptx_text or "mul.f32" not in ptx_text:
        raise AssertionError("missing PTX kernel body")
    if "gpu_dot" not in metal_text or "a[0] * b[0]" not in metal_text:
        raise AssertionError("missing Metal kernel body")

    lsp = subprocess.run(
        [KRAIT, "lsp"],
        input=lsp_frame({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        capture_output=True,
        check=False,
    )
    if lsp.returncode != 0:
        raise AssertionError(lsp.stderr)
    replies = lsp_messages(lsp.stdout)
    if not replies or replies[0].get("result", {}).get("serverInfo", {}).get("name") != "krait-lsp":
        raise AssertionError(replies)


def test_lsp_publishes_goal_status(tmp: pathlib.Path) -> None:
    _ = tmp
    src = "fn main() -> i32 {\n    let xs: [i32; 4] = [1, 2, 3, 4];\n    xs[4]\n}\n"
    payload = b"".join(
        [
            lsp_frame({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            lsp_frame(
                {
                    "jsonrpc": "2.0",
                    "method": "textDocument/didOpen",
                    "params": {"textDocument": {"uri": "file:///tmp/oob.kr", "text": src}},
                }
            ),
            lsp_frame({"jsonrpc": "2.0", "id": 2, "method": "shutdown"}),
            lsp_frame({"jsonrpc": "2.0", "method": "exit"}),
        ]
    )
    lsp = subprocess.run([KRAIT, "lsp"], input=payload, capture_output=True, check=False)
    if lsp.returncode != 0:
        raise AssertionError(lsp.stderr)
    replies = lsp_messages(lsp.stdout)
    published = next((m for m in replies if m.get("method") == "textDocument/publishDiagnostics"), None)
    if published is None:
        raise AssertionError(replies)
    diags = published.get("params", {}).get("diagnostics") or []
    if not diags or diags[0].get("code") != "K0301":
        raise AssertionError(diags)
    message = diags[0].get("message", "")
    if not message.startswith("false:") or "4 < 4" not in message:
        raise AssertionError(message)


def test_async_map_and_locks(tmp: pathlib.Path) -> None:
    async_src = write_file(
        tmp / "async.kr",
        "async fn answer() -> i32 { 7 }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = answer();\n"
        "    let pinned: PinnedFuture = pin(fut);\n"
        "    if block_on(pinned) == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async", async_src, extra=["--unproved"])

    mapped = tmp / "mapped.bin"
    mapped.write_bytes(b"hello-map")
    map_src = write_file(
        tmp / "map.kr",
        "fn main() -> i32 {\n"
        f"    let s: str = \"{mapped}\";\n"
        "    let m: usize = map_open(s);\n"
        "    if m == 0 { return 1; }\n"
        "    if map_len() < 9 { return 2; }\n"
        "    if map_try_u8(m, 0) != 104 { return 3; }\n"
        "    if map_try_u8(m, 99) != -1 { return 4; }\n"
        "    if write_file(s, \"\") != 0 { return 5; }\n"
        "    if map_try_u8(m, 0) != -1 { return 6; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "map", map_src, extra=["--unproved"])

    locks = write_file(
        tmp / "locks.kr",
        "fn main() -> i32 {\n"
        "    if lock_enter(1) != 0 { return 1; }\n"
        "    if lock_enter(1) == 0 { return 2; }\n"
        "    if lock_leave(1) != 0 { return 3; }\n"
        "    if lock_enter(2) != 0 { return 4; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "locks", locks, extra=["--unproved"])


def test_map_lock_advise_and_direct(tmp: pathlib.Path) -> None:
    mapped = tmp / "mapped.bin"
    mapped.write_bytes(b"hello-map")
    src = write_file(
        tmp / "map_ops.kr",
        "fn main() -> i32 {\n"
        f"    let s: str = \"{mapped}\";\n"
        "    let m: usize = map_open(s);\n"
        "    if m == 0 { return 1; }\n"
        "    let locked: i32 = map_lock();\n"
        "    if locked != 0 && locked != -1 { return 2; }\n"
        "    let advised: i32 = map_advise(0);\n"
        "    if advised != 0 && advised != -1 { return 3; }\n"
        "    if map_advise(9) != -1 { return 4; }\n"
        "    if locked == 0 && map_unlock() != 0 { return 5; }\n"
        "    let got: str = read_direct(s);\n"
        "    if str_len(got) != 9 { return 6; }\n"
        "    if str_byte(got, 0) != 104 { return 7; }\n"
        "    if str_len(read_direct(\"/tmp/krait-no-such-direct.bin\")) != 0 { return 8; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "map_ops", src, extra=["--unproved"])


def test_map_seal_survives_truncate(tmp: pathlib.Path) -> None:
    mapped = tmp / "sealed.bin"
    mapped.write_bytes(b"hello-map")
    src = write_file(
        tmp / "map_seal.kr",
        "fn main() -> i32 {\n"
        f"    let s: str = \"{mapped}\";\n"
        "    let m: usize = map_open(s);\n"
        "    if m == 0 { return 1; }\n"
        "    if map_sealed() != 0 { return 2; }\n"
        "    if map_u8(m, 0) != -1 { return 3; }\n"
        "    let sealed: usize = map_seal();\n"
        "    if sealed == 0 { return 4; }\n"
        "    if map_sealed() != 1 { return 5; }\n"
        "    if map_u8(sealed, 0) != 104 { return 6; }\n"
        "    if write_file(s, \"\") != 0 { return 7; }\n"
        "    if map_u8(sealed, 0) != 104 { return 8; }\n"
        "    if map_try_u8(sealed, 0) != 104 { return 9; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "map_seal", src, extra=["--unproved"])


def test_mapped_slice_try_read_and_sealed_index(tmp: pathlib.Path) -> None:
    mapped = tmp / "slice.bin"
    mapped.write_bytes(b"hello-map")
    src = write_file(
        tmp / "mapped_slice.kr",
        "fn main() -> i32 {\n"
        f"    let path: str = \"{mapped}\";\n"
        "    let opened: usize = map_open(path);\n"
        "    if opened == 0 { return 1; }\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    if slice_len(slice) < 9 { return 2; }\n"
        "    if slice_try_u8(slice, 0) != 104 { return 3; }\n"
        "    if slice_try_u8(slice, 99) != -1 { return 4; }\n"
        "    let sealed: SealedSlice = slice_seal(slice);\n"
        "    if slice_len(sealed) == 0 { return 5; }\n"
        "    if sealed[0] != 104 { return 6; }\n"
        "    if write_file(path, \"\") != 0 { return 7; }\n"
        "    if sealed[0] != 104 { return 8; }\n"
        "    if slice_try_u8(sealed, 0) != 104 { return 9; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "mapped_slice", src, extra=["--unproved"])

    bad = write_file(
        tmp / "mapped_slice_index.kr",
        "fn main() -> i32 {\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    if slice[0] == 0 { 0 } else { 1 }\n"
        "}\n",
    )
    assert_err_contains(
        run_krait("check", bad, "--unproved"),
        "K0201",
        "MappedSlice indexing requires a sealed mapping",
        "unsealed index",
    )


def test_slice_try_copy_and_fault_scope(tmp: pathlib.Path) -> None:
    mapped = tmp / "copy.bin"
    mapped.write_bytes(b"hello-map")
    src = write_file(
        tmp / "slice_copy.kr",
        "fn main() -> i32 {\n"
        f"    let path: str = \"{mapped}\";\n"
        "    let opened: usize = map_open(path);\n"
        "    if opened == 0 { return 1; }\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    let mut dst: Buf = buf_new();\n"
        "    if slice_try_copy(slice, &mut dst) != 0 { return 2; }\n"
        "    if buf_len(&dst) != 9 { return 3; }\n"
        "    if buf_byte(&dst, 0) != 104 { return 4; }\n"
        "    if write_file(path, \"\") != 0 { return 5; }\n"
        "    let mut again: Buf = buf_new();\n"
        "    if slice_try_copy(slice, &mut again) != -1 { return 6; }\n"
        "    if fault_enter() != 0 { return 7; }\n"
        "    if slice_u8(slice, 0) != -1 { return 8; }\n"
        "    if fault_leave() != 1 { return 9; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "slice_copy", src, extra=["--unproved"])

    mapped.write_bytes(b"hello-map")
    abort_src = write_file(
        tmp / "slice_fault.kr",
        "fn main() -> i32 {\n"
        f"    let path: str = \"{mapped}\";\n"
        "    let opened: usize = map_open(path);\n"
        "    if opened == 0 { return 1; }\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    if write_file(path, \"\") != 0 { return 2; }\n"
        "    if slice_u8(slice, 0) < 0 { return 3; }\n"
        "    0\n"
        "}\n",
    )
    c_path = tmp / "slice_fault.c"
    bin_path = tmp / "slice_fault-bin"
    built = run_krait(
        "build",
        abort_src,
        LINK_FLAG,
        *TARGET_ARGS,
        "--unproved",
        "--emit-c",
        str(c_path),
        "-o",
        str(bin_path),
    )
    assert_ok(built, "build slice_fault")
    ran = subprocess.run([str(bin_path)], capture_output=True, check=False)
    if ran.returncode == 0 or b"mapped file fault" not in ran.stderr:
        raise AssertionError(
            f"unscoped fault exit {ran.returncode} stderr={ran.stderr!r}"
        )


def test_slice_try_iter(tmp: pathlib.Path) -> None:
    mapped = tmp / "iter.bin"
    mapped.write_bytes(b"hello-map")
    src = write_file(
        tmp / "slice_iter.kr",
        "fn main() -> i32 {\n"
        f"    let path: str = \"{mapped}\";\n"
        "    let opened: usize = map_open(path);\n"
        "    if opened == 0 { return 1; }\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    if slice_iter(slice) == 0 { return 2; }\n"
        "    let mut n: i32 = 0;\n"
        "    let mut b: i32 = slice_next();\n"
        "    while b >= 0 {\n"
        "        n = n + 1;\n"
        "        b = slice_next();\n"
        "    }\n"
        "    if n != 9 { return 3; }\n"
        "    if b != -2 { return 4; }\n"
        "    if slice_iter(slice) == 0 { return 5; }\n"
        "    if slice_next() != 104 { return 6; }\n"
        "    if write_file(path, \"\") != 0 { return 7; }\n"
        "    if slice_next() != -1 { return 8; }\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "slice_iter", src, extra=["--unproved"])


def test_async_future_requires_block_on(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_future.kr",
        "async fn answer() -> i32 { 7 }\n"
        "fn main() -> i32 { if answer() == 7 { 0 } else { 1 } }\n",
    )
    assert_err_contains(
        run_krait("check", src, "--unproved"),
        "K0201",
        "Future",
    )


def test_async_future_runs_on_block_on(tmp: pathlib.Path) -> None:
    marker = tmp / "async_ran"
    src = write_file(
        tmp / "async_defer.kr",
        "async fn answer() -> i32 {\n"
        f"    write_file(\"{marker}\", \"ran\");\n"
        "    7\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = answer();\n"
        f"    if file_ok(\"{marker}\") != 0 {{ return 1; }}\n"
        "    if block_on(pin(fut)) != 7 { return 2; }\n"
        f"    if file_ok(\"{marker}\") == 0 {{ return 3; }}\n"
        "    0\n"
        "}\n",
    )
    build_and_run(tmp, "async_defer", src, extra=["--unproved"])


def test_async_future_rejects_params_and_plain_block_on(tmp: pathlib.Path) -> None:
    params = write_file(
        tmp / "async_params.kr",
        "async fn answer(n: &[i32; 2]) -> i32 { 1 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_err_contains(
        run_krait("check", params, "--unproved"),
        "K0201",
        "async fn needs integer, bool, float, enum, unit, raw pointer, ref, struct, array, SIMD, mapped slice, str, or Buf parameters",
    )
    plain = write_file(
        tmp / "async_plain.kr",
        "fn main() -> i32 { if block_on(7) == 7 { 0 } else { 1 } }\n",
    )
    assert_err_contains(
        run_krait("check", plain, "--unproved"),
        "K0201",
        "block_on needs a PinnedFuture",
    )


def test_async_future_requires_pin(tmp: pathlib.Path) -> None:
    unpinned = write_file(
        tmp / "async_unpinned.kr",
        "async fn answer() -> i32 { 7 }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = answer();\n"
        "    if block_on(fut) == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    assert_err_contains(
        run_krait("check", unpinned, "--unproved"),
        "K0201",
        "block_on needs a PinnedFuture",
    )
    moved = write_file(
        tmp / "async_moved_pin.kr",
        "async fn answer() -> i32 { 7 }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = answer();\n"
        "    let pinned: PinnedFuture = pin(fut);\n"
        "    let other: PinnedFuture = pinned;\n"
        "    if block_on(pinned) == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    assert_err_contains(
        run_krait("check", moved, "--unproved"),
        "K0501",
        "pinned",
    )


def test_async_future_captures_i32_args(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_args.kr",
        "async fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    let mut n: i32 = 3;\n"
        "    let fut: Future = add(n, 4);\n"
        "    n = 9;\n"
        "    if block_on(pin(fut)) == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_args", src, extra=["--unproved"])


def test_async_future_bool_and_usize_results(tmp: pathlib.Path) -> None:
    flag = write_file(
        tmp / "async_bool.kr",
        "async fn ready() -> bool { true }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = ready();\n"
        "    if block_on(pin(fut)) { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_bool", flag, extra=["--unproved"])
    wide = write_file(
        tmp / "async_usize.kr",
        "async fn wide() -> usize {\n"
        "    let n: usize = 2000000000 as usize;\n"
        "    n + n\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = wide();\n"
        "    let got: usize = block_on(pin(fut));\n"
        "    let expect: usize = 2000000000 as usize;\n"
        "    if got == expect + expect { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_usize", wide, extra=["--unproved"])
    mixed = write_file(
        tmp / "async_mixed.kr",
        "async fn pick(flag: bool, n: usize) -> usize {\n"
        "    if flag { n } else { 0 as usize }\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let mut n: usize = 2000000000 as usize;\n"
        "    n = n + n;\n"
        "    let fut: Future = pick(true, n);\n"
        "    n = 1 as usize;\n"
        "    let got: usize = block_on(pin(fut));\n"
        "    let expect: usize = 2000000000 as usize;\n"
        "    if got == expect + expect { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_mixed", mixed, extra=["--unproved"])
    text = write_file(
        tmp / "async_str.kr",
        "async fn echo(s: str) -> str { s }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = echo(\"hello\");\n"
        "    let got: str = block_on(pin(fut));\n"
        "    if str_len(got) == 5 && str_byte(got, 0) == 104 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_str", text, extra=["--unproved"])
    buf = write_file(
        tmp / "async_buf.kr",
        "async fn echo(b: Buf) -> Buf { b }\n"
        "async fn make() -> Buf {\n"
        "    let mut b: Buf = buf_new();\n"
        "    buf_push(&mut b, 9);\n"
        "    b\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let mut src: Buf = buf_new();\n"
        "    buf_push(&mut src, 7);\n"
        "    let fut: Future = echo(src);\n"
        "    let got: Buf = block_on(pin(fut));\n"
        "    let made: Future = make();\n"
        "    let out: Buf = block_on(pin(made));\n"
        "    if buf_len(&got) == 1 && buf_byte(&got, 0) == 7 && buf_len(&out) == 1 && buf_byte(&out, 0) == 9 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_buf", buf, extra=["--unproved"])
    moved = write_file(
        tmp / "async_buf_moved.kr",
        "async fn echo(b: Buf) -> Buf { b }\n"
        "fn main() -> i32 {\n"
        "    let b: Buf = buf_new();\n"
        "    let fut: Future = echo(b);\n"
        "    if buf_len(&b) == 0 { 0 } else { 1 }\n"
        "}\n",
    )
    assert_err_contains(run_krait("check", moved, "--unproved"), "K0501")
    wide = write_file(
        tmp / "async_i64.kr",
        "async fn add(a: i64, b: u8) -> i64 { a + (b as i64) }\n"
        "fn main() -> i32 {\n"
        "    let n: i64 = 2000000000 as i64;\n"
        "    let fut: Future = add(n + n, 7 as u8);\n"
        "    let got: i64 = block_on(pin(fut));\n"
        "    if got == n + n + 7 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_i64", wide, extra=["--unproved"])
    floats = write_file(
        tmp / "async_float.kr",
        "async fn scale(x: f32, y: f64) -> f64 { (x.to::<f64>()) + y }\n"
        "async fn half(x: f32) -> f32 { x }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = scale(1.5, 2.5);\n"
        "    let got: f64 = block_on(pin(fut));\n"
        "    let part: Future = half(1.5);\n"
        "    let kept: f32 = block_on(pin(part));\n"
        "    if got == 4.0 && kept == 1.5 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_float", floats, extra=["--unproved"])
    reduced = write_file(
        tmp / "async_reduced.kr",
        "async fn echo_bf16(x: bf16) -> bf16 { x }\n"
        "async fn echo_f16(x: f16) -> f16 { x }\n"
        "async fn echo_fp8(x: fp8_e4m3) -> fp8_e4m3 { x }\n"
        "fn main() -> i32 {\n"
        "    let a: bf16 = 1.0;\n"
        "    let fut: Future = echo_bf16(a);\n"
        "    let got: bf16 = block_on(pin(fut));\n"
        "    let b: f16 = 1.0;\n"
        "    let mid: Future = echo_f16(b);\n"
        "    let kept: f16 = block_on(pin(mid));\n"
        "    let c: fp8_e4m3 = 1.0;\n"
        "    let last: Future = echo_fp8(c);\n"
        "    let held: fp8_e4m3 = block_on(pin(last));\n"
        "    if got.to::<f32>() == 1.0 && kept.to::<f32>() == 1.0 && held.to::<f32>() == 1.0 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_reduced", reduced, extra=["--unproved"])
    painted = write_file(
        tmp / "async_enum.kr",
        "enum Color { Red, Blue }\n"
        "async fn paint(c: Color) -> Color { c }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = paint(Color::Blue);\n"
        "    let got: Color = block_on(pin(fut));\n"
        "    match got {\n"
        "        Color::Blue => 0,\n"
        "        _ => 1,\n"
        "    }\n"
        "}\n",
    )
    build_and_run(tmp, "async_enum", painted, extra=["--unproved"])
    unit = write_file(
        tmp / "async_unit.kr",
        "fn mark() -> () { print_i32(1); }\n"
        "async fn nop() -> () { mark(); }\n"
        "async fn take(u: ()) -> i32 { 4 }\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = nop();\n"
        "    block_on(pin(fut));\n"
        "    let got: Future = take(mark());\n"
        "    if block_on(pin(got)) == 4 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_unit", unit, extra=["--unproved"])
    ptrs = write_file(
        tmp / "async_ptr.kr",
        "async fn echo(p: *const i32) -> *const i32 { p }\n"
        "async fn tag(p: *mut bf16) -> i32 { 5 }\n"
        "fn main() -> i32 {\n"
        "    let p: *const i32 = 0 as *const i32;\n"
        "    let fut: Future = echo(p);\n"
        "    let got: *const i32 = block_on(pin(fut));\n"
        "    let q: *mut bf16 = 0 as *mut bf16;\n"
        "    let mid: Future = tag(q);\n"
        "    if as_addr(got) == as_addr(p) && block_on(pin(mid)) == 5 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_ptr", ptrs, extra=["--unproved"])
    arr_ptr = write_file(
        tmp / "async_arr_ptr.kr",
        "async fn bad(p: *const [i32; 2]) -> i32 { 0 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_err_contains(
        run_krait("check", arr_ptr, "--unproved"),
        "K0201",
        "async fn needs integer, bool, float, enum, unit, raw pointer, ref, struct, array, SIMD, mapped slice, str, or Buf parameters",
    )
    bad = write_file(
        tmp / "async_tensor.kr",
        "async fn name(t: Tensor<f32, [2]>) -> i32 { 0 }\n"
        "fn main() -> i32 { 0 }\n",
    )
    assert_err_contains(
        run_krait("check", bad, "--unproved"),
        "K0201",
        "async fn needs integer, bool, float, enum, unit, raw pointer, ref, struct, array, SIMD, mapped slice, str, or Buf parameters",
    )


def simd_runtime_sources() -> tuple[str, str]:
    runtime = "selfhost/rt_amd64.s"
    if TARGET_ARGS[-1:] == ["darwin-arm64"]:
        runtime = "selfhost/rt_darwin.c"
    elif TARGET_ARGS[-1:] == ["linux-arm64"]:
        runtime = "selfhost/rt_arm64.s"
    stub = (
        "typedef struct { int e[4]; } Kv_1_4;\n"
        "Kv_1_4 seed_simd(void) {\n"
        "    Kv_1_4 v;\n"
        "    v.e[0] = 7;\n"
        "    v.e[1] = 0;\n"
        "    v.e[2] = 0;\n"
        "    v.e[3] = 0;\n"
        "    return v;\n"
        "}\n"
        "int simd_lane0(Kv_1_4 v) { return v.e[0]; }\n"
    )
    return runtime, stub


def test_async_simd_params_and_results(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_simd.kr",
        "extern \"C\" {\n"
        "    fn seed_simd() -> Simd<i32, 4>\n"
        "    fn simd_lane0(v: Simd<i32, 4>) -> i32\n"
        "}\n"
        "async fn echo(v: Simd<i32, 4>) -> Simd<i32, 4> { v }\n"
        "async fn widen(v: Simd<i32, 4>) -> Simd<f32, 4> { v.cast::<f32>() }\n"
        "fn main() -> i32 {\n"
        "    let v: Simd<i32, 4> = seed_simd();\n"
        "    let fut: Future = echo(v);\n"
        "    let got: Simd<i32, 4> = block_on(pin(fut));\n"
        "    let wide: Future = widen(got);\n"
        "    let out: Simd<f32, 4> = block_on(pin(wide));\n"
        "    let back: Simd<i32, 4> = out.cast::<i32>();\n"
        "    if simd_lane0(back) == 7 { 0 } else { 1 }\n"
        "}\n",
    )
    c_path = tmp / "async_simd.c"
    built = run_krait(
        "build",
        src,
        "--unproved",
        "--dynamic",
        *TARGET_ARGS,
        "--emit-c",
        str(c_path),
        "-o",
        str(tmp / "async_simd-unused"),
    )
    if not c_path.is_file():
        raise AssertionError(built.stderr or built.stdout or "missing emitted C")
    runtime, stub = simd_runtime_sources()
    stub_path = tmp / "simd_stub.c"
    stub_path.write_text(stub, encoding="utf-8")
    rt_path = pathlib.Path(str(c_path) + ".rt.c")
    if not rt_path.is_file():
        raise AssertionError("missing emitted runtime C")
    bin_path = tmp / "async_simd-bin"
    link_cmd = [
        "clang",
        str(c_path),
        str(stub_path),
        str(rt_path),
        runtime,
        "selfhost/rt_map.c",
        "selfhost/rt_async.c",
        "-lpthread",
        "-lm",
        "-o",
        str(bin_path),
    ]
    if sys.platform.startswith("linux"):
        link_cmd[1:1] = ["-static", "-fuse-ld=lld"]
        link_cmd.insert(-2, "-ldl")
    linked = subprocess.run(
        link_cmd,
        cwd=pathlib.Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=False,
    )
    if linked.returncode != 0:
        raise AssertionError(linked.stderr or linked.stdout)
    ran = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(
            f"async_simd exited {ran.returncode}\nstdout={ran.stdout}\nstderr={ran.stderr}"
        )


def test_async_array_params_and_results(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_array.kr",
        "async fn bump(xs: [i32; 2]) -> [i32; 2] {\n"
        "    [xs[0] + 1, xs[1] + 2]\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = bump([3, 4]);\n"
        "    let got: [i32; 2] = block_on(pin(fut));\n"
        "    if got[0] == 4 && got[1] == 6 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_array", src, extra=["--unproved"])


def test_async_struct_params_and_results(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "async_struct.kr",
        "struct Point { x: i32, y: i32 }\n"
        "async fn shift(p: Point) -> Point {\n"
        "    Point { x: p.x + 1, y: p.y + 2 }\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let fut: Future = shift(Point { x: 3, y: 4 });\n"
        "    let got: Point = block_on(pin(fut));\n"
        "    if got.x == 4 && got.y == 6 { 0 } else { 1 }\n"
        "}\n",
    )
    build_and_run(tmp, "async_struct", src, extra=["--unproved"])


def test_llvm_file_module(tmp: pathlib.Path) -> None:
    write_file(tmp / "outer.kr", "fn one() -> i32 { 1 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod outer;\nfn main() -> i32 { if outer::one() == 1 { 0 } else { 1 } }\n",
    )
    ll_path = tmp / "main.ll"
    proc = run_krait("build", main, "--unproved", "--emit-llvm-direct", "-o", str(ll_path))
    assert_ok(proc, "llvm module")
    text = ll_path.read_text(encoding="utf-8")
    if "define " not in text or "@main(" not in text:
        raise AssertionError(text[:400])
    _ = LINK_FLAG
