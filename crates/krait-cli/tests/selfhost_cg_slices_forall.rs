use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-cg-slices-forall-cc");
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
fn selfhost_accepts_const_lengths_slices_and_forall() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-cg-nplus.kr",
        "fn n<const N: usize>(xs: [i32; N+1]) -> i32 { 0 }\nfn r<const N: usize>(xs: &[i32; (N+1)]) -> i32 { 0 }\nfn t(x: &Tensor<f32, [2+1]>) -> i32 { 0 }\nfn main() -> i32 {\n    let a: [i32; 2] = [1, 2];\n    if n(a) == 0 && r(&a) == 0 { 0 } else { 1 }\n}\n",
    );
    let cg = krait(&driver, &["check", "/tmp/krait-cg-nplus.kr"]);
    assert!(
        cg.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&cg.stdout),
        String::from_utf8_lossy(&cg.stderr)
    );
    build_emit_run(
        &driver,
        "/tmp/krait-cg-nplus.kr",
        "/tmp/krait-cg-nplus.c",
        "/tmp/krait-cg-nplus-bin",
        &["int n(int*, unsigned long);"],
    );

    write_src(
        "/tmp/krait-slice-param.kr",
        "fn n(xs: &[i32]) -> i32 { 0 }\nfn m(xs: &mut [i32]) -> i32 { 0 }\nfn main() -> i32 {\n    let mut a: [i32; 2] = [1, 2];\n    if n(&a) == 0 && m(&mut a) == 0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-slice-param.kr",
        "/tmp/krait-slice-param.c",
        "/tmp/krait-slice-param-bin",
        &["int n(int*);", "(int*)(&a.e)"],
    );

    write_src(
        "/tmp/krait-forall-expr.kr",
        "fn main() -> i32 {\n    let b: bool = forall i in 0..1, j in 0..1 { true };\n    if b && forall k in 0..1 { true } { 0 } else { 1 }\n}\n",
    );
    let forall = krait(&driver, &["check", "/tmp/krait-forall-expr.kr"]);
    assert!(
        forall.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&forall.stdout),
        String::from_utf8_lossy(&forall.stderr)
    );
    build_emit_run(
        &driver,
        "/tmp/krait-forall-expr.kr",
        "/tmp/krait-forall-expr.c",
        "/tmp/krait-forall-expr-bin",
        &[],
    );
}
