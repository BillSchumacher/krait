use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver(name: &str) -> PathBuf {
    let out = PathBuf::from(format!("/tmp/krait-selfhost-gaps-{name}"));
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

fn check_err(driver: &Path, path: &str, code: &str) {
    let rejected = krait(driver, &["check", path]);
    assert_eq!(rejected.status.code(), Some(1), "{path}");
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains(code), "{path}: {err}");
}

#[test]
fn selfhost_rejects_borrow_loop_and_missing_module_gaps() {
    let driver = build_driver("reject-cc");

    write_src(
        "/tmp/krait-gap-borrow.kr",
        "fn main() -> i32 {\n    let mut x: i32 = 1;\n    let a: &mut i32 = &mut x;\n    let b: &mut i32 = &mut x;\n    0\n}\n",
    );
    check_err(&driver, "/tmp/krait-gap-borrow.kr", "K0402");

    write_src(
        "/tmp/krait-gap-shared.kr",
        "fn main() -> i32 {\n    let mut x: i32 = 1;\n    let a: &i32 = &x;\n    let b: &i32 = &x;\n    0\n}\n",
    );
    let shared = krait(&driver, &["check", "/tmp/krait-gap-shared.kr"]);
    assert!(
        shared.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&shared.stdout),
        String::from_utf8_lossy(&shared.stderr)
    );

    write_src(
        "/tmp/krait-gap-assign.kr",
        "fn main() -> i32 {\n    let mut x: i32 = 1;\n    let a: &mut i32 = &mut x;\n    x = 2;\n    0\n}\n",
    );
    check_err(&driver, "/tmp/krait-gap-assign.kr", "K0403");

    write_src(
        "/tmp/krait-gap-temp.kr",
        "fn bump(x: &mut i32) { }\nfn main() -> i32 {\n    let mut x: i32 = 1;\n    bump(&mut x);\n    bump(&mut x);\n    0\n}\n",
    );
    let temps = krait(&driver, &["check", "/tmp/krait-gap-temp.kr"]);
    assert!(
        temps.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&temps.stdout),
        String::from_utf8_lossy(&temps.stderr)
    );

    write_src(
        "/tmp/krait-gap-loop.kr",
        "fn main() -> i32 {\n    let mut step: i32 = 0;\n    while step < 40 {\n        step = step + 1;\n    }\n    0\n}\n",
    );
    check_err(&driver, "/tmp/krait-gap-loop.kr", "K0302");
    let unproved = krait(&driver, &["check", "/tmp/krait-gap-loop.kr", "--unproved"]);
    assert!(
        unproved.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&unproved.stdout),
        String::from_utf8_lossy(&unproved.stderr)
    );

    check_err(&driver, "examples/lex_sample.kr", "K0002");

    for src in [
        "examples/add.kr",
        "examples/array.kr",
        "examples/at.kr",
        "examples/dot_bf16.kr",
        "examples/matmul_bf16.kr",
        "examples/nested.kr",
    ] {
        let checked = krait(&driver, &["check", src]);
        assert!(
            checked.status.success(),
            "{src} stdout={} stderr={}",
            String::from_utf8_lossy(&checked.stdout),
            String::from_utf8_lossy(&checked.stderr)
        );
    }
}

#[test]
fn selfhost_unproved_array_store_builds_and_runs() {
    let driver = build_driver("store-cc");
    write_src(
        "/tmp/krait-gap-store.kr",
        "fn main() -> i32 {\n    let mut w: [i32; 2] = [1, 2];\n    w[0] = 7;\n    if w[0] == 7 { 0 } else { 1 }\n}\n",
    );
    let built = krait(
        &driver,
        &[
            "build",
            "/tmp/krait-gap-store.kr",
            "--unproved",
            "--static",
            "-o",
            "/tmp/krait-gap-store",
        ],
    );
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let ran = Command::new("/tmp/krait-gap-store")
        .status()
        .expect("run array store");
    assert!(ran.success(), "{ran}");
}
