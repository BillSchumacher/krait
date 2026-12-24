"""CLI, proved-build, and documentation checks for the self-hosted compiler.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import select
import subprocess
import sys
import time

from harness import (
    KRAIT,
    LINK_FLAG,
    ROOT,
    TARGET_ARGS,
    assert_err_contains,
    assert_ok,
    run_krait,
    write_file,
)

# Match scripts/release.sh SemVer: MAJOR.MINOR.PATCH with optional -rc.N (N >= 1).
# Anchored to the TAG= assignment so comment decoys cannot match.
BOOTSTRAP_TAG_RE = re.compile(
    r'^TAG="\$\{KRAIT_BOOTSTRAP_TAG:-v([0-9]+(?:\.[0-9]+)*(?:-rc\.[1-9][0-9]*)?)\}"',
    re.MULTILINE,
)


def parse_bootstrap_pin_version(bootstrap_text: str) -> str | None:
    """Return the pinned bootstrap version (no leading v), or None if absent."""
    match = BOOTSTRAP_TAG_RE.search(bootstrap_text)
    if match is None:
        return None
    return match.group(1)


def test_bootstrap_tag_regex_anchors_and_rc(tmp: pathlib.Path) -> None:
    """Comment decoys must not match; -rc.N pins must keep the prerelease suffix."""
    _ = tmp
    decoy = (
        "# decoy KRAIT_BOOTSTRAP_TAG:-v9.9.9 should not win\n"
        'TAG="${KRAIT_BOOTSTRAP_TAG:-v0.1.12-rc.2}"\n'
        "# trailing KRAIT_BOOTSTRAP_TAG:-v8.8.8\n"
    )
    pinned = parse_bootstrap_pin_version(decoy)
    if pinned != "0.1.12-rc.2":
        raise AssertionError(
            f"expected anchored -rc.N pin 0.1.12-rc.2, got {pinned!r}"
        )
    live = (ROOT / "scripts" / "ci-bootstrap.sh").read_text(encoding="utf-8")
    live_pin = parse_bootstrap_pin_version(live)
    if live_pin != "0.1.12":
        raise AssertionError(f"live bootstrap pin should be 0.1.12, got {live_pin!r}")


def test_cli_check_build_test_and_errors(tmp: pathlib.Path) -> None:
    checked = run_krait("check", "examples/add.kr")
    assert_ok(checked, "check add")
    if "ok: examples/add.kr" not in checked.stdout:
        raise AssertionError(checked.stdout)

    rejected = run_krait("check", "examples/type_error.kr", "--json")
    if rejected.returncode != 1:
        raise AssertionError(rejected.stderr)
    diags = json.loads(rejected.stdout)
    if not any(d.get("code") == "K0201" for d in diags):
        raise AssertionError(diags)
    typed = next(d for d in diags if d.get("code") == "K0201")
    if typed.get("kind") != "type" or not typed.get("obligation"):
        raise AssertionError(typed)

    bounds = run_krait("check", "examples/failing_bounds.kr", "--json")
    if bounds.returncode != 1:
        raise AssertionError(bounds.stderr)
    bound_diags = json.loads(bounds.stdout)
    goal = next(d for d in bound_diags if d.get("code") == "K0301")
    if goal.get("kind") != "bounds" or goal.get("status") != "unknown":
        raise AssertionError(goal)
    if "index" not in goal.get("obligation", ""):
        raise AssertionError(goal)
    if not goal.get("suggested_fixes"):
        raise AssertionError(goal)

    oob = write_file(tmp / "oob.kr", "fn main() -> i32 {\n    let xs: [i32; 4] = [1, 2, 3, 4];\n    xs[4]\n}\n")
    oob_proc = run_krait("check", oob, "--json")
    if oob_proc.returncode != 1:
        raise AssertionError(oob_proc.stderr)
    oob_diag = next(d for d in json.loads(oob_proc.stdout) if d.get("code") == "K0301")
    if oob_diag.get("status") != "false":
        raise AssertionError(oob_diag)
    counter = oob_diag.get("counterexample") or {}
    if counter.get("index") != 4 or counter.get("len") != 4:
        raise AssertionError(oob_diag)

    missing = run_krait("check", "/tmp/krait-no-such-audit.kr")
    if missing.returncode == 0:
        raise AssertionError("missing file should fail")

    unknown = run_krait("check", "examples/add.kr", "--nope")
    if unknown.returncode == 0:
        raise AssertionError("unknown option should fail")

    out = tmp / "add-bin"
    built = run_krait("build", "examples/add.kr", LINK_FLAG, *TARGET_ARGS, "-o", str(out))
    assert_ok(built, "build add")
    if f"built {out}" not in built.stdout:
        raise AssertionError(built.stdout)
    ran = subprocess.run([str(out)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"add exited {ran.returncode}")

    tested = run_krait("test", "examples/add.kr", LINK_FLAG, *TARGET_ARGS, "-o", str(tmp / "add-test"))
    assert_ok(tested, "test add")
    if "test ok: examples/add.kr" not in tested.stdout:
        raise AssertionError(tested.stdout)

    fail_src = write_file(tmp / "exit1.kr", "fn main() -> i32 {\n    1\n}\n")
    failed = run_krait("test", fail_src, LINK_FLAG, *TARGET_ARGS, "-o", str(tmp / "exit1-bin"))
    if failed.returncode != 1:
        raise AssertionError(f"expected test failure, got {failed.returncode}\n{failed.stderr}")


def test_cli_proved_and_unproved_safety(tmp: pathlib.Path) -> None:
    proved_c = tmp / "add-proved.c"
    assert_ok(run_krait("build", "examples/add.kr", "--emit-c", str(proved_c)), "proved add")
    proved = proved_c.read_text(encoding="utf-8")
    if "krait_panic_overflow" in proved:
        raise AssertionError("proved add.kr still contains overflow panics")

    checked_c = tmp / "add-checked.c"
    assert_ok(
        run_krait("build", "examples/add.kr", "--unproved", "--emit-c", str(checked_c)),
        "unproved add",
    )
    checked = checked_c.read_text(encoding="utf-8")
    if "krait_panic_overflow" not in checked:
        raise AssertionError("unproved add.kr dropped overflow panics")

    ovf = write_file(tmp / "ovf.kr", "fn main() -> i32 {\n    let x: i32 = 2000000000;\n    x + x\n}\n")
    assert_err_contains(run_krait("check", ovf), "K0302", label="ovf")
    ovf_json = run_krait("check", ovf, "--json")
    if ovf_json.returncode != 1:
        raise AssertionError(ovf_json.stderr)
    ovf_diag = next(d for d in json.loads(ovf_json.stdout) if d.get("code") == "K0302")
    if ovf_diag.get("kind") != "overflow" or ovf_diag.get("status") != "unknown":
        raise AssertionError(ovf_diag)
    if "overflow" not in ovf_diag.get("obligation", ""):
        raise AssertionError(ovf_diag)
    div = write_file(tmp / "div.kr", "fn main() -> i32 {\n    let n: i32 = 0;\n    1 / n\n}\n")
    assert_err_contains(run_krait("check", div), "K0303", label="div")
    div_json = run_krait("check", div, "--json")
    if div_json.returncode != 1:
        raise AssertionError(div_json.stderr)
    div_diag = next(d for d in json.loads(div_json.stdout) if d.get("code") == "K0303")
    if div_diag.get("kind") != "division" or "0" not in div_diag.get("obligation", ""):
        raise AssertionError(div_diag)

    at_proved = tmp / "at-proved.c"
    assert_ok(run_krait("build", "examples/at.kr", "--emit-c", str(at_proved)), "proved at")
    if "krait_panic_bounds" in at_proved.read_text(encoding="utf-8"):
        raise AssertionError("proved at.kr still contains bounds panics")
    at_checked = tmp / "at-checked.c"
    assert_ok(
        run_krait("build", "examples/at.kr", "--unproved", "--emit-c", str(at_checked)),
        "unproved at",
    )
    if "krait_panic_bounds" not in at_checked.read_text(encoding="utf-8"):
        raise AssertionError("unproved at.kr dropped bounds panics")


def test_build_statement_if_has_no_unused_value_warning(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "stmt_if.kr",
        "fn main() -> i32 {\n"
        "    if true { print_i32(1); }\n"
        "    0\n"
        "}\n",
    )
    out = tmp / "stmt-if-bin"
    built = run_krait(
        "build",
        src,
        "--unproved",
        LINK_FLAG,
        *TARGET_ARGS,
        "--cache-dir",
        str(tmp / "stmt-if-cache"),
        "-o",
        str(out),
    )
    assert_ok(built, "build statement if")
    if "warning:" in built.stderr or "[-Wunused-value]" in built.stderr:
        raise AssertionError(built.stderr)
    ran = subprocess.run([str(out)], capture_output=True, text=True, check=False)
    if ran.returncode != 0 or ran.stdout != "1\n":
        raise AssertionError(f"statement if exited {ran.returncode}\n{ran.stdout}\n{ran.stderr}")


def test_build_parallel_object_jobs(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "jobs.kr",
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    if add(1, 2) == 3 { 0 } else { 1 }\n"
        "}\n",
    )
    out = tmp / "jobs-bin"
    cache = tmp / "cache"
    env = os.environ.copy()
    env["KRAIT_JOBS"] = "2"
    built = subprocess.run(
        [
            KRAIT,
            "build",
            src,
            "--unproved",
            "--debug",
            LINK_FLAG,
            *TARGET_ARGS,
            "--cache-dir",
            str(cache),
            "-o",
            str(out),
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert_ok(built, "parallel object build")
    objects = list((cache / "obj").glob("*.o"))
    if len(objects) < 2:
        raise AssertionError(f"parallel build cached {len(objects)} function objects")
    ran = subprocess.run([str(out)], capture_output=True, text=True, check=False)
    if ran.returncode != 0:
        raise AssertionError(f"parallel build exited {ran.returncode}\n{ran.stderr}")


def test_cli_opt_levels(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "opt.kr",
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    if add(1, 2) == 3 { 0 } else { 1 }\n"
        "}\n",
    )
    for name, flags in (
        ("dev", []),
        ("debug", ["--debug"]),
        ("release", ["--release"]),
    ):
        out = tmp / name
        built = run_krait("build", src, "--unproved", LINK_FLAG, *TARGET_ARGS, *flags, "-o", str(out))
        assert_ok(built, f"build {name}")
        ran = subprocess.run([str(out)], capture_output=True, text=True, check=False)
        if ran.returncode != 0:
            raise AssertionError(f"{name} exited {ran.returncode}\n{ran.stderr}")

    debug_ll = tmp / "debug.ll"
    release_ll = tmp / "release.ll"
    assert_ok(
        run_krait(
            "build",
            src,
            "--debug",
            "--unproved",
            "--emit-llvm",
            "--emit-c",
            str(tmp / "debug.c"),
            "-o",
            str(debug_ll),
            *TARGET_ARGS,
        ),
        "debug llvm",
    )
    assert_ok(
        run_krait(
            "build",
            src,
            "--release",
            "--unproved",
            "--emit-llvm",
            "--emit-c",
            str(tmp / "release.c"),
            "-o",
            str(release_ll),
            *TARGET_ARGS,
        ),
        "release llvm",
    )
    def ir_body(path: pathlib.Path) -> str:
        lines = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.startswith("source_filename") and not line.startswith("; ModuleID")
        ]
        return "\n".join(lines)

    debug_ir = ir_body(debug_ll)
    release_ir = ir_body(release_ll)
    if "define " not in debug_ir or "define " not in release_ir:
        raise AssertionError("optimized LLVM emission lost function definitions")
    if debug_ir == release_ir:
        raise AssertionError("debug and release LLVM IR should differ")


def _object_mtimes(cache: pathlib.Path) -> dict[str, float]:
    obj_dir = cache / "obj"
    found = sorted(obj_dir.glob("*.o"))
    if not found:
        raise AssertionError(f"no cached objects in {obj_dir}")
    return {path.name: path.stat().st_mtime for path in found}


def test_object_cache_reuses_unchanged_functions(tmp: pathlib.Path) -> None:
    src = tmp / "cache.kr"
    cache = tmp / "obj-cache"
    out = tmp / "cache-bin"

    def build() -> None:
        built = run_krait(
            "build",
            str(src),
            "--unproved",
            LINK_FLAG,
            *TARGET_ARGS,
            "--cache-dir",
            str(cache),
            "-o",
            str(out),
        )
        assert_ok(built, "cached build")
        ran = subprocess.run([str(out)], capture_output=True, text=True, check=False)
        if ran.returncode != 0:
            raise AssertionError(f"cached binary exited {ran.returncode}\n{ran.stderr}")

    write_file(
        src,
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn mul(a: i32, b: i32) -> i32 { a * b }\n"
        "fn main() -> i32 {\n"
        "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
        "}\n",
    )
    build()
    first = _object_mtimes(cache)
    if len(first) < 3:
        raise AssertionError(f"expected one object per function, got {sorted(first)}")
    past = time.time() - 120
    for name in first:
        os.utime(cache / "obj" / name, (past, past))
    build()
    reused = _object_mtimes(cache)
    if set(reused) != set(first):
        raise AssertionError(f"unchanged rebuild replaced objects: {sorted(reused)}")
    for name, mtime in reused.items():
        if mtime > past + 1:
            raise AssertionError(f"unchanged rebuild rewrote {name}")

    write_file(
        src,
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn mul(a: i32, b: i32) -> i32 { b * a }\n"
        "fn main() -> i32 {\n"
        "    if add(2, 3) == 5 && mul(2, 3) == 6 { 0 } else { 1 }\n"
        "}\n",
    )
    build()
    edited = _object_mtimes(cache)
    kept = [name for name in first if edited.get(name, 0) <= past + 1]
    rebuilt = [name for name, mtime in edited.items() if mtime > past + 1]
    if len(rebuilt) != 1:
        raise AssertionError(f"one function edit rebuilt {rebuilt}")
    if len(kept) < len(first) - 1:
        raise AssertionError(f"one function edit kept {kept}")


def _unit_temp(out: pathlib.Path, index: int, ext: str) -> pathlib.Path:
    return pathlib.Path(f"{out}.c.u{index}{ext}")


def _plant_stale_unit_temps(out: pathlib.Path, units: int, sentinel: bytes) -> None:
    """Leave .o/.ok temps a crashed compile could keep beside the C output."""
    for i in range(units):
        _unit_temp(out, i, ".o").write_bytes(sentinel)
        _unit_temp(out, i, ".ok").write_text("stale\n", encoding="utf-8")


def _failing_clang_dir(tmp: pathlib.Path) -> pathlib.Path:
    """Install a clang that writes a partial .o and exits 1 without a .ok stamp."""
    bindir = tmp / "failing-clang"
    bindir.mkdir()
    script = bindir / "clang"
    script.write_text(
        "#!/bin/sh\n"
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-o\" ]; then out=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "if [ -n \"$out\" ]; then printf PARTIAL-OBJECT > \"$out\"; fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return bindir


def test_failed_compile_does_not_promote_stale_objects(tmp: pathlib.Path) -> None:
    src = write_file(
        tmp / "stale.kr",
        "fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    if add(1, 2) == 3 { 0 } else { 1 }\n"
        "}\n",
    )
    probe_cache = tmp / "probe-cache"
    probe_out = tmp / "probe-bin"
    probed = run_krait(
        "build",
        src,
        "--unproved",
        "--debug",
        LINK_FLAG,
        *TARGET_ARGS,
        "--cache-dir",
        str(probe_cache),
        "-o",
        str(probe_out),
    )
    assert_ok(probed, "probe object count")
    units = len(list((probe_cache / "obj").glob("*.o")))
    if units < 2:
        raise AssertionError(f"expected per-function objects, got {units}")

    cache = tmp / "stale-cache"
    out = tmp / "stale-bin"
    sentinel = b"STALE-OBJECT-POISON"
    _plant_stale_unit_temps(out, units, sentinel)
    env = os.environ.copy()
    env["PATH"] = f"{_failing_clang_dir(tmp)}:{env.get('PATH', '')}"
    built = subprocess.run(
        [
            KRAIT,
            "build",
            src,
            "--unproved",
            "--debug",
            LINK_FLAG,
            *TARGET_ARGS,
            "--cache-dir",
            str(cache),
            "-o",
            str(out),
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if built.returncode == 0:
        raise AssertionError("failing clang should fail the object compile")
    leftovers = [
        path
        for i in range(units)
        for path in (_unit_temp(out, i, ".o"), _unit_temp(out, i, ".ok"))
        if path.exists()
    ]
    if leftovers:
        raise AssertionError(f"failed compile left temp objects: {leftovers}")
    obj_dir = cache / "obj"
    cached = list(obj_dir.glob("*.o")) if obj_dir.is_dir() else []
    poisoned = [
        path.name
        for path in cached
        if path.read_bytes() in (sentinel, b"PARTIAL-OBJECT")
    ]
    if poisoned:
        raise AssertionError(f"stale objects were promoted into cache: {poisoned}")


def test_compile_script_quotes_target_flag(tmp: pathlib.Path) -> None:
    src = write_file(tmp / "quote.kr", "fn main() -> i32 { 0 }\n")
    marker = tmp / "target-injected"
    out = tmp / "quote-bin"
    # Unquoted interpolation lets /bin/sh expand the command substitution.
    evil = f"x$(touch {marker})"
    built = run_krait(
        "build",
        src,
        "--unproved",
        "--debug",
        LINK_FLAG,
        "--target",
        evil,
        "--cache-dir",
        str(tmp / "quote-cache"),
        "-o",
        str(out),
    )
    if marker.exists():
        raise AssertionError("unquoted --target executed a shell command")
    if built.returncode == 0:
        raise AssertionError("quoted invalid --target should still fail clang")


def test_edit_latency_benchmark_reports_measurement(tmp: pathlib.Path) -> None:
    _ = tmp
    env = os.environ.copy()
    env["KRAIT_BIN"] = KRAIT
    env["KRAIT_TEST_LINK"] = LINK_FLAG
    if TARGET_ARGS:
        env["KRAIT_TARGET"] = TARGET_ARGS[-1]
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "bench-edit-latency.py"), "--functions", "8"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    line = proc.stdout.strip().splitlines()[-1]
    if not line.startswith("edit-to-binary "):
        raise AssertionError(proc.stdout)
    for field in ("functions=8", "cold_ms=", "incremental_ms=", "target_ms=100", "target_met="):
        if field not in line:
            raise AssertionError(line)


def test_docs_describe_selfhost_compiler(tmp: pathlib.Path) -> None:
    _ = tmp
    for name in ["README.md", "docs/SPEC.md", "docs/RETIRING_RUST.md", "docs/learn/README.md"]:
        text = (ROOT / name).read_text(encoding="utf-8")
        for phrase in ["krait check", "krait build", "krait test", "krait axioms"]:
            if phrase not in text:
                raise AssertionError(f"{name} missing {phrase}")
        if "cargo build --workspace" in text or "cargo test --workspace" in text:
            raise AssertionError(f"{name} still documents the deleted Cargo workflow")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if "v0.1.12" not in readme:
        raise AssertionError("README should name the v0.1.12 release binary used to bootstrap")
    if "docs/learn/README.md" not in readme:
        raise AssertionError("README should point at the learning guide")
    remaining = (ROOT / "docs" / "REMAINING.md").read_text(encoding="utf-8")
    if "JSON diagnostics" not in remaining:
        raise AssertionError("REMAINING.md should name JSON diagnostics")
    if "SMT beyond integer contracts" not in remaining:
        raise AssertionError("REMAINING.md should name SMT beyond integer contracts")
    bootstrap = (ROOT / "scripts" / "ci-bootstrap.sh").read_text(encoding="utf-8")
    if 'KRAIT_BOOTSTRAP_TAG:-v0.1.12' not in bootstrap:
        raise AssertionError("CI bootstrap should pin the v0.1.12 release")
    drop = (ROOT / "scripts" / "drop-unused-value.sh").read_text(encoding="utf-8")
    if "Wunused-value" not in drop:
        raise AssertionError("bootstrap should drop unused-value diagnostics from the release compiler")
    selfcompile = (ROOT / "scripts" / "selfcompile.sh").read_text(encoding="utf-8")
    if "quiet_build" not in selfcompile or "quiet_build" not in bootstrap:
        raise AssertionError("bootstrap should hide unused-value diagnostics from the release compiler")
    if "KRAIT_SKIP_RELEASE" not in bootstrap:
        raise AssertionError("CI bootstrap should be able to skip release packaging")
    if "KRAIT_JOBS" not in readme:
        raise AssertionError("README should name KRAIT_JOBS for parallel object compiles")
    if "--telemetry" not in readme:
        raise AssertionError("README should name --telemetry for compiler phase timings")
    if (ROOT / "VERSION").exists():
        raise AssertionError("compiler version should come from the git tag, not a VERSION file")


def _lsp_frame(payload: dict) -> bytes:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body


def _lsp_read(proc: subprocess.Popen[bytes], timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    buf = getattr(proc, "_lsp_buf", b"")
    while time.monotonic() < deadline:
        if b"\r\n\r\n" in buf:
            header, rest = buf.split(b"\r\n\r\n", 1)
            length = int(header.split(b":", 1)[1])
            if len(rest) >= length:
                proc._lsp_buf = rest[length:]  # type: ignore[attr-defined]
                return json.loads(rest[:length])
        ready, _, _ = select.select([proc.stdout], [], [], 0.2)
        if not ready:
            continue
        chunk = os.read(proc.stdout.fileno(), 4096)
        if not chunk:
            break
        buf += chunk
    raise AssertionError(f"lsp reply timed out: {buf!r}")


def _lsp_send(proc: subprocess.Popen[bytes], payload: dict) -> None:
    if proc.stdin is None:
        raise AssertionError("lsp stdin missing")
    proc.stdin.write(_lsp_frame(payload))
    proc.stdin.flush()


def _lsp_query(proc: subprocess.Popen[bytes], req_id: int, method: str, params: dict) -> dict:
    _lsp_send(proc, {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
    return _lsp_read(proc)


def _assert_grok_caps(caps: dict) -> None:
    for key in (
        "hoverProvider",
        "definitionProvider",
        "referencesProvider",
        "documentSymbolProvider",
        "workspaceSymbolProvider",
        "implementationProvider",
        "diagnosticProvider",
        "completionProvider",
    ):
        if key not in caps or caps.get(key) is False or caps.get(key) is None:
            raise AssertionError(caps)


def _assert_live_symbols(proc: subprocess.Popen[bytes], uri: str, col: int) -> None:
    pos = {"textDocument": {"uri": uri}, "position": {"line": 1, "character": col}}
    hover = _lsp_query(proc, 2, "textDocument/hover", pos)
    value = hover.get("result", {}).get("contents", {}).get("value", "")
    if "fn add(a: i32, b: i32) -> i32" not in value:
        raise AssertionError(hover)
    defined = _lsp_query(proc, 3, "textDocument/definition", pos).get("result") or {}
    if defined.get("range", {}).get("start", {}).get("line") != 0:
        raise AssertionError(defined)
    symbols = _lsp_query(proc, 4, "workspace/symbol", {"query": "add"}).get("result") or []
    if not symbols or symbols[0].get("name") != "add":
        raise AssertionError(symbols)
    pulled = _lsp_query(proc, 5, "textDocument/diagnostic", {"textDocument": {"uri": uri}})
    if pulled.get("result", {}).get("kind") != "full":
        raise AssertionError(pulled)
    note = _lsp_read(proc)
    if note.get("method") != "textDocument/publishDiagnostics":
        raise AssertionError(note)
    completed = _lsp_query(proc, 7, "textDocument/completion", pos).get("result") or []
    labels = [item.get("label") for item in completed]
    if labels != ["add"]:
        raise AssertionError(completed)


def test_lsp_live_grok_requests(tmp: pathlib.Path) -> None:
    src = "fn add(a: i32, b: i32) -> i32 { a + b }\nfn main() -> i32 { add(1, 2) }\n"
    path = pathlib.Path(write_file(tmp / "live.kr", src))
    uri = path.resolve().as_uri()
    col = src.splitlines()[1].index("add")
    proc = subprocess.Popen(
        [KRAIT, "lsp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.stdin is None or proc.stdout is None:
        raise AssertionError("lsp pipes missing")
    try:
        init = _lsp_query(proc, 1, "initialize", {})
        _assert_grok_caps(init.get("result", {}).get("capabilities", {}))
        _lsp_send(
            proc,
            {
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {"uri": uri, "text": src}},
            },
        )
        note = _lsp_read(proc)
        if note.get("method") != "textDocument/publishDiagnostics":
            raise AssertionError(note)
        _assert_live_symbols(proc, uri, col)
        if _lsp_query(proc, 6, "shutdown", {}).get("result") is not None:
            raise AssertionError("shutdown")
        _lsp_send(proc, {"jsonrpc": "2.0", "method": "exit"})
        proc.stdin.close()
        if proc.wait(timeout=5) != 0:
            raise AssertionError(proc.stderr.read() if proc.stderr else "lsp exit")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_grok_plugin_and_project_lsp(tmp: pathlib.Path) -> None:
    _ = tmp
    lsp = json.loads((ROOT / ".grok" / "lsp.json").read_text(encoding="utf-8"))
    server = lsp.get("krait") or {}
    if server.get("command") != "krait" or server.get("args") != ["lsp"]:
        raise AssertionError(server)
    if server.get("extensionToLanguage", {}).get(".kr") != "krait":
        raise AssertionError(server)
    plugin_lsp = json.loads((ROOT / "plugins" / "krait" / ".lsp.json").read_text(encoding="utf-8"))
    if plugin_lsp != lsp:
        raise AssertionError(plugin_lsp)
    bootstrap = (ROOT / "scripts" / "ci-bootstrap.sh").read_text(encoding="utf-8")
    expected_version = parse_bootstrap_pin_version(bootstrap)
    if expected_version is None:
        raise AssertionError("CI bootstrap should pin KRAIT_BOOTSTRAP_TAG on TAG=")
    # Plugin manifests track the pinned compiler release (single source of truth).
    versions: list[str] = []
    for rel in (
        "plugins/krait/plugin.json",
        "plugins/krait/.grok-plugin/plugin.json",
        "plugins/krait/.claude-plugin/plugin.json",
        "plugins/krait/.cursor-plugin/plugin.json",
    ):
        manifest = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        if manifest.get("name") != "krait":
            raise AssertionError(rel)
        version = manifest.get("version")
        if not isinstance(version, str) or not version:
            raise AssertionError(f"{rel} missing version")
        versions.append(version)
    if len(set(versions)) != 1:
        raise AssertionError(f"plugin manifests must share one version: {versions}")
    if versions[0] != expected_version:
        raise AssertionError(
            f"plugin version {versions[0]!r} must match bootstrap pin {expected_version!r}"
        )
    market = json.loads((ROOT / ".grok-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    if market.get("plugins", [{}])[0].get("name") != "krait":
        raise AssertionError(market)
    cursor_market = json.loads((ROOT / ".cursor-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    if cursor_market.get("plugins", [{}])[0].get("source") != "plugins/krait":
        raise AssertionError(cursor_market)
    skill = (ROOT / "plugins" / "krait" / "skills" / "krait-diagnostics" / "SKILL.md").read_text(encoding="utf-8")
    for phrase in ("krait check", "suggested_fixes", "GROK_LSP_TOOLS", "krait lsp"):
        if phrase not in skill:
            raise AssertionError(phrase)
    for rel in (
        ".grok/skills/krait-diagnostics/SKILL.md",
        ".cursor/skills/krait-diagnostics/SKILL.md",
        ".agents/skills/krait-diagnostics/SKILL.md",
    ):
        if (ROOT / rel).read_text(encoding="utf-8") != skill:
            raise AssertionError(rel)


def _agents_section(text: str, heading: str) -> str:
    start = text.find(heading)
    if start < 0:
        raise AssertionError(f"AGENTS.md missing section {heading}")
    rest = text[start + len(heading) :]
    nxt = rest.find("\n## ")
    if nxt < 0:
        return rest
    return rest[:nxt]


def test_agents_md_and_claude_md(tmp: pathlib.Path) -> None:
    _ = tmp
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for path in (
        "selfhost/",
        "docs/",
        "examples/learn/",
        "tests/",
        "scripts/",
        "plugins/krait/",
        "python/",
        "pages/",
        ".claude-plugin/",
        ".grok-plugin/",
        ".cursor-plugin/",
        "scripts/selfcompile.sh",
        "scripts/ci-bootstrap.sh",
        "scripts/test-selfhost.sh",
        "scripts/build_pages.py",
        "scripts/install-solvers.sh",
        "docs/SPEC.md",
        "docs/REMAINING.md",
        "selfhost/krait.kr",
        "selfhost/cli.kr",
        "selfhost/smt_loop.kr",
        "selfhost/smt_cache.kr",
        "selfhost/range.kr",
        "selfhost/diag.kr",
        "docs/learn/",
        "train.jsonl",
        "LicenseRef-MITNC-1.0",
    ):
        if path not in agents:
            raise AssertionError(f"AGENTS.md missing {path}")
    agents_l = agents.lower()
    for phrase in (
        "strict tdd",
        "merge commits",
        "source-available",
        "untrusted",
        "common review pitfalls",
        "quote shell",
        "fail closed",
        "output-path",
        "error paths",
        "krait check",
        "krait prove",
        "krait test",
        "o_nofollow",
        "linux-amd64",
        "linux-arm64",
        "syscall",
        "adversarial",
        "delimiters",
        "normaliz",
        "dedup",
        "nth_line",
        "fan-in",
        "eperm",
        "killpg",
        "python3",
        "regression",
    ):
        if phrase not in agents_l:
            raise AssertionError(f"AGENTS.md missing {phrase}")
    if "open source" in agents and "not OSI-approved open source" not in agents:
        raise AssertionError("AGENTS.md must call the license source-available, not open source")

    commands = _agents_section(agents, "## Commands")
    for needle in (
        "scripts/install-solvers.sh",
        "krait check",
        "krait prove",
    ):
        if needle not in commands:
            raise AssertionError(f"AGENTS.md Commands section missing {needle}")

    architecture = _agents_section(agents, "## Spec and architecture entry points")
    for path in (
        "selfhost/smt_loop.kr",
        "selfhost/smt_cache.kr",
        "selfhost/range.kr",
        "selfhost/diag.kr",
    ):
        if path not in architecture:
            raise AssertionError(f"AGENTS.md architecture map missing {path}")
        if not (ROOT / path).is_file():
            raise AssertionError(f"documented path missing on disk: {path}")
    if not (ROOT / "scripts/install-solvers.sh").is_file():
        raise AssertionError("documented path missing on disk: scripts/install-solvers.sh")

    pitfalls = _agents_section(agents, "## Common Review Pitfalls to Avoid")
    if "O_NOFOLLOW" not in pitfalls:
        raise AssertionError("AGENTS.md pitfalls must warn about O_NOFOLLOW")
    for phrase in (
        "adversarial-input",
        "before normalizing",
        "nth_line",
        "high fan-in",
        "parallel",
        "EPERM",
        "killpg",
        "python3",
        "selfhost/",
        "fail on main",
        # #192 / #190 R2 / #194 review lessons (grouped/glob docs PR keeps these current)
        "hiwater_rss",
        "rss_measure",
        "FIFO",
        "LD_PRELOAD",
        "is_symlink",
        "pidfile",
        "headroom",
        ".done",
        "telemetry-out",
        "diag::q",
        "uutils",
        "argv[0]",
        "/bin/true",
        "misses",
        "SIGKILL",
        "127",
        "process group",
        "EINTR",
        "SA_RESTART",
    ):
        if phrase.lower() not in pitfalls.lower():
            raise AssertionError(f"AGENTS.md pitfalls missing {phrase}")

    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    claude_l = claude.lower()
    for phrase in (
        "mitnc-1.0",
        "licenseref-mitnc-1.0",
        "no claude",
        "agents.md",
        "do not read",
        "source-available",
    ):
        if phrase not in claude_l:
            raise AssertionError(f"CLAUDE.md missing {phrase}")
    if "open source" in claude and "not OSI-approved open source" not in claude:
        raise AssertionError("CLAUDE.md must call the license source-available, not open source")

    for rel in (
        ".claude-plugin/marketplace.json",
        "plugins/krait/.claude-plugin/plugin.json",
    ):
        if not (ROOT / rel).is_file():
            raise AssertionError(f"keep plugin manifest path {rel}")


def test_coverage_doc_pin_refs(tmp: pathlib.Path) -> None:
    _ = tmp
    cov = (ROOT / "docs" / "specs" / "coverage.md").read_text(encoding="utf-8")
    if "Bootstrap pin is `v0.1.12`." not in cov:
        raise AssertionError("coverage.md should state: Bootstrap pin is `v0.1.12`.")
    if "Coverage implementation must keep `v0.1.12` bootstrap" not in cov:
        raise AssertionError("coverage.md should state: Coverage implementation must keep `v0.1.12` bootstrap")
    if "`v0.1.12` has no `unlink` builtin" not in cov:
        raise AssertionError("coverage.md should state: `v0.1.12` has no `unlink` builtin")
    if 'the bootstrap pin `v0.1.12` is written as `"0.1.12"`' not in cov:
        raise AssertionError('coverage.md should state: the bootstrap pin `v0.1.12` is written as `"0.1.12"`')
    if '(today `"0.1.12"`)' not in cov:
        raise AssertionError('coverage.md should state: (today `"0.1.12"`)')
    if '"tool_version": "0.1.12"' not in cov:
        raise AssertionError('coverage.md examples should use "tool_version": "0.1.12"')
    if "compatible with pinned `v0.1.12`" not in cov:
        raise AssertionError("coverage.md phased plan should state: compatible with pinned `v0.1.12`")
    if "phased plan with `v0.1.12` compatibility" not in cov:
        raise AssertionError("coverage.md checklist should state: phased plan with `v0.1.12` compatibility")
    if "hash.kr is absent" in cov:
        raise AssertionError("coverage.md should not state hash.kr is absent; selfhost/hash.kr exists")
    stale_needles = (
        "Bootstrap pin is `v0.1.11`",
        "keep `v0.1.11` bootstrap",
        "`v0.1.11` has no `unlink`",
        'the bootstrap pin `v0.1.11` is written as `"0.1.11"`',
        '(today `"0.1.11"`)',
        '"tool_version": "0.1.11"',
        "compatible with pinned `v0.1.11`",
        "with `v0.1.11` compatibility",
    )
    for stale in stale_needles:
        if stale in cov:
            raise AssertionError(f"coverage.md contains stale pin reference: {stale!r}")
