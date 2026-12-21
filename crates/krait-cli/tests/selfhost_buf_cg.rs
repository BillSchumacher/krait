use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-buf-cg-cc");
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

fn build_emit_run(
    driver: &Path,
    src: &str,
    c_path: &str,
    bin: &str,
    extra: &[&str],
    needles: &[&str],
) {
    let mut args = vec!["build", src, "--static", "--emit-c", c_path, "-o", bin];
    args.extend_from_slice(extra);
    let built = krait(driver, &args);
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
fn selfhost_compiles_buf_const_generic_literals() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-buf-cg-lit.kr",
        "fn n<const N: usize>(xs: [Buf; N]) -> i32 { 0 }\nfn main() -> i32 { n([buf_new()]) }\n",
    );
    let checked = krait(&driver, &["check", "/tmp/krait-buf-cg-lit.kr"]);
    assert!(
        checked.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&checked.stdout),
        String::from_utf8_lossy(&checked.stderr)
    );

    write_src(
        "/tmp/krait-buf-cg-run.kr",
        "fn n<const N: usize>(xs: [Buf; N]) -> i32 { buf_len(&xs[0]) as i32 }\nfn main() -> i32 {\n    let a: i32 = n([buf_new()]);\n    let b: i32 = n([buf_new(), buf_new()]);\n    if a == 0 && b == 0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-buf-cg-run.kr",
        "/tmp/krait-buf-cg-run.c",
        "/tmp/krait-buf-cg-run-bin",
        &["--unproved"],
        &["int n(void**, unsigned long);", ".e; }), 1)", ".e; }), 2)"],
    );

    write_src(
        "/tmp/krait-buf-cg-nested.kr",
        "fn id(x: i32) -> i32 { x }\nfn n<const N: usize>(xs: [i32; N], y: i32) -> i32 { y }\nfn m<const N: usize>(y: i32, xs: [i32; N]) -> i32 { y }\nfn main() -> i32 {\n    if n([4, 5], id(7)) == 7 && m(id(8), [1]) == 8 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-buf-cg-nested.kr",
        "/tmp/krait-buf-cg-nested.c",
        "/tmp/krait-buf-cg-nested-bin",
        &[],
        &["id(7), 2)", "id(8)"],
    );

    let proved = krait(&driver, &["check", "/tmp/krait-buf-cg-run.kr"]);
    assert!(!proved.status.success(), "proved check should reject xs[0] on [Buf; N]");
    let proved_err = String::from_utf8_lossy(&proved.stderr);
    assert!(proved_err.contains("K0301"), "{proved_err}");
}
