use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-gpu-kernel-cc");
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

#[test]
fn selfhost_rejects_host_io_in_gpu_kernel_with_k0340() {
    let driver = build_driver();

    let bad = "/tmp/krait-gpu-bad.kr";
    std::fs::write(
        bad,
        "#[gpu_kernel]\nfn k(x: i32) -> i32 {\n    print_i32(x);\n    x\n}\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let rejected = krait(&driver, &["check", bad]);
    assert_eq!(rejected.status.code(), Some(1));
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0340"), "{err}");

    let good = "/tmp/krait-gpu-good.kr";
    std::fs::write(
        good,
        "#[gpu_kernel]\nfn k(x: f32) -> f32 {\n    x + x\n}\nfn main() -> i32 {\n    print_i32(0);\n    0\n}\n",
    )
    .unwrap();
    let ok = krait(&driver, &["check", good]);
    assert!(
        ok.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&ok.stdout),
        String::from_utf8_lossy(&ok.stderr)
    );
}
