use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-array-cc");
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

#[test]
fn selfhost_compiles_fixed_i32_arrays() {
    let driver = build_driver();
    let bin = PathBuf::from("/tmp/krait-array-bin");
    let built = krait(
        &driver,
        &[
            "build",
            "examples/array.kr",
            "--static",
            "-o",
            bin.to_str().unwrap(),
        ],
    );
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let ran = Command::new(&bin).status().expect("run array program");
    assert!(ran.success(), "{ran}");

    let oob = PathBuf::from("/tmp/krait-array-oob.kr");
    std::fs::write(
        &oob,
        "fn main() -> i32 {\n    let xs: [i32; 4] = [10, 20, 30, 40];\n    xs[4]\n}\n",
    )
    .unwrap();
    let rejected = krait(&driver, &["check", oob.to_str().unwrap()]);
    assert!(!rejected.status.success(), "constant index 4 must be rejected");
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0301"), "{err}");
    assert!(err.contains("4 < 4"), "{err}");

    let short = PathBuf::from("/tmp/krait-array-short.kr");
    std::fs::write(
        &short,
        "fn main() -> i32 {\n    let xs: [i32; 4] = [1, 2, 3];\n    xs[0]\n}\n",
    )
    .unwrap();
    let mismatch = krait(&driver, &["check", short.to_str().unwrap()]);
    assert!(!mismatch.status.success(), "length mismatch must be rejected");
    let msg = String::from_utf8_lossy(&mismatch.stderr);
    assert!(msg.contains("[i32; 4]"), "{msg}");
    assert!(msg.contains("[i32; 3]"), "{msg}");
}
