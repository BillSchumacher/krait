use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-linearity-cc");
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

fn assert_k0502(driver: &Path, path: &str, src: &str) {
    std::fs::write(path, src).unwrap();
    let rejected = krait(driver, &["check", path]);
    assert_eq!(rejected.status.code(), Some(1), "{path}");
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0502"), "{path}: {err}");
}

#[test]
fn selfhost_rejects_unused_linear_values_with_k0502() {
    let driver = build_driver();

    assert_k0502(
        &driver,
        "/tmp/krait-lin-tensor.kr",
        "fn f(t: Tensor<f32, [2, 2]>) -> i32 { 0 }\nfn main() -> i32 { 0 }\n",
    );
    assert_k0502(
        &driver,
        "/tmp/krait-lin-buf.kr",
        "fn f() -> i32 {\n    let b: Buf = buf_new();\n    0\n}\nfn main() -> i32 { 0 }\n",
    );
    assert_k0502(
        &driver,
        "/tmp/krait-lin-dev.kr",
        "fn f(t: DeviceTensor<f32, [4], cuda>) -> i32 { 0 }\nfn main() -> i32 { 0 }\n",
    );

    let ok_path = "/tmp/krait-lin-ok.kr";
    std::fs::write(
        ok_path,
        "fn f() -> Buf {\n    let b: Buf = buf_new();\n    b\n}\nfn g() -> i32 {\n    let b: Buf = buf_new();\n    if buf_len(&b) == 0 { 0 } else { 1 }\n}\nfn main() -> i32 { g() }\n",
    )
    .unwrap();
    let ok = krait(&driver, &["check", ok_path]);
    assert!(
        ok.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&ok.stdout),
        String::from_utf8_lossy(&ok.stderr)
    );
}
