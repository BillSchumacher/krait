use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-unit-cc");
    let built = Command::new(host())
        .current_dir(repo_root())
        .args([
            "build",
            "selfhost/krait.kr",
            "--unproved",
            "--static",
            "-o",
            out.to_str().unwrap(),
        ])
        .output()
        .expect("build selfhost compiler");
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    out
}

fn krait(driver: &Path, args: &[&str]) -> std::process::Output {
    Command::new(driver)
        .current_dir(repo_root())
        .args(args)
        .output()
        .expect("run selfhost compiler")
}

fn write_src(path: &str, src: &str) {
    std::fs::write(path, src).unwrap();
}

fn build_emit_run(driver: &Path, src: &str, c_path: &str, bin: &str, needles: &[&str]) {
    let built = krait(
        driver,
        &["build", src, "--static", "--emit-c", c_path, "-o", bin],
    );
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let csrc = std::fs::read_to_string(c_path).unwrap();
    for needle in needles {
        assert!(csrc.contains(needle), "{needle}\n{csrc}");
    }
    let ran = Command::new(bin).status().expect("run built program");
    assert!(ran.success(), "{ran}");
}

#[test]
fn selfhost_compiles_unit_type() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-unit-nop.kr",
        "fn nop() -> () { print_i32(1); }\nfn main() -> i32 { nop(); 0 }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-unit-nop.kr",
        "/tmp/krait-unit-nop.c",
        "/tmp/krait-unit-nop-bin",
        &["void nop(void)"],
    );

    write_src(
        "/tmp/krait-unit-let.kr",
        "fn nop() -> () { print_i32(1); }\nfn main() -> i32 {\n    let u: () = nop();\n    let v: () = u;\n    print_i32(2);\n    0\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-unit-let.kr",
        "/tmp/krait-unit-let.c",
        "/tmp/krait-unit-let-bin",
        &["int u;", "int v;"],
    );

    write_src(
        "/tmp/krait-unit-param.kr",
        "fn take(u: ()) -> i32 { print_i32(3); 0 }\nfn main() -> i32 { take(print_i32(1)) }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-unit-param.kr",
        "/tmp/krait-unit-param.c",
        "/tmp/krait-unit-param-bin",
        &["int take(int"],
    );

    write_src(
        "/tmp/krait-unit-main.kr",
        "fn main() -> () { print_i32(0); }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-unit-main.kr",
        "/tmp/krait-unit-main.c",
        "/tmp/krait-unit-main-bin",
        &["void krait_user_main(void)", "return 0;"],
    );

    write_src(
        "/tmp/krait-unit-mismatch.kr",
        "fn main() -> i32 { let u: () = 1; 0 }\n",
    );
    let mismatch = krait(&driver, &["check", "/tmp/krait-unit-mismatch.kr"]);
    assert_eq!(mismatch.status.code(), Some(1));
    let err = String::from_utf8_lossy(&mismatch.stderr);
    assert!(err.contains("K0201"), "{err}");

    write_src(
        "/tmp/krait-unit-expr.kr",
        "fn main() -> i32 { let u: () = (); 0 }\n",
    );
    let expr = krait(&driver, &["check", "/tmp/krait-unit-expr.kr"]);
    assert_eq!(expr.status.code(), Some(1));
}
