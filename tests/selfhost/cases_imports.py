"""Grouped/glob imports and multi-file modules (issue #161 compiler core).

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import pathlib
import re

from harness import (
    LINK_FLAG,
    ROOT,
    TARGET_ARGS,
    assert_err_contains,
    assert_ok,
    build_and_run,
    run_krait,
    write_file,
)


def _mod_file(tmp: pathlib.Path, name: str, body: str) -> None:
    write_file(tmp / name, body)


def _check_ok(path: str, label: str) -> None:
    assert_ok(run_krait("check", path, "--unproved"), label)


def _prove_ok(path: str, label: str) -> None:
    assert_ok(run_krait("prove", path), f"prove {label}")


def _reject_all(path: str, code: str, needle: str, label: str) -> None:
    for cmd in ("check", "prove", "build"):
        extra: list[str] = []
        if cmd == "build":
            extra = [LINK_FLAG, *TARGET_ARGS, "-o", str(pathlib.Path(path).with_suffix(".build"))]
        proc = run_krait(cmd, path, *extra)
        assert_err_contains(proc, code, needle, f"{label} via {cmd}")
    tested = run_krait(
        "test",
        path,
        LINK_FLAG,
        *TARGET_ARGS,
        "-o",
        str(pathlib.Path(path).with_suffix(".test")),
    )
    if tested.returncode == 0:
        raise AssertionError(f"{label} via test expected a rejection\nstdout={tested.stdout}\nstderr={tested.stderr}")


def test_grouped_import_resolves_both(tmp: pathlib.Path) -> None:
    _mod_file(tmp, "m.kr", "fn a() -> i32 { 1 }\nfn b() -> i32 { 2 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::{a, b};\nfn main() -> i32 { if a() + b() == 3 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "P1 grouped")
    build_and_run(tmp, "p1", main, extra=["--unproved"])


def test_grouped_import_rename(tmp: pathlib.Path) -> None:
    _mod_file(tmp, "m.kr", "fn a() -> i32 { 7 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::{a as x};\nfn main() -> i32 { if x() == 7 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "P2 rename")
    build_and_run(tmp, "p2", main, extra=["--unproved"])
    bare = write_file(
        tmp / "bare.kr",
        "mod m;\nuse m::{a as x};\nfn main() -> i32 { a() }\n",
    )
    assert_err_contains(run_krait("check", bare), "K0102", label="P2 bare a")


def test_explicit_glob_exports_pub_only(tmp: pathlib.Path) -> None:
    _mod_file(tmp, "m.kr", "pub fn a() -> i32 { 1 }\nfn b() -> i32 { 2 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::*;\nfn main() -> i32 { if a() == 1 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "P3 explicit glob")
    hidden = write_file(
        tmp / "hidden.kr",
        "mod m;\nuse m::*;\nfn main() -> i32 { b() }\n",
    )
    assert_err_contains(run_krait("check", hidden), "K0102", label="P3 hidden b")


def test_legacy_open_glob_and_qualified(tmp: pathlib.Path) -> None:
    _mod_file(tmp, "m.kr", "fn a() -> i32 { 1 }\nfn b() -> i32 { 2 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::*;\nfn main() -> i32 { if a() + b() + m::a() == 4 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "P3b legacy-open")
    build_and_run(tmp, "p3b", main, extra=["--unproved"])


def test_directory_module_shared_namespace(tmp: pathlib.Path) -> None:
    math = tmp / "math"
    math.mkdir()
    write_file(math / "add.kr", "fn add(x: i32, y: i32) -> i32 { x + y }\n")
    write_file(math / "mul.kr", "fn mul(x: i32, y: i32) -> i32 { add(x, 0) * y }\n")
    main = write_file(
        tmp / "main.kr",
        "mod math;\nfn main() -> i32 { if math::mul(3, 4) == 12 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "P4 directory module")
    build_and_run(tmp, "p4", main, extra=["--unproved"])


def test_nested_and_multi_segment_use_paths(tmp: pathlib.Path) -> None:
    _mod_file(
        tmp,
        "m.kr",
        "mod n {\n    fn f() -> i32 { 1 }\n    fn g() -> i32 { 2 }\n}\n",
    )
    cases = {
        "nested_group.kr": "mod m;\nuse m::{n::f};\nfn main() -> i32 { if f() == 1 { 0 } else { 1 } }\n",
        "path_item.kr": "mod m;\nuse m::n::f;\nfn main() -> i32 { if f() == 1 { 0 } else { 1 } }\n",
        "path_glob.kr": "mod m;\nuse m::n::*;\nfn main() -> i32 { if f() + g() == 3 { 0 } else { 1 } }\n",
        "path_group.kr": "mod m;\nuse m::n::{f, g};\nfn main() -> i32 { if f() + g() == 3 { 0 } else { 1 } }\n",
        "group_path.kr": "mod m;\nuse m::{n::f, n::g};\nfn main() -> i32 { if f() + g() == 3 { 0 } else { 1 } }\n",
    }
    for name, src in cases.items():
        path = write_file(tmp / name, src)
        _check_ok(path, f"P5 {name}")
        build_and_run(tmp, name.replace(".", "_"), path, extra=["--unproved"])


def test_idempotent_reimport_same_target(tmp: pathlib.Path) -> None:
    _mod_file(tmp, "m.kr", "fn a() -> i32 { 4 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::a;\nuse m::a;\nuse m::*;\nfn main() -> i32 { if a() == 4 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "P6 idempotent")
    build_and_run(tmp, "p6", main, extra=["--unproved"])


def test_multi_file_even_odd_mutual_bare_calls(tmp: pathlib.Path) -> None:
    math = tmp / "math"
    math.mkdir()
    write_file(
        math / "even.kr",
        "pub fn even(n: i32) -> bool {\n    if n == 0 { true } else { odd(n - 1) }\n}\n",
    )
    write_file(
        math / "odd.kr",
        "pub fn odd(n: i32) -> bool {\n    if n == 0 { false } else { even(n - 1) }\n}\n",
    )
    main = write_file(
        tmp / "app.kr",
        "mod math;\nfn main() -> i32 { if math::even(4) { 0 } else { 1 } }\n",
    )
    _check_ok(main, "M1 even/odd")
    build_and_run(tmp, "m1", main, extra=["--unproved"])


def test_mutual_modules_qualified_calls(tmp: pathlib.Path) -> None:
    write_file(tmp / "a.kr", "mod b;\npub fn from_a() -> i32 { b::from_b() }\n")
    write_file(tmp / "b.kr", "mod a;\npub fn from_b() -> i32 { 1 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod a;\nfn main() -> i32 { if a::from_a() == 1 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "M2 mutual modules")
    _prove_ok(main, "M2 mutual modules")
    build_and_run(tmp, "m2", main, extra=["--unproved"])


def test_mutual_modules_single_item_use(tmp: pathlib.Path) -> None:
    write_file(tmp / "left.kr", "mod right;\nuse right::from_right;\nfn from_left() -> i32 { 1 }\nfn call_right() -> i32 { from_right() }\n")
    write_file(tmp / "right.kr", "mod left;\nuse left::from_left;\nfn from_right() -> i32 { from_left() }\n")
    main = write_file(
        tmp / "main.kr",
        "mod left;\nfn main() -> i32 { if left::call_right() == 1 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "M3 mutual use item")
    build_and_run(tmp, "m3", main, extra=["--unproved"])


def test_mutual_modules_disjoint_globs(tmp: pathlib.Path) -> None:
    write_file(tmp / "left.kr", "mod right;\nuse right::*;\nfn from_left() -> i32 { 2 }\nfn call_right() -> i32 { from_right() }\n")
    write_file(tmp / "right.kr", "mod left;\nuse left::*;\nfn from_right() -> i32 { from_left() }\n")
    main = write_file(
        tmp / "main.kr",
        "mod left;\nfn main() -> i32 { if left::call_right() == 2 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "M4 mutual globs")
    build_and_run(tmp, "m4", main, extra=["--unproved"])


def test_file_and_directory_module_conflict(tmp: pathlib.Path) -> None:
    write_file(tmp / "foo.kr", "fn x() -> i32 { 1 }\n")
    (tmp / "foo").mkdir()
    write_file(tmp / "foo" / "a.kr", "fn y() -> i32 { 2 }\n")
    main = write_file(tmp / "main.kr", "mod foo;\nfn main() -> i32 { 0 }\n")
    _reject_all(main, "K0003", "foo", "N1 both file and dir")


def test_missing_module_still_k0002(tmp: pathlib.Path) -> None:
    main = write_file(tmp / "main.kr", "mod missing;\nfn main() -> i32 { 0 }\n")
    _reject_all(main, "K0002", "missing", "N2 missing")
    empty = tmp / "empty"
    empty.mkdir()
    main_empty = write_file(tmp / "empty_main.kr", "mod empty;\nfn main() -> i32 { 0 }\n")
    _reject_all(main_empty, "K0002", "empty", "N2 empty dir")


def test_glob_ambiguity_across_modules(tmp: pathlib.Path) -> None:
    write_file(tmp / "a.kr", "pub fn f() -> i32 { 1 }\n")
    write_file(tmp / "b.kr", "pub fn f() -> i32 { 2 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod a;\nmod b;\nuse a::*;\nuse b::*;\nfn main() -> i32 { f() }\n",
    )
    _reject_all(main, "K0103", "ambiguous import", "N3 glob conflict")
    proc = run_krait("check", main)
    if "from" not in proc.stderr or "a" not in proc.stderr or "b" not in proc.stderr:
        raise AssertionError(proc.stderr)


def test_grouped_rename_ambiguity(tmp: pathlib.Path) -> None:
    write_file(tmp / "m.kr", "fn a() -> i32 { 1 }\nfn b() -> i32 { 2 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::{a as x};\nuse m::{b as x};\nfn main() -> i32 { x() }\n",
    )
    _reject_all(main, "K0103", "ambiguous import", "N4 rename conflict")


def test_duplicate_fn_across_member_files(tmp: pathlib.Path) -> None:
    math = tmp / "math"
    math.mkdir()
    write_file(math / "a.kr", "fn f() -> i32 { 1 }\n")
    write_file(math / "b.kr", "fn f() -> i32 { 2 }\n")
    main = write_file(tmp / "main.kr", "mod math;\nfn main() -> i32 { math::f() }\n")
    _reject_all(main, "K0101", "duplicate", "N5 duplicate member fn")


def test_explicit_non_pub_bare_name_after_glob(tmp: pathlib.Path) -> None:
    write_file(tmp / "m.kr", "pub fn a() -> i32 { 1 }\nfn b() -> i32 { 2 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::*;\nfn main() -> i32 { b() }\n",
    )
    _reject_all(main, "K0102", "b", "N6 explicit hidden")
    qualified = write_file(
        tmp / "qual.kr",
        "mod m;\nfn main() -> i32 { m::b() }\n",
    )
    assert_err_contains(run_krait("check", qualified), "K0102", label="N6 qualified hidden")


def test_empty_group_is_parse_error(tmp: pathlib.Path) -> None:
    write_file(tmp / "m.kr", "fn a() -> i32 { 1 }\n")
    main = write_file(tmp / "main.kr", "mod m;\nuse m::{};\nfn main() -> i32 { 0 }\n")
    _reject_all(main, "K0001", "", "N7 empty group")
    star = write_file(tmp / "star.kr", "use *;\nfn main() -> i32 { 0 }\n")
    assert_err_contains(run_krait("check", star), "K0001", label="N7 use star")
    bare = write_file(tmp / "baregroup.kr", "use {a, b};\nfn main() -> i32 { 0 }\n")
    assert_err_contains(run_krait("check", bare), "K0001", label="N7 use group without path")
    trail = write_file(tmp / "trail.kr", "mod m;\nuse m::;\nfn main() -> i32 { 0 }\n")
    assert_err_contains(run_krait("check", trail), "K0001", label="N7 trailing coloncolon")


def test_single_item_use_does_not_chase_reexports(tmp: pathlib.Path) -> None:
    write_file(tmp / "n.kr", "fn f() -> i32 { 9 }\n")
    write_file(tmp / "m.kr", "mod n;\nuse n::f;\nfn g() -> i32 { f() }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::f;\nfn main() -> i32 { f() }\n",
    )
    _reject_all(main, "K0102", "f", "single-item reexport")
    ok = write_file(
        tmp / "ok.kr",
        "mod m;\nuse m::g;\nfn main() -> i32 { if g() == 9 { 0 } else { 1 } }\n",
    )
    _check_ok(ok, "direct export g")


def test_glob_skips_reserved_names(tmp: pathlib.Path) -> None:
    write_file(
        tmp / "m.kr",
        "struct Buf { n: i32 }\n"
        "fn str_len() -> i32 { 3 }\n"
        "fn i32() -> i32 { 4 }\n"
        "fn forall() -> i32 { 5 }\n"
        "fn result(x: i32) -> i32 { x }\n"
        "fn old() -> i32 { 8 }\n"
        "fn ok() -> i32 { 7 }\n",
    )
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::*;\n"
        "fn id(x: i32) -> i32 ensures { result == x } { x }\n"
        "fn main() -> i32 {\n"
        "    let mut b: Buf = buf_new();\n"
        "    buf_push(&mut b, 1);\n"
        "    if str_len(\"hi\") == 2 && id(1) == 1 && ok() == 7 && buf_len(&b) == 1 { 0 } else { 1 }\n"
        "}\n",
    )
    _check_ok(main, "N9 reserved glob keeps language names")
    proved = run_krait("prove", main)
    assert_ok(proved, "N9 prove reserved glob")
    build_and_run(tmp, "n9", main, extra=["--unproved"])
    for name, call in (("result", "result(1)"), ("old", "old()"), ("i32", "i32()")):
        bare = write_file(
            tmp / f"bare_{name}.kr",
            f"mod m;\nuse m::*;\nfn main() -> i32 {{ {call} }}\n",
        )
        assert_err_contains(run_krait("check", bare), "K0102", name, f"N9 unbound {name}")
    bare_forall = write_file(
        tmp / "bare_forall.kr",
        "mod m;\nuse m::*;\nfn main() -> i32 { forall() }\n",
    )
    forall_proc = run_krait("check", bare_forall)
    if forall_proc.returncode == 0:
        raise AssertionError("N9 glob must not bind forall as a callable import")
    qualified = write_file(
        tmp / "qual_forall.kr",
        "mod m;\nfn main() -> i32 { if m::forall() == 5 && m::result(1) == 1 { 0 } else { 1 } }\n",
    )
    _check_ok(qualified, "N9 qualified reserved export still resolves")
    qualified_buf = write_file(
        tmp / "qual_buf.kr",
        "mod m;\nfn main() -> i32 {\n"
        "    let b: m::Buf = m::Buf { n: 1 };\n"
        "    if b.n == 1 { 0 } else { 1 }\n"
        "}\n",
    )
    _check_ok(qualified_buf, "N9 qualified Buf export still resolves")


def _fn_body(src: str, name: str) -> str:
    start = src.index(f"fn {name}(")
    nxt = src.find("\nfn ", start + 1)
    return src[start:] if nxt < 0 else src[start:nxt]


def test_reserved_glob_covers_lexer_keywords_and_builtin_types(tmp: pathlib.Path) -> None:
    del tmp
    lex = (ROOT / "selfhost" / "lex.kr").read_text(encoding="utf-8")
    cx_ty = (ROOT / "selfhost" / "cx_ty.kr").read_text(encoding="utf-8")
    imp = (ROOT / "selfhost" / "imp.kr").read_text(encoding="utf-8")
    keywords = set(re.findall(r'ident_is\(src, start, end, "([^"]+)"\)', _fn_body(lex, "keyword_kind")))
    builtin_types = set(re.findall(r'name_eq_lit\(&c\.tab, id, "([^"]+)"\)', _fn_body(cx_ty, "parse_type")))
    reserved_keywords = set(re.findall(r'reserved_word\(c, name, "([^"]+)"\)', _fn_body(imp, "reserved_keyword")))
    reserved_types = set(re.findall(r'reserved_word\(c, name, "([^"]+)"\)', _fn_body(imp, "reserved_type")))
    missing_keywords = sorted(keywords - reserved_keywords)
    missing_types = sorted(builtin_types - reserved_types)
    if missing_keywords or missing_types:
        raise AssertionError(
            "reserved glob set drifted from language sources: "
            f"keywords={missing_keywords} types={missing_types}"
        )


def test_glob_skips_reserved_async_and_slice_types(tmp: pathlib.Path) -> None:
    write_file(
        tmp / "m.kr",
        "pub struct Future { x: i32 }\n"
        "pub struct PinnedFuture { x: i32 }\n"
        "pub struct MappedSlice { x: i32 }\n"
        "pub struct SealedSlice { x: i32 }\n"
        "pub fn ok() -> i32 { 1 }\n",
    )
    future_main = write_file(
        tmp / "future.kr",
        "mod m;\nuse m::*;\n"
        "async fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    let f: Future = add(2, 3);\n"
        "    let pinned: PinnedFuture = pin(f);\n"
        "    if block_on(pinned) == 5 && ok() == 1 { 0 } else { 1 }\n"
        "}\n",
    )
    _check_ok(future_main, "N9 Future and PinnedFuture keep builtin meaning")
    build_and_run(tmp, "n9_future", future_main, extra=["--unproved"])

    mapped = tmp / "slice.bin"
    mapped.write_bytes(b"hello-map")
    slice_main = write_file(
        tmp / "slice.kr",
        "mod m;\nuse m::*;\n"
        "fn main() -> i32 {\n"
        f"    let path: str = \"{mapped}\";\n"
        "    let opened: usize = map_open(path);\n"
        "    if opened == 0 { return 1; }\n"
        "    let slice: MappedSlice = map_slice();\n"
        "    let sealed: SealedSlice = slice_seal(slice);\n"
        "    if slice_len(sealed) == 0 { return 2; }\n"
        "    if sealed[0] != 104 { return 3; }\n"
        "    if ok() == 1 { 0 } else { 4 }\n"
        "}\n",
    )
    _check_ok(slice_main, "N9 MappedSlice and SealedSlice keep builtin meaning")
    build_and_run(tmp, "n9_slice", slice_main, extra=["--unproved"])

    no_glob = write_file(
        tmp / "no_glob.kr",
        "mod m;\n"
        "async fn add(a: i32, b: i32) -> i32 { a + b }\n"
        "fn main() -> i32 {\n"
        "    let f: Future = add(2, 3);\n"
        "    if block_on(pin(f)) == 5 { 0 } else { 1 }\n"
        "}\n",
    )
    _check_ok(no_glob, "N9 Future works without glob")
    qualified = write_file(
        tmp / "qual_future.kr",
        "mod m;\nfn main() -> i32 {\n"
        "    let f: m::Future = m::Future { x: 1 };\n"
        "    if f.x == 1 { 0 } else { 1 }\n"
        "}\n",
    )
    _check_ok(qualified, "N9 qualified Future export still resolves")


def _predictable_list_tmp(dir_path: str) -> pathlib.Path:
    sanitized = dir_path.replace("/", "_")
    return pathlib.Path(f"/tmp/krait-ls-{sanitized}.txt")


def test_directory_listing_temp_path_is_unique(tmp: pathlib.Path) -> None:
    math = tmp / "math"
    math.mkdir()
    write_file(math / "add.kr", "fn add(x: i32, y: i32) -> i32 { x + y }\n")
    main = write_file(
        tmp / "main.kr",
        "mod math;\nfn main() -> i32 { if math::add(1, 2) == 3 { 0 } else { 1 } }\n",
    )
    predictable = _predictable_list_tmp(str(math))
    if predictable.exists():
        if predictable.is_dir():
            predictable.rmdir()
        else:
            predictable.unlink()
    predictable.mkdir()
    try:
        _check_ok(main, "directory listing ignores predictable temp path")
        build_and_run(tmp, "list_tmp", main, extra=["--unproved"])
    finally:
        if predictable.is_dir():
            predictable.rmdir()
        elif predictable.exists():
            predictable.unlink()


def test_glob_does_not_chase_reexports(tmp: pathlib.Path) -> None:
    write_file(tmp / "n.kr", "fn f() -> i32 { 9 }\n")
    write_file(tmp / "m.kr", "mod n;\nuse n::f;\nfn g() -> i32 { f() }\n")
    main = write_file(
        tmp / "main.kr",
        "mod m;\nuse m::*;\nfn main() -> i32 { f() }\n",
    )
    _reject_all(main, "K0102", "f", "N8 no reexport chase")
    ok = write_file(
        tmp / "ok.kr",
        "mod m;\nuse m::*;\nfn main() -> i32 { if g() == 9 { 0 } else { 1 } }\n",
    )
    _check_ok(ok, "N8 g still exported")


def test_grouped_missing_export_is_unresolved(tmp: pathlib.Path) -> None:
    write_file(tmp / "m.kr", "fn a() -> i32 { 1 }\n")
    main = write_file(tmp / "main.kr", "mod m;\nuse m::{a, missing};\nfn main() -> i32 { a() }\n")
    assert_err_contains(run_krait("check", main), "K0102", "missing", "grouped missing")


def test_imported_struct_in_fn_signature(tmp: pathlib.Path) -> None:
    write_file(tmp / "lex.kr", "struct Tokens { n: i32 }\nfn tok_n(t: &Tokens) -> i32 { t.n }\n")
    main = write_file(
        tmp / "main.kr",
        "mod lex;\nuse lex::Tokens;\nfn id(x: &Tokens) -> &Tokens { x }\n"
        "fn main() -> i32 { 0 }\n",
    )
    _check_ok(main, "imported struct signature")
    grouped = write_file(
        tmp / "grouped.kr",
        "mod lex;\nuse lex::{Tokens, tok_n};\nfn id(x: &Tokens) -> i32 { tok_n(x) }\n"
        "fn main() -> i32 { 0 }\n",
    )
    _check_ok(grouped, "grouped imported struct signature")
    globbed = write_file(
        tmp / "globbed.kr",
        "mod lex;\nuse lex::*;\nfn id(x: &Tokens) -> &Tokens { x }\n"
        "fn main() -> i32 { 0 }\n",
    )
    _check_ok(globbed, "glob imported struct signature")
    build_and_run(tmp, "imported_sig", main, extra=["--unproved"])


def test_directory_member_nested_mod(tmp: pathlib.Path) -> None:
    math = tmp / "math"
    math.mkdir()
    write_file(math / "wrap.kr", "mod nested;\nfn via() -> i32 { nested::one() }\n")
    write_file(math / "nested.kr", "fn one() -> i32 { 1 }\n")
    main = write_file(
        tmp / "main.kr",
        "mod math;\nfn main() -> i32 { if math::via() == 1 { 0 } else { 1 } }\n",
    )
    _check_ok(main, "nested file beside member")
    build_and_run(tmp, "nested_member", main, extra=["--unproved"])
