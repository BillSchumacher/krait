use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-proved-refs-cc");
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

fn write_src(path: &str, src: &str) {
    std::fs::write(path, src).unwrap();
}

fn build_emit_run(driver: &Path, src: &str, c_path: &str, bin: &str, needles: &[&str]) {
    let built = krait(
        driver,
        &["build", src, "--static", "--emit-c", c_path, "-o", bin],
    );
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let csrc = std::fs::read_to_string(c_path).unwrap();
    for needle in needles {
        assert!(csrc.contains(needle), "{needle}\n{csrc}");
    }
    let ran = Command::new(bin).status().expect("run built program");
    assert!(ran.success(), "{ran}");
}

#[test]
fn selfhost_proves_const_generic_zero_and_ref_arrays() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-proved-cg0.kr",
        "fn first<const N: usize>(xs: [i32; N]) -> i32 { xs[0] }\nfn first_ref<const N: usize>(xs: &[i32; N]) -> i32 { xs[0] }\nfn main() -> i32 {\n    let xs: [i32; 2] = [4, 5];\n    if first(xs) == 4 && first_ref(&xs) == 4 { 0 } else { 1 }\n}\n",
    );
    let checked = krait(&driver, &["check", "/tmp/krait-proved-cg0.kr"]);
    assert!(
        checked.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&checked.stdout),
        String::from_utf8_lossy(&checked.stderr)
    );
    build_emit_run(
        &driver,
        "/tmp/krait-proved-cg0.kr",
        "/tmp/krait-proved-cg0.c",
        "/tmp/krait-proved-cg0-bin",
        &["int first(int*, unsigned long);"],
    );
    let proved_c = std::fs::read_to_string("/tmp/krait-proved-cg0.c").unwrap();
    assert!(!proved_c.contains("krait_panic_bounds"), "{proved_c}");

    write_src(
        "/tmp/krait-proved-cg1.kr",
        "fn second<const N: usize>(xs: [i32; N]) -> i32 { xs[1] }\nfn main() -> i32 { 0 }\n",
    );
    let rejected = krait(&driver, &["check", "/tmp/krait-proved-cg1.kr"]);
    assert!(!rejected.status.success(), "xs[1] on [i32; N] must stay unproved");
    let rejected_err = String::from_utf8_lossy(&rejected.stderr);
    assert!(rejected_err.contains("K0301"), "{rejected_err}");

    write_src(
        "/tmp/krait-proved-forall.kr",
        "fn at(xs: &[i32; 4], i: usize) -> i32 requires { forall k in 0..1 { i < 4 } } { xs[i] }\nfn main() -> i32 {\n    let xs: [i32; 4] = [1, 2, 3, 4];\n    if at(&xs, 2) == 3 { 0 } else { 1 }\n}\n",
    );
    let forall = krait(&driver, &["check", "/tmp/krait-proved-forall.kr"]);
    assert!(
        forall.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&forall.stdout),
        String::from_utf8_lossy(&forall.stderr)
    );
    build_emit_run(
        &driver,
        "/tmp/krait-proved-forall.kr",
        "/tmp/krait-proved-forall.c",
        "/tmp/krait-proved-forall-bin",
        &["int at("],
    );

    write_src(
        "/tmp/krait-proved-refarr.kr",
        "fn id(x: &i32) -> &i32 { x }\nfn main() -> i32 {\n    let x: i32 = 4;\n    let xs: [&i32; 1] = [&x];\n    let ys: [&i32; 1] = [id(xs[0])];\n    if ys[0] == xs[0] { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-proved-refarr.kr",
        "/tmp/krait-proved-refarr.c",
        "/tmp/krait-proved-refarr-bin",
        &["int*"],
    );

    write_src(
        "/tmp/krait-proved-refmut.kr",
        "fn main() -> i32 {\n    let mut x: i32 = 4;\n    let xs: [&mut i32; 1] = [&mut x];\n    let _ = xs;\n    0\n}\n",
    );
    let mut_checked = krait(&driver, &["check", "/tmp/krait-proved-refmut.kr"]);
    assert!(
        mut_checked.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&mut_checked.stdout),
        String::from_utf8_lossy(&mut_checked.stderr)
    );
}
