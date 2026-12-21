use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-num-cc");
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

fn krait(driver: &PathBuf, args: &[&str]) -> std::process::Output {
    Command::new(driver)
        .current_dir(repo_root())
        .args(args)
        .output()
        .expect("run selfhost compiler")
}

fn build_and_run(driver: &PathBuf, src: &str, bin: &str) {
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

#[test]
fn selfhost_compiles_floats_tensors_and_const_shapes() {
    let driver = build_driver();
    build_and_run(
        &driver,
        "examples/forbid_nan_scale.kr",
        "/tmp/krait-forbid-nan-bin",
    );
    build_and_run(&driver, "examples/dot_bf16.kr", "/tmp/krait-dot-bf16-bin");
    build_and_run(
        &driver,
        "examples/matmul_bf16.kr",
        "/tmp/krait-matmul-bf16-bin",
    );

    let src = PathBuf::from("/tmp/krait-f32-for.kr");
    std::fs::write(
        &src,
        "fn main() -> i32 {\n    let mut acc: f32 = 0.0;\n    for i in 0..3 {\n        acc = acc + 1.5;\n    }\n    if acc == 4.5 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    build_and_run(&driver, src.to_str().unwrap(), "/tmp/krait-f32-for-bin");

    let bad = PathBuf::from("/tmp/krait-f32-mismatch.kr");
    std::fs::write(
        &bad,
        "fn main() -> i32 {\n    let y: f32 = 1;\n    if y == 1.0 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let rejected = krait(&driver, &["check", bad.to_str().unwrap()]);
    assert!(!rejected.status.success(), "i32 initializer must not match f32");
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0201"), "{err}");
}
