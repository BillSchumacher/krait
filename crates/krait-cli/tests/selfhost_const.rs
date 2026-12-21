use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

#[test]
fn selfhost_compiles_const_generic_array_length() {
    let driver = PathBuf::from("/tmp/krait-selfhost-const-cc");
    let built = Command::new(env!("CARGO_BIN_EXE_krait"))
        .current_dir(repo_root())
        .args([
            "build",
            "selfhost/krait.kr",
            "--unproved",
            "--static",
            "-o",
            driver.to_str().unwrap(),
        ])
        .output()
        .expect("build selfhost compiler");
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );

    let bin = PathBuf::from("/tmp/krait-at-bin");
    let ran_build = Command::new(&driver)
        .current_dir(repo_root())
        .args([
            "build",
            "examples/at.kr",
            "--static",
            "-o",
            bin.to_str().unwrap(),
        ])
        .output()
        .expect("build at.kr");
    assert!(
        ran_build.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&ran_build.stdout),
        String::from_utf8_lossy(&ran_build.stderr)
    );
    let ran = Command::new(&bin).status().expect("run at.kr");
    assert!(ran.success(), "{ran}");
}
