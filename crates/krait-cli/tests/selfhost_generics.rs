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
fn selfhost_accepts_type_params_and_validates_symbolic_const_fns() {
    let driver = common::selfhost_driver();

    let ok_path = "/tmp/krait-generics-ok.kr";
    let ok_c = "/tmp/krait-generics-ok.c";
    std::fs::write(
        ok_path,
        "fn id<T>(x: T) -> T { x }\nfn take_ref<T>(x: &T) -> &T { x }\nfn mixed<T, const N: usize>(x: T, xs: &[i32; N]) -> i32 { 0 }\nfn sym<const N: usize, const M: usize>(xs: [i32; min(N, M)]) -> i32 { 0 }\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let ok = krait(&driver, &["build", ok_path, "--emit-c", ok_c]);
    assert!(
        ok.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&ok.stdout),
        String::from_utf8_lossy(&ok.stderr)
    );
    let csrc = std::fs::read_to_string(ok_c).unwrap();
    assert!(csrc.contains("void* id(void* x)"), "{csrc}");
    assert!(csrc.contains("void** take_ref(void** x)"), "{csrc}");

    let bad_path = "/tmp/krait-generics-bad-const.kr";
    std::fs::write(
        bad_path,
        "fn bad<const N: usize>(xs: [i32; bogus(N, 1)]) -> i32 { 0 }\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let bad = krait(&driver, &["check", bad_path]);
    assert_eq!(bad.status.code(), Some(1), "{bad_path}");
}
