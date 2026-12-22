use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-forbid-nan-cc");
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
fn selfhost_enforces_forbid_nan_with_k0304() {
    let driver = build_driver();

    let ok_ex = krait(&driver, &["check", "examples/forbid_nan_scale.kr"]);
    assert!(
        ok_ex.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&ok_ex.stdout),
        String::from_utf8_lossy(&ok_ex.stderr)
    );

    let bad = "/tmp/krait-forbid-nan-bad.kr";
    std::fs::write(
        bad,
        "#[forbid_nan]\nfn mul(x: f32, y: f32) -> f32 {\n    x * y\n}\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let rejected = krait(&driver, &["check", bad]);
    assert_eq!(rejected.status.code(), Some(1));
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0304"), "{err}");

    let unproved = krait(&driver, &["check", bad, "--unproved"]);
    assert!(
        unproved.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&unproved.stdout),
        String::from_utf8_lossy(&unproved.stderr)
    );
}
