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
fn selfhost_reports_k0101_and_k0102_resolve_diagnostics() {
    let driver = common::selfhost_driver();

    let dup = "/tmp/krait-resolve-dup.kr";
    std::fs::write(
        dup,
        "fn f() -> i32 { 1 }\nfn f() -> i32 { 2 }\nfn main() -> i32 { f() }\n",
    )
    .unwrap();
    let rej_dup = krait(&driver, &["check", dup]);
    assert_eq!(rej_dup.status.code(), Some(1), "{dup}");
    let err_dup = String::from_utf8_lossy(&rej_dup.stderr);
    assert!(err_dup.contains("K0101"), "{dup}: {err_dup}");
    assert!(err_dup.contains("duplicate function `f`"), "{dup}: {err_dup}");

    let undef = "/tmp/krait-resolve-undef.kr";
    std::fs::write(undef, "fn main() -> i32 { missing_var }\n").unwrap();
    let rej_undef = krait(&driver, &["check", undef]);
    assert_eq!(rej_undef.status.code(), Some(1), "{undef}");
    let err_undef = String::from_utf8_lossy(&rej_undef.stderr);
    assert!(err_undef.contains("K0102"), "{undef}: {err_undef}");
    assert!(
        err_undef.contains("unresolved name `missing_var`"),
        "{undef}: {err_undef}"
    );
}
