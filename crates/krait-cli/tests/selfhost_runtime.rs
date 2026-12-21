use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn capture(bin: &Path, args: &[&str]) -> std::process::Output {
    Command::new(bin)
        .current_dir(repo_root())
        .args(args)
        .output()
        .expect("run krait")
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-runtime");
    let built = capture(
        &host(),
        &[
            "build",
            "selfhost/krait.kr",
            "--unproved",
            "-o",
            out.to_str().unwrap(),
        ],
    );
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    out
}

#[test]
fn selfhost_links_without_the_rust_runtime_archive() {
    let driver = build_driver();
    let emitted = capture(
        &driver,
        &[
            "build",
            "examples/add.kr",
            "--emit-c",
            "/tmp/krait-runtime-add.c",
        ],
    );
    assert!(
        emitted.status.success(),
        "{}",
        String::from_utf8_lossy(&emitted.stderr)
    );
    let c = std::fs::read_to_string("/tmp/krait-runtime-add.c").expect("add.c");
    for sym in [
        "unsigned long krait_str_len(void*);",
        "void* krait_buf_new(void);",
        "int krait_exec(void*, void**);",
        "void krait_args_init(int, void*);",
        "int krait_sys_spawn(unsigned long, unsigned long);",
    ] {
        assert!(c.contains(sym), "missing {sym}");
    }
    assert!(
        !c.contains("static unsigned long krait_str_len"),
        "user C must declare the runtime, not define it"
    );
    let runtime_src = std::fs::read_to_string(repo_root().join("selfhost/runtime.kr")).unwrap();
    assert!(runtime_src.contains("fn str_len"));
    assert!(runtime_src.contains("fn exec"));
    let asm = std::fs::read_to_string(repo_root().join("selfhost/rt_amd64.s")).unwrap();
    assert!(asm.contains("krait_sys_spawn"));
    assert!(asm.contains("execvpe"));
    let linked = capture(
        &driver,
        &[
            "build",
            "examples/add.kr",
            "--static",
            "-o",
            "/tmp/krait-runtime-add",
        ],
    );
    assert!(
        linked.status.success(),
        "{}",
        String::from_utf8_lossy(&linked.stderr)
    );
    assert!(Command::new("/tmp/krait-runtime-add").status().unwrap().success());

    let src = r#"
        fn push_str(b: &mut Buf, s: str) {
            let mut i: usize = 0;
            while i < str_len(s) {
                buf_push(b, str_byte(s, i));
                i = i + 1;
            }
            buf_push(b, 0);
        }
        fn main() -> i32 {
            let mut b: Buf = buf_new();
            buf_push(&mut b, 65);
            if buf_len(&b) != 1 { return 2; }
            if buf_byte(&b, 0) != 65 { return 3; }
            if str_len(buf_str(&b)) != 1 { return 4; }
            if write_file("/tmp/krait-selfhost-rt.txt", "hi") != 0 { return 5; }
            if str_len(read_file("/tmp/krait-selfhost-rt.txt")) != 2 { return 6; }
            if str_byte(read_file("/tmp/krait-selfhost-rt.txt"), 0) != 104 { return 7; }
            if file_ok("/tmp/krait-selfhost-rt.txt") != 1 { return 8; }
            if file_ok("/tmp/krait-no-such-selfhost-rt") != 0 { return 9; }
            let mut args: Buf = buf_new();
            push_str(&mut args, "-c");
            push_str(&mut args, "exit 9");
            if exec("/bin/sh", &args) != 9 { return 10; }
            let mut empty: Buf = buf_new();
            if exec("/bin/true", &empty) != 0 { return 11; }
            if exec("true", &empty) != 0 { return 12; }
            if exec("/tmp/krait-missing-selfhost-rt", &empty) != 127 { return 13; }
            if arg_count() < 1 { return 14; }
            if str_len(arg(0)) == 0 { return 15; }
            print_str("ok");
            eprint_str("e");
            print_i32(7);
            0
        }
    "#;
    std::fs::write("/tmp/krait-selfhost-rt.kr", src).unwrap();
    let ran = capture(
        &driver,
        &[
            "build",
            "/tmp/krait-selfhost-rt.kr",
            "--unproved",
            "--static",
            "-o",
            "/tmp/krait-selfhost-rt",
        ],
    );
    assert!(
        ran.status.success(),
        "{}",
        String::from_utf8_lossy(&ran.stderr)
    );
    let out = Command::new("/tmp/krait-selfhost-rt")
        .output()
        .expect("run runtime program");
    assert!(
        out.status.success(),
        "status={:?} stdout={} stderr={}",
        out.status.code(),
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
    assert_eq!(out.stdout, b"ok7\n");
    assert_eq!(out.stderr, b"e");
}
