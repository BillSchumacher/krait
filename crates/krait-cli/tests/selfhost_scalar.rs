use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-scalar-cc");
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

fn build_emit_run(driver: &Path, src: &str, c_path: &str, bin: &str, needle: &str) {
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
    assert!(csrc.contains(needle), "{csrc}");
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
fn selfhost_checks_scalar_widths_and_float_conversions() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-scalar-i64.kr",
        "fn widen(x: i64) -> i64 { x }\nfn main() -> i32 {\n    let y: i64 = widen(7);\n    if y == 7 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-i64.kr",
        "/tmp/krait-scalar-i64.c",
        "/tmp/krait-scalar-i64-bin",
        "long long widen(long long x)",
    );

    write_src(
        "/tmp/krait-scalar-bf16.kr",
        "fn main() -> i32 {\n    let x: bf16 = 1.0;\n    let y: f32 = x.to::<f32>();\n    if y == 1.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-bf16.kr",
        "/tmp/krait-scalar-bf16.c",
        "/tmp/krait-scalar-bf16-bin",
        "krait_f32_to_bf16(1.0)",
    );

    write_src(
        "/tmp/krait-scalar-f16.kr",
        "fn main() -> i32 {\n    let x: f16 = 1.0;\n    let y: f32 = x.to::<f32>();\n    if y == 1.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-f16.kr",
        "/tmp/krait-scalar-f16.c",
        "/tmp/krait-scalar-f16-bin",
        "unsigned short x",
    );

    write_src(
        "/tmp/krait-scalar-fp8.kr",
        "fn main() -> i32 {\n    let x: fp8_e4m3 = 1.0;\n    let y: f32 = x.to::<f32>();\n    if y == 1.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-fp8.kr",
        "/tmp/krait-scalar-fp8.c",
        "/tmp/krait-scalar-fp8-bin",
        "unsigned char x",
    );

    write_src(
        "/tmp/krait-scalar-to-f64.kr",
        "fn main() -> i32 {\n    let x: f32 = 1.0;\n    let y: f64 = x.to::<f64>();\n    if y == 1.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-to-f64.kr",
        "/tmp/krait-scalar-to-f64.c",
        "/tmp/krait-scalar-to-f64-bin",
        "double y",
    );

    write_src(
        "/tmp/krait-scalar-to-f32.kr",
        "fn main() -> i32 {\n    let x: f64 = 1.5;\n    let y: f32 = x.to::<f32>();\n    if y == 1.5 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-to-f32.kr",
        "/tmp/krait-scalar-to-f32.c",
        "/tmp/krait-scalar-to-f32-bin",
        "float y",
    );

    write_src(
        "/tmp/krait-scalar-f16-f32.kr",
        "fn main() -> i32 {\n    let x: f16 = 1.0;\n    let y: f32 = x;\n    0\n}\n",
    );
    check_err(
        &driver,
        "/tmp/krait-scalar-f16-f32.kr",
        "let type mismatch: f32 vs f16",
    );

    write_src(
        "/tmp/krait-scalar-i64-ovf.kr",
        "fn widen(x: i64) -> i64 { x + 1 }\nfn main() -> i32 { 0 }\n",
    );
    let overflow = krait(&driver, &["check", "/tmp/krait-scalar-i64-ovf.kr"]);
    assert_eq!(overflow.status.code(), Some(1));
    let err = String::from_utf8_lossy(&overflow.stderr);
    assert!(err.contains("K0302"), "{err}");
}
