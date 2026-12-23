"""Runtime I/O, Buf growth, print allocation, and spawn tests.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import os
import pathlib
import platform
import re
import subprocess
import sys

from harness import KRAIT, LINK_FLAG, ROOT, TARGET_ARGS, write_file


def host_link_flag() -> str:
    if os.environ.get("KRAIT_TEST_LINK"):
        return LINK_FLAG
    if sys.platform == "darwin":
        return "--dynamic"
    return LINK_FLAG


def maxrss_kb(raw: int) -> int:
    if sys.platform == "darwin":
        return raw // 1024
    return raw


def build_runtime_bin(
    tmp: pathlib.Path,
    name: str,
    src: str,
    extra: list[str] | None = None,
) -> tuple[pathlib.Path, pathlib.Path]:
    src_path = write_file(tmp / f"{name}.kr", src)
    c_path = tmp / f"{name}.c"
    bin_path = tmp / f"{name}-bin"
    flags = ["--unproved", *(extra or [])]
    if "--debug" not in flags and "--release" not in flags:
        flags.append("--debug")
    built = subprocess.run(
        [
            KRAIT,
            "build",
            src_path,
            *flags,
            host_link_flag(),
            *TARGET_ARGS,
            "--emit-c",
            str(c_path),
            "-o",
            str(bin_path),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if built.returncode != 0:
        raise AssertionError(
            f"build {name} failed (exit {built.returncode})\n"
            f"stdout={built.stdout}\nstderr={built.stderr}"
        )
    return bin_path, c_path


def run_bin(
    bin_path: pathlib.Path,
    cwd: pathlib.Path | None = None,
    stdout: int | None = subprocess.PIPE,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(bin_path)],
        cwd=cwd,
        text=True,
        stdout=stdout,
        stderr=subprocess.PIPE,
        check=False,
    )


def measure_maxrss_kb(bin_path: pathlib.Path, cwd: pathlib.Path) -> tuple[int, int]:
    proc = subprocess.Popen(
        [str(bin_path)],
        cwd=cwd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _pid, status, usage = os.wait4(proc.pid, 0)
    rc = os.waitstatus_to_exitcode(status)
    return rc, maxrss_kb(int(usage.ru_maxrss))


def krait_path(path: pathlib.Path) -> str:
    text = str(path)
    if '"' in text or "\\" in text:
        raise AssertionError(f"path is not a safe Krait string: {text}")
    return text


def payload_bytes(n: int) -> bytes:
    return bytes((i * 131 + 17) % 256 for i in range(n))


def read_expect_src(path: str, n: int, first: int, last: int, mid: int) -> str:
    mid_i = 0 if n == 0 else n // 2
    return (
        "fn main() -> i32 {\n"
        f'    let s: str = read_file("{path}");\n'
        "    let n: usize = str_len(s);\n"
        f"    if n != {n} {{ return 1; }}\n"
        f"    if n == 0 {{ return 0; }}\n"
        f"    if str_byte(s, 0) != {first} {{ return 2; }}\n"
        f"    if str_byte(s, n - 1) != {last} {{ return 3; }}\n"
        f"    if str_byte(s, {mid_i}) != {mid} {{ return 4; }}\n"
        "    0\n"
        "}\n"
    )


def test_runtime_read_file_boundaries(tmp: pathlib.Path) -> None:
    missing = tmp / "missing.bin"
    empty = tmp / "empty.bin"
    empty.write_bytes(b"")
    cases = {
        "one": payload_bytes(1),
        "n4095": payload_bytes(4095),
        "n4096": payload_bytes(4096),
        "n4097": payload_bytes(4097),
        "mib": payload_bytes(1_048_576),
    }
    paths = {"empty": empty, **{name: tmp / f"{name}.bin" for name in cases}}
    for name, data in cases.items():
        paths[name].write_bytes(data)

    missing_src = (
        "fn main() -> i32 {\n"
        f'    let s: str = read_file("{krait_path(missing)}");\n'
        "    if str_len(s) == 0 { 0 } else { 1 }\n"
        "}\n"
    )
    missing_bin, _ = build_runtime_bin(tmp, "read_missing", missing_src)
    missing_ran = run_bin(missing_bin)
    if missing_ran.returncode != 0:
        raise AssertionError(
            f"missing file should yield empty str, exit {missing_ran.returncode}\n"
            f"{missing_ran.stderr}"
        )

    empty_bin, _ = build_runtime_bin(
        tmp, "read_empty", read_expect_src(krait_path(empty), 0, 0, 0, 0)
    )
    empty_ran = run_bin(empty_bin)
    if empty_ran.returncode != 0:
        raise AssertionError(f"empty file read failed: {empty_ran.returncode}")

    for name, data in cases.items():
        n = len(data)
        src = read_expect_src(
            krait_path(paths[name]),
            n,
            data[0],
            data[-1],
            data[n // 2],
        )
        bin_path, _ = build_runtime_bin(tmp, f"read_{name}", src)
        ran = run_bin(bin_path)
        if ran.returncode != 0:
            raise AssertionError(
                f"read_file {name} ({n} bytes) failed with {ran.returncode}\n{ran.stderr}"
            )


def test_runtime_read_file_mib_rss(tmp: pathlib.Path) -> None:
    blob = tmp / "mib.bin"
    blob.write_bytes(payload_bytes(1_048_576))
    src = (
        "fn main() -> i32 {\n"
        f'    let s: str = read_file("{krait_path(blob)}");\n'
        "    if str_len(s) == 1048576 { 0 } else { 1 }\n"
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "read_mib_rss", src, extra=["--release"])
    rc, rss = measure_maxrss_kb(bin_path, tmp)
    if rc != 0:
        raise AssertionError(f"1 MiB read_file exited {rc}")
    # Quadratic main measured ~528 MiB. GitHub linux-amd64 reported 40672 KiB
    # after the fix, so keep the budget well below the old peak and above
    # runner baseline RSS.
    if rss >= 64 * 1024:
        raise AssertionError(
            f"1 MiB read_file peak RSS {rss} KiB exceeds 64 MiB budget"
        )


def buf_growth_src(n: int) -> str:
    return (
        "fn main() -> i32 {\n"
        "    let mut b: Buf = buf_new();\n"
        "    let mut i: usize = 0;\n"
        f"    while i < {n} {{\n"
        "        buf_push(&mut b, (i % 256) as u8);\n"
        "        i = i + 1;\n"
        "    }\n"
        f"    if buf_len(&b) != {n} {{ return 1; }}\n"
        "    i = 0;\n"
        "    let mut bad: i32 = 0;\n"
        f"    while i < {n} {{\n"
        "        if buf_byte(&b, i) != ((i % 256) as u8) {\n"
        "            bad = 1;\n"
        "        }\n"
        "        i = i + 1;\n"
        "    }\n"
        "    if bad == 0 { 0 } else { 2 }\n"
        "}\n"
    )


def test_runtime_buf_push_growth(tmp: pathlib.Path) -> None:
    for n in (0, 1, 8, 9, 16, 17, 10000):
        bin_path, _ = build_runtime_bin(tmp, f"buf_grow_{n}", buf_growth_src(n))
        ran = run_bin(bin_path)
        if ran.returncode != 0:
            raise AssertionError(
                f"buf_push growth n={n} failed with {ran.returncode}\n{ran.stderr}"
            )


def test_runtime_buf_push_null_fails_loudly(tmp: pathlib.Path) -> None:
    src = (
        "fn main() -> i32 {\n"
        "    let mut b: Buf = buf_from_addr(0);\n"
        "    buf_push(&mut b, 1);\n"
        "    0\n"
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "buf_null", src)
    ran = run_bin(bin_path)
    if ran.returncode == 0:
        raise AssertionError("buf_push on a null Buf must fail loudly, not return 0")
    err = ran.stderr.lower()
    if "buf_push" not in err:
        raise AssertionError(f"null buf_push stderr should mention buf_push:\n{ran.stderr}")


def test_runtime_buf_push_overflow_fails_loudly(tmp: pathlib.Path) -> None:
    src = (
        "fn pow63() -> usize {\n"
        "    let mut x: usize = 1;\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 63 {\n"
        "        x = x + x;\n"
        "        i = i + 1;\n"
        "    }\n"
        "    x\n"
        "}\n"
        "fn main() -> i32 {\n"
        "    let mut b: Buf = buf_new();\n"
        "    let obj: usize = mem_load_usize(as_addr(&mut b));\n"
        "    let cap: usize = pow63();\n"
        "    mem_store_usize(obj + 8, cap);\n"
        "    mem_store_usize(obj + 16, cap);\n"
        "    buf_push(&mut b, 1);\n"
        "    0\n"
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "buf_overflow", src)
    ran = run_bin(bin_path)
    if ran.returncode == 0:
        raise AssertionError("buf_push overflow must fail loudly, not drop the byte")
    err = ran.stderr.lower()
    if "buf_push" not in err:
        raise AssertionError(
            f"overflow buf_push stderr should mention buf_push:\n{ran.stderr}"
        )


def test_runtime_print_i32_outputs(tmp: pathlib.Path) -> None:
    src = (
        "fn main() -> i32 {\n"
        "    print_i32(0);\n"
        "    print_i32(1);\n"
        "    print_i32(0 - 1);\n"
        "    print_i32(42);\n"
        "    print_i32(2147483647);\n"
        "    print_i32((0 - 2147483647) - 1);\n"
        "    0\n"
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "print_vals", src)
    ran = run_bin(bin_path)
    expected = "0\n1\n-1\n42\n2147483647\n-2147483648\n"
    if ran.returncode != 0 or ran.stdout != expected:
        raise AssertionError(
            f"print_i32 output mismatch exit={ran.returncode}\n"
            f"stdout={ran.stdout!r}\nstderr={ran.stderr}"
        )


def test_runtime_print_i32_does_not_advance_heap(tmp: pathlib.Path) -> None:
    src = (
        "fn main() -> i32 {\n"
        "    let before: usize = mem_load_usize(anchor());\n"
        "    let mut i: i32 = 0;\n"
        "    while i < 10000 {\n"
        "        print_i32(42);\n"
        "        print_i32((0 - 2147483647) - 1);\n"
        "        i = i + 1;\n"
        "    }\n"
        "    let after: usize = mem_load_usize(anchor());\n"
        "    if after == before { 0 } else { 1 }\n"
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "print_heap", src)
    ran = run_bin(bin_path, stdout=subprocess.DEVNULL)
    if ran.returncode != 0:
        raise AssertionError(
            "print_i32/print_min advanced the bump cursor or failed\n"
            f"exit={ran.returncode}\nstderr={ran.stderr}"
        )


def runtime_c(c_path: pathlib.Path) -> str:
    rt = pathlib.Path(str(c_path) + ".rt.c")
    if not rt.is_file():
        raise AssertionError(f"missing emitted runtime C {rt}")
    return rt.read_text(encoding="utf-8")


def extract_fn(src: str, sig: str) -> str:
    start = 0
    found = -1
    while True:
        i = src.find(sig, start)
        if i < 0:
            break
        brace = src.find("{", i)
        semi = src.find(";", i)
        if brace >= 0 and (semi < 0 or brace < semi):
            found = i
            break
        start = i + 1
    if found < 0:
        raise AssertionError(f"missing {sig} definition in emitted runtime C")
    start = found
    brace = src.find("{", start)
    depth = 0
    for i, ch in enumerate(src[brace:], start=brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start : i + 1]
    raise AssertionError(f"unterminated {sig}")


def test_runtime_emitted_c_alloc_and_scratch(tmp: pathlib.Path) -> None:
    src = (
        "fn main() -> i32 {\n"
        '    eprint_str("buf_push");\n'
        "    print_i32(1);\n"
        "    let s: str = read_file(\"examples/add.kr\");\n"
        "    if str_len(s) == 0 { 1 } else { 0 }\n"
        "}\n"
    )
    _bin, c_path = build_runtime_bin(tmp, "emit_rt", src, extra=["--release"])
    user_c = c_path.read_text(encoding="utf-8")
    if "static unsigned char kstr_" not in user_c:
        raise AssertionError("string literal was not emitted as static kstr_ storage")
    rt = runtime_c(c_path)
    print_i32 = extract_fn(rt, "void krait_print_i32(")
    print_min = extract_fn(rt, "void print_min(")
    read_file = extract_fn(rt, "void* krait_read_file(")
    buf_new = extract_fn(rt, "void* krait_buf_new(")
    grow_buf = extract_fn(rt, "int grow_buf(")
    if "alloc(" in print_i32 or "alloc(" in print_min:
        raise AssertionError("print_i32/print_min still allocate heap scratch")
    scratch = extract_fn(rt, "unsigned long digit_scratch(")
    if "digit_scratch" not in print_i32 or "krait_anchor" not in scratch:
        raise AssertionError("print_i32 should reuse anchor scratch")
    if "40" not in scratch:
        raise AssertionError("digit scratch should start at anchor()+40")
    if "alloc(1024)" in read_file:
        raise AssertionError("read_file still uses a 1024-byte temp buffer")
    if "4096" not in read_file:
        raise AssertionError("read_file should start with a 4096-byte doubling buffer")
    if "obj == 0" not in buf_new:
        raise AssertionError("buf_new must check alloc failure")
    double_at = grow_buf.find("mul_u64")
    add_at = grow_buf.find("add_u64(cap, cap)")
    if add_at >= 0 and (double_at < 0 or add_at < double_at):
        double_at = add_at
    guard_at = grow_buf.find("return 1")
    if double_at >= 0 and (guard_at < 0 or guard_at > double_at):
        raise AssertionError("grow_buf doubles capacity before an overflow guard")


def push_cstr_helpers() -> str:
    return (
        "fn push_cstr(b: &mut Buf, s: str) {\n"
        "    let mut i: usize = 0;\n"
        "    while i < str_len(s) {\n"
        "        buf_push(b, str_byte(s, i));\n"
        "        i = i + 1;\n"
        "    }\n"
        "    buf_push(b, 0);\n"
        "}\n"
    )


def host_runtime_sources() -> list[pathlib.Path]:
    """Host-OS/arch runtime files used by the linker (never hardcode amd64 on Darwin)."""
    mach = platform.machine()
    if sys.platform == "darwin":
        return [ROOT / "selfhost" / "rt_darwin.c"]
    if mach in ("arm64", "aarch64"):
        return [ROOT / "selfhost" / "rt_arm64.s"]
    return [ROOT / "selfhost" / "rt_amd64.s"]


def asm_or_c_fn_body(text: str, name: str) -> str:
    """Return the body of `name` from assembly or C runtime sources."""
    c_sig = f"int {name}("
    c_at = text.find(c_sig)
    if c_at >= 0:
        return extract_fn(text, c_sig)
    label = f"{name}:"
    start = text.find(label)
    if start < 0:
        raise AssertionError(f"missing {name} in runtime source")
    rest = text[start + len(label) :]
    end_markers = [
        rest.find("\n.globl "),
        rest.find("\n.bss"),
        rest.find("\n.data"),
        rest.find("\n.text"),
    ]
    ends = [m for m in end_markers if m >= 0]
    end = min(ends) if ends else len(rest)
    return rest[:end]


def test_runtime_sys_spawn_path_exit_missing(tmp: pathlib.Path) -> None:
    src = (
        push_cstr_helpers()
        + "fn main() -> i32 {\n"
        "    let mut empty: Buf = buf_new();\n"
        '    let st_true: i32 = exec("true", &empty);\n'
        "    if st_true != 0 { return 10; }\n"
        "    let mut a42: Buf = buf_new();\n"
        '    push_cstr(&mut a42, "-c");\n'
        '    push_cstr(&mut a42, "exit 42");\n'
        '    let st42: i32 = exec("/bin/sh", &a42);\n'
        "    if st42 != 42 { return 11; }\n"
        '    let stmiss: i32 = exec("krait_missing_executable_zzz", &empty);\n'
        "    if stmiss != 127 { return 12; }\n"
        "    0\n"
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "spawn_path_exit", src)
    ran = run_bin(bin_path)
    if ran.returncode != 0:
        raise AssertionError(
            f"spawn path/exit/missing failed exit={ran.returncode}\n{ran.stderr}"
        )


def test_runtime_sys_spawn_signal_returns_one(tmp: pathlib.Path) -> None:
    """krait_sys_spawn maps signal death to 1 (unlike test_os__krait_sh)."""
    src = (
        push_cstr_helpers()
        + "fn main() -> i32 {\n"
        "    let mut args: Buf = buf_new();\n"
        '    push_cstr(&mut args, "-c");\n'
        '    push_cstr(&mut args, "kill -TERM $$");\n'
        '    exec("/bin/sh", &args)\n'
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "spawn_signal", src)
    ran = run_bin(bin_path)
    if ran.returncode != 1:
        raise AssertionError(
            f"signal death must map to exit 1, got {ran.returncode}\n{ran.stderr}"
        )


def test_runtime_sys_spawn_inherits_environ(tmp: pathlib.Path) -> None:
    src = (
        push_cstr_helpers()
        + "fn main() -> i32 {\n"
        "    let mut args: Buf = buf_new();\n"
        '    push_cstr(&mut args, "-c");\n'
        '    push_cstr(&mut args, "test x$KRAIT_SPAWN_ENV = xspawn-ok");\n'
        '    exec("/bin/sh", &args)\n'
        "}\n"
    )
    bin_path, _ = build_runtime_bin(tmp, "spawn_env", src)
    env = os.environ.copy()
    env["KRAIT_SPAWN_ENV"] = "spawn-ok"
    ok = subprocess.run(
        [str(bin_path)],
        cwd=tmp,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    if ok.returncode != 0:
        raise AssertionError(
            f"spawn should inherit environ, got {ok.returncode}\n{ok.stderr}"
        )
    env["KRAIT_SPAWN_ENV"] = "wrong"
    bad = subprocess.run(
        [str(bin_path)],
        cwd=tmp,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    if bad.returncode == 0:
        raise AssertionError("spawn child saw unexpected KRAIT_SPAWN_ENV value")


def test_runtime_sys_spawn_uses_posix_spawnp(tmp: pathlib.Path) -> None:
    """Static guard: every backend spawn path uses posix_spawnp, not fork."""
    _ = tmp
    paths = [
        ROOT / "selfhost" / "rt_arm64.s",
        ROOT / "selfhost" / "rt_amd64.s",
        ROOT / "selfhost" / "rt_darwin.c",
    ]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        if "posix_spawnp" not in text:
            raise AssertionError(f"{path.name} must reference posix_spawnp")
        body = asm_or_c_fn_body(text, "krait_sys_spawn")
        if "posix_spawnp" not in body:
            raise AssertionError(f"{path.name} krait_sys_spawn must call posix_spawnp")
        # Reject fork in the spawn body (C fork(), asm bl fork / call fork).
        if re.search(r"\bfork\b", body):
            raise AssertionError(f"{path.name} krait_sys_spawn must not call fork")
        # Linux amd64 raw fork is syscall 57; keep the check scoped to spawn.
        if path.name == "rt_amd64.s":
            if re.search(r"\$57\b", body) or re.search(r"\b57,\s*%eax\b", body):
                raise AssertionError(
                    "rt_amd64.s krait_sys_spawn must not use syscall 57 (fork)"
                )
        # Header comments on the asm backends should match the implementation.
        if path.suffix == ".s" and "posix_spawnp" not in text.splitlines()[2]:
            raise AssertionError(
                f"{path.name} header comment should say posix_spawnp, not fork/exec"
            )


def test_runtime_sys_spawn_shared_pic_links(tmp: pathlib.Path) -> None:
    """posix_spawnp + environ must link under -shared -fPIC on the host."""
    runtime = host_runtime_sources()[0]
    src = tmp / "spawn_pic.c"
    src.write_text(
        "int krait_sys_spawn(unsigned long, unsigned long);\n"
        "int spawn_probe(unsigned long path, unsigned long argv) {\n"
        "    return krait_sys_spawn(path, argv);\n"
        "}\n",
        encoding="utf-8",
    )
    out = tmp / "spawn_pic.so"
    cmd = ["clang", "-shared", "-fPIC", str(src), str(runtime), "-o", str(out)]
    linked = subprocess.run(
        cmd,
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if linked.returncode != 0:
        raise AssertionError(
            f"shared -fPIC link with {runtime.name} failed\n"
            f"stdout={linked.stdout}\nstderr={linked.stderr}"
        )
    if not out.is_file():
        raise AssertionError(f"missing shared object {out}")


def write_exec(path: pathlib.Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def spawn_exit_src(path: str, extra_args: list[str] | None = None) -> str:
    """Krait program that execs `path` and returns the spawn status."""
    lines = [
        push_cstr_helpers(),
        "fn main() -> i32 {",
        "    let mut args: Buf = buf_new();",
    ]
    for arg in extra_args or []:
        if '"' in arg or "\\" in arg:
            raise AssertionError(f"arg is not a safe Krait string: {arg}")
        lines.append(f'    push_cstr(&mut args, "{arg}");')
    if '"' in path or "\\" in path:
        raise AssertionError(f"path is not a safe Krait string: {path}")
    lines.append(f'    exec("{path}", &args)')
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def run_spawn_expect(
    tmp: pathlib.Path,
    name: str,
    path: str,
    expect: int,
    extra_args: list[str] | None = None,
    cwd: pathlib.Path | None = None,
    env: dict[str, str] | None = None,
) -> None:
    src = spawn_exit_src(path, extra_args)
    bin_path, _ = build_runtime_bin(tmp, name, src)
    ran = subprocess.run(
        [str(bin_path)],
        cwd=cwd if cwd is not None else tmp,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    if ran.returncode != expect:
        raise AssertionError(
            f"{name}: exec({path!r}) expected {expect}, got {ran.returncode}\n"
            f"stderr={ran.stderr}"
        )


def test_runtime_sys_spawn_noshebang_enoexec(tmp: pathlib.Path) -> None:
    """posix_spawnp ENOEXEC must fall back to /bin/sh like execvp (main ABI)."""
    noshebang = tmp / "noshebang.sh"
    write_exec(noshebang, "exit 31\n")
    text_args = tmp / "text_args.sh"
    write_exec(text_args, "exit $1\n")
    empty = tmp / "empty_exec"
    empty.write_bytes(b"")
    empty.chmod(0o755)
    shebang = tmp / "shebang.sh"
    write_exec(shebang, "#!/bin/sh\nexit 33\n")

    run_spawn_expect(tmp, "enoexec_abs", krait_path(noshebang), 31)
    run_spawn_expect(
        tmp, "enoexec_dot", "./noshebang.sh", 31, cwd=tmp
    )
    run_spawn_expect(
        tmp, "enoexec_args", krait_path(text_args), 44, extra_args=["44"]
    )
    run_spawn_expect(tmp, "enoexec_empty", krait_path(empty), 0)
    run_spawn_expect(tmp, "enoexec_shebang", krait_path(shebang), 33)

    # Directory and non-executable paths stay 127.
    run_spawn_expect(tmp, "enoexec_dir", krait_path(tmp), 127)
    noexec = tmp / "not_exec.sh"
    noexec.write_text("exit 9\n", encoding="utf-8")
    noexec.chmod(0o644)
    run_spawn_expect(tmp, "enoexec_eacces", krait_path(noexec), 127)


def test_runtime_sys_spawn_noshebang_path_lookup(tmp: pathlib.Path) -> None:
    """Bare PATH name without #! must resolve and pass the script path to /bin/sh."""
    bindir = tmp / "pathbin"
    bindir.mkdir()
    script = bindir / "krait_noshebang_path"
    write_exec(script, "exit $1\n")
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    run_spawn_expect(
        tmp,
        "enoexec_path",
        "krait_noshebang_path",
        44,
        extra_args=["44"],
        env=env,
    )

    # A directory with the same name earlier on PATH must be skipped.
    dir1 = tmp / "pathdir1"
    dir2 = tmp / "pathdir2"
    dir1.mkdir()
    dir2.mkdir()
    shadow = dir1 / "krait_noshebang_shadow"
    shadow.mkdir()
    shadow.chmod(0o755)
    write_exec(dir2 / "krait_noshebang_shadow", "exit $1\n")
    env_shadow = os.environ.copy()
    env_shadow["PATH"] = (
        str(dir1) + os.pathsep + str(dir2) + os.pathsep + env_shadow.get("PATH", "")
    )
    run_spawn_expect(
        tmp,
        "enoexec_path_dir_shadow",
        "krait_noshebang_shadow",
        44,
        extra_args=["44"],
        env=env_shadow,
    )


def test_runtime_sys_spawn_noshebang_empty_path(tmp: pathlib.Path) -> None:
    """PATH='' and empty ':' components mean '.'; only unset PATH uses /bin:/usr/bin."""
    cwd = tmp / "empty_path_cwd"
    cwd.mkdir()
    write_exec(cwd / "krait_empty_path_script", "exit $1\n")
    missing = tmp / "empty_path_missing"
    missing.mkdir()

    env_empty = os.environ.copy()
    env_empty["PATH"] = ""
    run_spawn_expect(
        tmp,
        "enoexec_path_empty",
        "krait_empty_path_script",
        44,
        extra_args=["44"],
        cwd=cwd,
        env=env_empty,
    )

    env_unset = os.environ.copy()
    env_unset.pop("PATH", None)
    run_spawn_expect(
        tmp,
        "enoexec_path_unset",
        "krait_empty_path_script",
        127,
        extra_args=["44"],
        cwd=cwd,
        env=env_unset,
    )

    for name, path_value in (
        ("enoexec_path_lead_colon", f":{missing}"),
        ("enoexec_path_trail_colon", f"{missing}:"),
        ("enoexec_path_mid_colon", f"{missing}::{missing}"),
    ):
        env_colon = os.environ.copy()
        env_colon["PATH"] = path_value
        run_spawn_expect(
            tmp,
            name,
            "krait_empty_path_script",
            44,
            extra_args=["44"],
            cwd=cwd,
            env=env_colon,
        )
