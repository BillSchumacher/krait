use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-buf-arrays-cc");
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
fn selfhost_compiles_buf_arrays() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-buf-arrays.kr",
        "fn first_len(xs: [Buf; 2]) -> i32 { buf_len(&xs[0]) as i32 }\nfn main() -> i32 {\n    let mut xs: [Buf; 2] = [buf_new(), buf_new()];\n    buf_push(&mut xs[1], 3);\n    if buf_len(&xs[0]) == 0 && buf_len(&xs[1]) == 1 && first_len(xs) == 0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-buf-arrays.kr",
        "/tmp/krait-buf-arrays.c",
        "/tmp/krait-buf-arrays-bin",
        &["typedef struct { void* e[2]; }", "int first_len(Ka_"],
    );

    write_src(
        "/tmp/krait-buf-array-ref.kr",
        "fn second_len(xs: &[Buf; 2]) -> i32 { buf_len(&xs[1]) as i32 }\nfn main() -> i32 {\n    let mut xs: [Buf; 2] = [buf_new(), buf_new()];\n    buf_push(&mut xs[1], 9);\n    if second_len(&xs) == 1 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-buf-array-ref.kr",
        "/tmp/krait-buf-array-ref.c",
        "/tmp/krait-buf-array-ref-bin",
        &["int second_len(void* (*)[2])", "second_len(&xs.e)"],
    );

    write_src(
        "/tmp/krait-buf-array-field.kr",
        "struct Bag { xs: [Buf; 2] }\nfn main() -> i32 {\n    let mut b: Bag = Bag { xs: [buf_new(), buf_new()] };\n    buf_push(&mut b.xs[1], 4);\n    if buf_len(&b.xs[0]) == 0 && buf_len(&b.xs[1]) == 1 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-buf-array-field.kr",
        "/tmp/krait-buf-array-field.c",
        "/tmp/krait-buf-array-field-bin",
        &["Ka_"],
    );

    write_src(
        "/tmp/krait-buf-array-mismatch.kr",
        "fn main() -> i32 { let xs: [Buf; 1] = [1]; 0 }\n",
    );
    let mismatch = krait(&driver, &["check", "/tmp/krait-buf-array-mismatch.kr"]);
    assert_eq!(mismatch.status.code(), Some(1));
    let err = String::from_utf8_lossy(&mismatch.stderr);
    assert!(err.contains("K0201"), "{err}");
}
