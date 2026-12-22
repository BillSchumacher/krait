mod common;

use std::path::Path;
use std::process::Command;

fn krait(driver: &Path, args: &[&str]) -> std::process::Output {
    Command::new(driver)
        .current_dir(std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(args)
        .output()
        .expect("run selfhost compiler")
}

#[test]
fn selfhost_reports_k0001_on_parse_errors() {
    let driver = common::selfhost_driver();

    let bad_path = "/tmp/krait-parse-err.kr";
    std::fs::write(bad_path, "fn main() -> i32 {\n    let x: i32 = (1 + 2;\n    x\n}\n").unwrap();

    let checked = krait(&driver, &["check", bad_path]);
    assert_eq!(checked.status.code(), Some(1));
    let err = String::from_utf8_lossy(&checked.stderr);
    assert!(err.contains("K0001"), "stderr={err}");
    assert!(err.contains("unexpected token"), "stderr={err}");
}
