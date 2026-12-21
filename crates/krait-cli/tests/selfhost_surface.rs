use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-surface-cc");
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

fn build_and_run(driver: &Path, src: &str, bin: &str) {
    let checked = krait(driver, &["check", src]);
    assert!(
        checked.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&checked.stdout),
        String::from_utf8_lossy(&checked.stderr)
    );
    let built = krait(driver, &["build", src, "--static", "-o", bin]);
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let ran = Command::new(bin).status().expect("run built program");
    assert!(ran.success(), "{ran}");
}

fn check_err(driver: &Path, path: &str, message: &str) {
    let rejected = krait(driver, &["check", path]);
    assert_eq!(rejected.status.code(), Some(1), "{path}");
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0201"), "{path}: {err}");
    assert!(err.contains(message), "{path}: {err}");
}

#[test]
fn selfhost_compiles_enums_match_extern_and_f64() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-surface-enum.kr",
        "enum Color { Red, Blue }\nfn tag(c: Color) -> i32 {\n    match c {\n        Color::Red => 1,\n        Color::Blue => 2,\n    }\n}\nfn wild(c: Color) -> i32 {\n    match c {\n        Color::Red => 1,\n        _ => 0,\n    }\n}\nfn main() -> i32 {\n    if tag(Color::Red) != 1 { return 1; }\n    if tag(Color::Blue) != 2 { return 2; }\n    if wild(Color::Red) != 1 { return 3; }\n    if wild(Color::Blue) != 0 { return 4; }\n    0\n}\n",
    );
    build_and_run(&driver, "/tmp/krait-surface-enum.kr", "/tmp/krait-surface-enum-bin");

    write_src(
        "/tmp/krait-surface-f64.kr",
        "fn main() -> i32 {\n    let x: f64 = 1.5;\n    let y: f64 = x + 2.5;\n    if y == 4.0 { 0 } else { 1 }\n}\n",
    );
    let emitted = krait(
        &driver,
        &[
            "build",
            "/tmp/krait-surface-f64.kr",
            "--static",
            "--emit-c",
            "/tmp/krait-surface-f64.c",
            "-o",
            "/tmp/krait-surface-f64-bin",
        ],
    );
    assert!(
        emitted.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&emitted.stdout),
        String::from_utf8_lossy(&emitted.stderr)
    );
    let csrc = std::fs::read_to_string("/tmp/krait-surface-f64.c").unwrap();
    assert!(csrc.contains("double x"), "{csrc}");
    let ran = Command::new("/tmp/krait-surface-f64-bin")
        .status()
        .expect("run f64 program");
    assert!(ran.success(), "{ran}");

    write_src(
        "/tmp/krait-surface-extern.kr",
        "extern \"C\" {\n    fn abs(n: i32) -> i32\n        requires { true }\n}\nfn main() -> i32 {\n    if abs(0 - 3) == 3 { 0 } else { 1 }\n}\n",
    );
    build_and_run(
        &driver,
        "/tmp/krait-surface-extern.kr",
        "/tmp/krait-surface-extern-bin",
    );

    let gpu = krait(&driver, &["check", "examples/gpu_dot.kr"]);
    assert!(
        gpu.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&gpu.stdout),
        String::from_utf8_lossy(&gpu.stderr)
    );
    let add = krait(&driver, &["check", "examples/add.kr"]);
    assert!(
        add.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&add.stdout),
        String::from_utf8_lossy(&add.stderr)
    );

    write_src(
        "/tmp/krait-surface-f32-f64.kr",
        "fn main() -> i32 {\n    let x: f32 = 1.0;\n    let y: f64 = x;\n    0\n}\n",
    );
    check_err(
        &driver,
        "/tmp/krait-surface-f32-f64.kr",
        "let type mismatch: f64 vs f32",
    );

    write_src(
        "/tmp/krait-surface-enum-mismatch.kr",
        "enum Color { Red, Blue }\nenum Flag { On, Off }\nfn main() -> i32 {\n    let c: Color = Flag::On;\n    0\n}\n",
    );
    check_err(
        &driver,
        "/tmp/krait-surface-enum-mismatch.kr",
        "let type mismatch: Color vs Flag",
    );
}
