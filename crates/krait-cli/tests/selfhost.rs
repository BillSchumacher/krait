use krait_adapters::{LlvmBackend, Z3Solver};
use krait_application::{build_source, compile_to_mir, BuildOptions};
use krait_domain::TargetTriple;
use std::fs;
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};

static KRAITC_SEQ: AtomicUsize = AtomicUsize::new(0);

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
        link: krait_domain::LinkMode::Default,
    }
}

#[test]
fn argv_builtins_read_cli_args() {
    let src = r#"
        fn main() -> i32 {
            if arg_count() < 2 { return 1; }
            let a: str = arg(1);
            if str_len(a) != 5 { return 2; }
            if str_byte(a, 0) != 104 { return 3; }
            if str_byte(a, 4) != 111 { return 4; }
            0
        }
    "#;
    let mir = compile_to_mir("argv.kr", src);
    assert!(mir.is_ok(), "{:?}", mir.err());
    let out = PathBuf::from("/tmp/krait-selfhost-argv");
    let report = build_source("argv.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).arg("hello").status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn bool_not_compiles_and_runs() {
    let src = r#"
        fn yes() -> bool { true }
        fn main() -> i32 {
            if !yes() { return 1; }
            if !false { 0 } else { 2 }
        }
    "#;
    let out = PathBuf::from("/tmp/krait-selfhost-not");
    let report = build_source("not.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn nested_struct_field_assign_compiles_and_runs() {
    let src = r#"
        struct Inner { err: i32 }
        struct Outer { tab: Inner }
        fn main() -> i32 {
            let mut o: Outer = Outer { tab: Inner { err: 0 } };
            o.tab.err = 1;
            if o.tab.err == 1 { 0 } else { 1 }
        }
    "#;
    let out = PathBuf::from("/tmp/krait-selfhost-nested-field");
    let report = build_source("nested.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn mixed_width_integer_add_compiles_and_runs() {
    let src = r#"
        fn main() -> i32 {
            let n: usize = 13;
            let d: u8 = (48 + (n % 10)) as u8;
            if d == 51 { 0 } else { 1 }
        }
    "#;
    let out = PathBuf::from("/tmp/krait-selfhost-mixint");
    let report = build_source("mixint.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn integer_casts_narrow_and_widen() {
    let src = r#"
        fn main() -> i32 {
            let n: usize = 513;
            let lo: u8 = (n % 256) as u8;
            let wide: usize = lo as usize;
            if lo == 1 && wide == 1 { 0 } else { 1 }
        }
    "#;
    let out = PathBuf::from("/tmp/krait-selfhost-cast");
    let report = build_source("cast.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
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
fn krait_lexer_tokenizes_selfhost_subset() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../selfhost/lexdump.kr");
    let src = fs::read_to_string(&path).expect("selfhost/lexdump.kr");
    let out = PathBuf::from("/tmp/krait-selfhost-lexdump");
    let report = build_source(
        path.to_str().unwrap(),
        &src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(out.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let output = Command::new(&out)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .output()
        .expect("run lexdump");
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let stdout = String::from_utf8_lossy(&output.stdout);
    let lines: Vec<&str> = stdout.lines().collect();
    assert_eq!(
        lines,
        ["1", "1", "1", "1", "1"],
        "lex_sample.kr counts: str, struct, mod, use, percent; got {stdout:?}"
    );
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
        path.to_str().unwrap(),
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
    let lines: Vec<&str> = stdout.lines().collect();
    assert_eq!(
        lines,
        ["2", "2", "1", "1", "1"],
        "add.kr parse counts: fns, params, lets, ifs, calls; got {stdout:?}"
    );
}

fn runtime_lib() -> PathBuf {
    let mut roots = vec![
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../target/debug"),
        PathBuf::from("target/debug"),
    ];
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            roots.push(dir.to_path_buf());
            roots.push(dir.join(".."));
        }
    }
    for root in roots {
        let direct = root.join("libkrait_runtime.a");
        if direct.exists() {
            return direct;
        }
        let deps = root.join("deps");
        if let Ok(entries) = std::fs::read_dir(&deps) {
            for e in entries.flatten() {
                let name = e.file_name();
                let name = name.to_string_lossy();
                if name.starts_with("libkrait_runtime") && name.ends_with(".a") {
                    return e.path();
                }
            }
        }
    }
    panic!("libkrait_runtime.a not found");
}

fn compile_generated_c(c_path: &str, bin_path: &str) {
    let status = Command::new("clang")
        .args([
            c_path,
            runtime_lib().to_str().unwrap(),
            "-lpthread",
            "-ldl",
            "-lm",
            "-o",
            bin_path,
        ])
        .status()
        .expect("clang generated C");
    assert!(status.success(), "{status}");
}

fn build_kraitc() -> PathBuf {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../selfhost/krait.kr");
    let src = fs::read_to_string(&path).expect("selfhost/krait.kr");
    let id = KRAITC_SEQ.fetch_add(1, Ordering::SeqCst);
    let out = PathBuf::from(format!("/tmp/krait-selfhost-kraitc-{id}"));
    let report = build_source(
        path.to_str().unwrap(),
        &src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(out.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    out
}

#[test]
fn krait_compiler_written_in_krait_compiles_add() {
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(["examples/add.kr", "/tmp/kraitc-add.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-add.c", "/tmp/kraitc-add");
    let run = Command::new("/tmp/kraitc-add").status().expect("run add");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_compiles_subset() {
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(["examples/subset.kr", "/tmp/kraitc-subset.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-subset.c", "/tmp/kraitc-subset");
    let run = Command::new("/tmp/kraitc-subset")
        .status()
        .expect("run subset");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_compiles_qualified_type() {
    let dir = PathBuf::from("/tmp/kraitc-qual-type");
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join("toks.kr"),
        "struct Tokens { n: i32 }\nfn make() -> Tokens { Tokens { n: 3 } }\n",
    )
    .unwrap();
    let main_path = dir.join("main.kr");
    fs::write(
        &main_path,
        "mod toks;\nfn main() -> i32 {\n    let t: toks::Tokens = toks::make();\n    if t.n == 3 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .args([main_path.to_str().unwrap(), "/tmp/kraitc-qual-type.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-qual-type.c", "/tmp/kraitc-qual-type-bin");
    let run = Command::new("/tmp/kraitc-qual-type-bin")
        .status()
        .expect("run qualified type");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_compiles_module_struct_field() {
    let dir = PathBuf::from("/tmp/kraitc-mod-field");
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join("tab.kr"), "struct Tab { err: i32 }\n").unwrap();
    let main_path = dir.join("main.kr");
    fs::write(
        &main_path,
        "mod tab;\nuse tab::Tab;\nstruct Cc { tab: Tab }\nfn main() -> i32 {\n    let mut c: Cc = Cc { tab: Tab { err: 0 } };\n    c.tab.err = 1;\n    if c.tab.err == 1 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .args([main_path.to_str().unwrap(), "/tmp/kraitc-mod-field.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-mod-field.c", "/tmp/kraitc-mod-field-bin");
    let run = Command::new("/tmp/kraitc-mod-field-bin")
        .status()
        .expect("run module field");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_compiles_module_builtin_call() {
    let dir = PathBuf::from("/tmp/kraitc-mod-builtin");
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join("text.kr"),
        "fn n(s: str) -> usize { str_len(s) }\n",
    )
    .unwrap();
    let main_path = dir.join("main.kr");
    fs::write(
        &main_path,
        "mod text;\nuse text::n;\nfn main() -> i32 {\n    if n(\"krait\") == 5 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .args([main_path.to_str().unwrap(), "/tmp/kraitc-mod-builtin.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-mod-builtin.c", "/tmp/kraitc-mod-builtin-bin");
    let run = Command::new("/tmp/kraitc-mod-builtin-bin")
        .status()
        .expect("run module builtin");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_compiles_module_struct_literal() {
    let dir = PathBuf::from("/tmp/kraitc-mod-struct");
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join("toks.kr"),
        "struct Tokens { n: i32 }\nfn make() -> Tokens { Tokens { n: 3 } }\n",
    )
    .unwrap();
    let main_path = dir.join("main.kr");
    fs::write(
        &main_path,
        "mod toks;\nuse toks::Tokens;\nuse toks::make;\nfn main() -> i32 {\n    let t: Tokens = make();\n    if t.n == 3 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .args([main_path.to_str().unwrap(), "/tmp/kraitc-mod-struct.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-mod-struct.c", "/tmp/kraitc-mod-struct-bin");
    let run = Command::new("/tmp/kraitc-mod-struct-bin")
        .status()
        .expect("run module struct");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_compiles_nested_builtin_call() {
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(["examples/nested.kr", "/tmp/kraitc-nested.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-nested.c", "/tmp/kraitc-nested");
    let run = Command::new("/tmp/kraitc-nested")
        .status()
        .expect("run nested");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_rejects_type_error() {
    let kraitc = build_kraitc();
    let output = Command::new(&kraitc)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(["examples/type_error.kr", "/tmp/kraitc-bad.c"])
        .output()
        .expect("run kraitc");
    assert!(!output.status.success(), "type error should be rejected");
}

#[test]
fn krait_codegen_written_in_krait_emits_runnable_c() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../selfhost/codegen.kr");
    let src = fs::read_to_string(&path).expect("selfhost/codegen.kr");
    let out = PathBuf::from("/tmp/krait-selfhost-codegen");
    let report = build_source(
        path.to_str().unwrap(),
        &src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(out.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .status()
        .expect("run codegen");
    assert!(status.success(), "{status}");
    let c_src = fs::read_to_string("/tmp/krait-selfhost-add.c").expect("generated C");
    assert!(c_src.contains("add"), "{c_src}");
    let cc = Command::new("clang")
        .args(["/tmp/krait-selfhost-add.c", "-o", "/tmp/krait-selfhost-add"])
        .status()
        .expect("clang");
    assert!(cc.success(), "{cc}");
    let run = Command::new("/tmp/krait-selfhost-add")
        .status()
        .expect("run generated add");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_typeck_written_in_krait_accepts_add() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../selfhost/typeck.kr");
    let src = fs::read_to_string(&path).expect("selfhost/typeck.kr");
    let out = PathBuf::from("/tmp/krait-selfhost-typeck");
    let report = build_source(
        path.to_str().unwrap(),
        &src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(out.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let output = Command::new(&out)
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .output()
        .expect("run typeck");
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let stdout = String::from_utf8_lossy(&output.stdout);
    let lines: Vec<&str> = stdout.lines().collect();
    assert_eq!(lines, ["0", "1"], "add.kr ok, type_error.kr rejected; got {stdout:?}");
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
fn buf_str_round_trip_writes_text() {
    let src = r#"
        fn main() -> i32 {
            let mut b: Buf = buf_new();
            buf_push(&mut b, 104);
            buf_push(&mut b, 105);
            let s: str = buf_str(&b);
            if str_len(s) != 2 { return 1; }
            if str_byte(s, 0) != 104 { return 2; }
            write_file("/tmp/krait-buf-str.txt", s)
        }
    "#;
    let out = PathBuf::from("/tmp/krait-selfhost-buf-str");
    let report = build_source("buf_str.kr", src, &Z3Solver, &LlvmBackend, &dummy(out.clone()));
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
    let text = fs::read_to_string("/tmp/krait-buf-str.txt").unwrap();
    assert_eq!(text, "hi");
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
fn file_module_struct_fields_compile_and_run() {
    let dir = PathBuf::from("/tmp/krait-selfhost-mod-struct");
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join("toks.kr"),
        "struct Tokens { n: i32 }\nfn make() -> Tokens { Tokens { n: 3 } }\n",
    )
    .unwrap();
    let src = r#"
        mod toks;
        use toks::Tokens;
        use toks::make;
        fn main() -> i32 {
            let t: Tokens = make();
            if t.n == 3 { 0 } else { 1 }
        }
    "#;
    let main_path = dir.join("main.kr");
    fs::write(&main_path, src).unwrap();
    let mir = compile_to_mir(main_path.to_str().unwrap(), src);
    assert!(mir.is_ok(), "{:?}", mir.err());
    let out = PathBuf::from("/tmp/krait-selfhost-mod-struct-bin");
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

#[test]
fn krait_compiler_written_in_krait_infers_unannotated_struct_let() {
    let dir = PathBuf::from("/tmp/kraitc-infer-let");
    fs::create_dir_all(&dir).unwrap();
    let main_path = dir.join("main.kr");
    fs::write(
        &main_path,
        "struct Point { x: i32 }\nfn make() -> Point { Point { x: 4 } }\nfn main() -> i32 {\n    let p = make();\n    if p.x == 4 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .args([main_path.to_str().unwrap(), "/tmp/kraitc-infer-let.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-infer-let.c", "/tmp/kraitc-infer-let-bin");
    let run = Command::new("/tmp/kraitc-infer-let-bin")
        .status()
        .expect("run inferred let");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_emits_struct_if_expression() {
    let dir = PathBuf::from("/tmp/kraitc-if-struct");
    fs::create_dir_all(&dir).unwrap();
    let main_path = dir.join("main.kr");
    fs::write(
        &main_path,
        "struct Point { x: i32 }\nfn pick(b: bool) -> Point {\n    if b { Point { x: 1 } } else { Point { x: 2 } }\n}\nfn main() -> i32 {\n    let p: Point = pick(true);\n    if p.x == 1 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .args([main_path.to_str().unwrap(), "/tmp/kraitc-if-struct.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/kraitc-if-struct.c", "/tmp/kraitc-if-struct-bin");
    let run = Command::new("/tmp/kraitc-if-struct-bin")
        .status()
        .expect("run struct if");
    assert!(run.success(), "{run}");
}

#[test]
fn krait_compiler_written_in_krait_keeps_module_fn_over_foreign_alias() {
    let dir = PathBuf::from("/tmp/kraitc-alias-shadow");
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join("util.kr"), "fn tag() -> i32 { 1 }\n").unwrap();
    fs::write(
        dir.join("lex.kr"),
        "fn tag() -> i32 { 2 }\nfn get() -> i32 { tag() }\n",
    )
    .unwrap();
    fs::write(
        dir.join("tab.kr"),
        "mod util;\nuse util::tag;\nfn from_util() -> i32 { tag() }\n",
    )
    .unwrap();
    let main_path = dir.join("main.kr");
    fs::write(
        &main_path,
        "mod lex;\nmod tab;\nuse lex::get;\nuse tab::from_util;\nfn main() -> i32 {\n    if get() == 2 && from_util() == 1 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let kraitc = build_kraitc();
    let status = Command::new(&kraitc)
        .args([main_path.to_str().unwrap(), "/tmp/kraitc-alias-shadow.c"])
        .status()
        .expect("run kraitc");
    assert!(status.success(), "{status}");
    compile_generated_c(
        "/tmp/kraitc-alias-shadow.c",
        "/tmp/kraitc-alias-shadow-bin",
    );
    let run = Command::new("/tmp/kraitc-alias-shadow-bin")
        .status()
        .expect("run alias shadow");
    assert!(run.success(), "{run}");
}
