use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-block-nplusm-cc");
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
fn selfhost_accepts_block_expressions_and_n_plus_m() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-block-expr.kr",
        "fn four() -> i32 { { let x: i32 = 4; x } }\nfn main() -> i32 {\n    let x: i32 = { 4 };\n    let z: i32 = { 1; 2 };\n    let y: i32 = { let w: i32 = x; w };\n    if four() == 4 && y == 4 && z == 2 && { let v: i32 = y; v } == 4 { 0 } else { 1 }\n}\n",
    );
    let block = krait(&driver, &["check", "/tmp/krait-block-expr.kr"]);
    assert!(
        block.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&block.stdout),
        String::from_utf8_lossy(&block.stderr)
    );
    build_emit_run(
        &driver,
        "/tmp/krait-block-expr.kr",
        "/tmp/krait-block-expr.c",
        "/tmp/krait-block-expr-bin",
        &["({"],
    );

    write_src(
        "/tmp/krait-block-add.kr",
        "fn main() -> i32 {\n    let x: i32 = { let y: i32 = 3; y + 1 };\n    if x == 4 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-block-add.kr",
        "/tmp/krait-block-add.c",
        "/tmp/krait-block-add-bin",
        &["({"],
    );

    write_src(
        "/tmp/krait-nplusm.kr",
        "fn n<const N: usize, const M: usize>(xs: [i32; N+M]) -> i32 { 0 }\nfn r<const N: usize, const M: usize>(xs: &[i32; N+M]) -> i32 { 0 }\nfn t<const N: usize, const M: usize>(x: &Tensor<f32, [N+M]>) -> i32 { 0 }\nfn main() -> i32 {\n    let a: [i32; 3] = [1, 2, 3];\n    if n(a) == 0 && r(&a) == 0 { 0 } else { 1 }\n}\n",
    );
    let cg = krait(&driver, &["check", "/tmp/krait-nplusm.kr"]);
    assert!(
        cg.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&cg.stdout),
        String::from_utf8_lossy(&cg.stderr)
    );
    build_emit_run(
        &driver,
        "/tmp/krait-nplusm.kr",
        "/tmp/krait-nplusm.c",
        "/tmp/krait-nplusm-bin",
        &[
            "int n(int*, unsigned long, unsigned long);",
            "int r(int*, unsigned long, unsigned long);",
            ", 3, 3)",
        ],
    );
}
