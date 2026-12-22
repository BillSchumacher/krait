"""CLI, proved-build, and documentation checks for the self-hosted compiler.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import pathlib
import subprocess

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
    div = write_file(tmp / "div.kr", "fn main() -> i32 {\n    let n: i32 = 0;\n    1 / n\n}\n")
    assert_err_contains(run_krait("check", div), "K0303", label="div")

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


def test_docs_describe_selfhost_compiler(tmp: pathlib.Path) -> None:
    _ = tmp
    for name in ["README.md", "docs/SPEC.md", "docs/RETIRING_RUST.md"]:
        text = (ROOT / name).read_text(encoding="utf-8")
        for phrase in ["krait check", "krait build", "krait test", "krait axioms"]:
            if phrase not in text:
                raise AssertionError(f"{name} missing {phrase}")
        if "cargo build --workspace" in text or "cargo test --workspace" in text:
            raise AssertionError(f"{name} still documents the deleted Cargo workflow")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if "v0.1.9" not in readme:
        raise AssertionError("README should name the v0.1.9 release binary used to bootstrap")
    remaining = (ROOT / "docs" / "REMAINING.md").read_text(encoding="utf-8")
    if "Counted-loop bounds" not in remaining:
        raise AssertionError("REMAINING.md should name counted-loop bounds as the first open slice")
    bootstrap = (ROOT / "scripts" / "ci-bootstrap.sh").read_text(encoding="utf-8")
    if 'KRAIT_BOOTSTRAP_TAG:-v0.1.9' not in bootstrap:
        raise AssertionError("CI bootstrap should pin the v0.1.9 release")
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if version != "0.1.9":
        raise AssertionError(f"VERSION should be 0.1.9, got {version!r}")


def test_pkg_writes_workspace_version(tmp: pathlib.Path) -> None:
    proc = subprocess.run(
        [KRAIT, "pkg"],
        cwd=tmp,
        text=True,
        capture_output=True,
        check=False,
    )
    assert_ok(proc, "pkg")
    lock = (tmp / "krait.lock").read_text(encoding="utf-8")
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if f'version = \\"{version}\\"' not in lock and f'version = "{version}"' not in lock:
        raise AssertionError(lock)
