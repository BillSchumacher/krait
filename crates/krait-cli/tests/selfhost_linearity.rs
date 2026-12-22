mod common;

use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}


fn build_driver() -> PathBuf {
    common::selfhost_driver()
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
        "fn f() -> Buf {\n    let b: Buf = buf_new();\n    b\n}\nfn g() -> i32 {\n    let b: Buf = buf_new();\n    if buf_len(&b) == 0 { 0 } else { 1 }\n}\nfn take(b: Buf) -> i32 { if buf_len(&b) == 0 { 0 } else { 1 } }\nfn branch(flag: bool) -> i32 {\n    let b: Buf = buf_new();\n    if flag { take(b) } else { take(b) }\n}\nfn main() -> i32 { g() }\n",
    )
    .unwrap();
    let ok = krait(&driver, &["check", ok_path]);
    assert!(
        ok.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&ok.stdout),
        String::from_utf8_lossy(&ok.stderr)
    );

    let dbl = "/tmp/krait-lin-dbl.kr";
    std::fs::write(
        dbl,
        "fn take(b: Buf) -> i32 { if buf_len(&b) == 0 { 0 } else { 1 } }\nfn f() -> i32 {\n    let b: Buf = buf_new();\n    let x: i32 = take(b);\n    let y: i32 = take(b);\n    x + y\n}\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let rej_dbl = krait(&driver, &["check", dbl]);
    assert_eq!(rej_dbl.status.code(), Some(1), "{dbl}");
    let err_dbl = String::from_utf8_lossy(&rej_dbl.stderr);
    assert!(err_dbl.contains("K0501"), "{dbl}: {err_dbl}");

    let uam = "/tmp/krait-lin-uam.kr";
    std::fs::write(
        uam,
        "fn f() -> i32 {\n    let b: Buf = buf_new();\n    let c: Buf = b;\n    let n: usize = buf_len(&b);\n    let m: usize = buf_len(&c);\n    if n == m { 0 } else { 1 }\n}\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let rej_uam = krait(&driver, &["check", uam]);
    assert_eq!(rej_uam.status.code(), Some(1), "{uam}");
    let err_uam = String::from_utf8_lossy(&rej_uam.stderr);
    assert!(err_uam.contains("K0501"), "{uam}: {err_uam}");
}
