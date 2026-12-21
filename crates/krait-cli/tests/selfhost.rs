use krait_adapters::{LlvmBackend, Z3Solver};
use krait_application::{build_source, compile_to_mir, BuildOptions};
use krait_domain::TargetTriple;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn dummy(output: PathBuf) -> BuildOptions {
    let cache = output
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("out")
        .to_string();
    BuildOptions {
        target: TargetTriple::host(),
        // Stage-0 self-host code is compiled unproved: loop increments are not
        // yet covered by contracts, so overflow obligations stay as panics.
        proved: false,
        release: false,
        emit_llvm: false,
        incremental: false,
        output,
        cache_dir: PathBuf::from(format!("/tmp/krait-selfhost-cache-{cache}")),
        crate_type: "bin".into(),
    }
}

#[test]
fn print_str_flushes_without_newline() {
    let src = r#"
        fn main() -> i32 {
            print_str("flushed");
            0
        }
    "#;
    let out = PathBuf::from("/tmp/krait-print-str-flush");
    let report = build_source("print.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let output = Command::new(&out).output().expect("run");
    assert!(output.status.success(), "{:?}", output);
    assert_eq!(String::from_utf8_lossy(&output.stdout), "flushed");
}

#[test]
fn str_enum_and_file_io_run() {
    let src = r#"
        enum Kind { Fn, Ident, Eof }
        fn tag(k: Kind) -> i32 {
            match k {
                Kind::Fn => 1,
                Kind::Ident => 2,
                Kind::Eof => 0,
            }
        }
        fn main() -> i32 {
            let n: usize = str_len("krait");
            if n != 5 { return 1; }
            if str_byte("krait", 0) != 107 { return 2; }
            if tag(Kind::Ident) != 2 { return 3; }
            let src: str = read_file("examples/add.kr");
            if str_len(src) < 10 { return 4; }
            0
        }
    "#;
    let mir = compile_to_mir("io.kr", src);
    assert!(mir.is_ok(), "{:?}", mir.err());
    let out = PathBuf::from("/tmp/krait-selfhost-io");
    let report = build_source("io.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .status()
        .expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn krait_lexer_written_in_krait_counts_tokens() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../selfhost/lexer.kr");
    let src = fs::read_to_string(&path).expect("selfhost/lexer.kr");
    let out = PathBuf::from("/tmp/krait-selfhost-lexer");
    let report = build_source(
        "selfhost/lexer.kr",
        &src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(out.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let output = Command::new(&out)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .arg("examples/add.kr")
        .output()
        .expect("run lexer");
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let stdout = String::from_utf8_lossy(&output.stdout);
    let n: i32 = stdout.trim().parse().expect("token count");
    assert!(n >= 20, "add.kr should lex to many tokens, got {n}");
}

#[test]
fn krait_parser_written_in_krait_counts_functions() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../selfhost/parser.kr");
    let src = fs::read_to_string(&path).expect("selfhost/parser.kr");
    let out = PathBuf::from("/tmp/krait-selfhost-parser");
    let report = build_source(
        "selfhost/parser.kr",
        &src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(out.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let output = Command::new(&out)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .output()
        .expect("run parser");
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let stdout = String::from_utf8_lossy(&output.stdout);
    let n: i32 = stdout.trim().parse().expect("function count");
    assert_eq!(n, 2, "add.kr has add and main");
}

#[test]
fn struct_fields_compile_and_run() {
    let src = r#"
        struct Point { x: i32, y: i32 }
        fn sum(p: Point) -> i32 { p.x + p.y }
        fn main() -> i32 {
            let p: Point = Point { x: 2, y: 3 };
            if sum(p) == 5 { 0 } else { 1 }
        }
    "#;
    let mir = compile_to_mir("point.kr", src);
    assert!(mir.is_ok(), "{:?}", mir.err());
    let out = PathBuf::from("/tmp/krait-selfhost-struct");
    let report = build_source("point.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn growable_byte_buffer_compile_and_run() {
    let src = r#"
        fn main() -> i32 {
            let mut b: Buf = buf_new();
            buf_push(&mut b, 7);
            buf_push(&mut b, 9);
            if buf_len(&b) != 2 { return 1; }
            if buf_byte(&b, 0) != 7 { return 2; }
            if buf_byte(&b, 1) != 9 { return 3; }
            0
        }
    "#;
    let mir = compile_to_mir("buf.kr", src);
    assert!(mir.is_ok(), "{:?}", mir.err());
    let out = PathBuf::from("/tmp/krait-selfhost-buf");
    let report = build_source("buf.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn file_module_qualified_call_compile_and_run() {
    let dir = PathBuf::from("/tmp/krait-selfhost-mod");
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join("math.kr"),
        "fn add(a: i32, b: i32) -> i32 { a + b }\n",
    )
    .unwrap();
    let src = r#"
        mod math;
        fn main() -> i32 {
            if math::add(2, 3) == 5 { 0 } else { 1 }
        }
    "#;
    let main_path = dir.join("main.kr");
    fs::write(&main_path, src).unwrap();
    let mir = compile_to_mir(main_path.to_str().unwrap(), src);
    assert!(mir.is_ok(), "{:?}", mir.err());
    let out = PathBuf::from("/tmp/krait-selfhost-mod-bin");
    let report = build_source(
        main_path.to_str().unwrap(),
        src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(out.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn unit_else_if_chain_compiles_and_runs() {
    let src = r#"
        fn classify(b: u8) -> i32 {
            let mut n: i32 = 0;
            if b == 1 {
                n = 1;
            } else if b == 2 {
                n = 2;
            } else {
                n = 3;
            }
            n
        }
        fn main() -> i32 {
            if classify(2) == 2 { 0 } else { 1 }
        }
    "#;
    let out = PathBuf::from("/tmp/krait-selfhost-elseif");
    let report = build_source("elseif.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}
