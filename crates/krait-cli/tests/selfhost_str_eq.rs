use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-str-eq-cc");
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
fn selfhost_interns_identical_string_literals() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-str-eq.kr",
        "fn same(a: str, b: str) -> i32 { if a == b { 0 } else { 1 } }\nfn main() -> i32 {\n    let a: str = \"a\";\n    let b: str = \"a\";\n    if \"a\" == \"a\" && \"a\" != \"b\" && a == b && same(\"hello\", \"hello\") == 0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-str-eq.kr",
        "/tmp/krait-str-eq.c",
        "/tmp/krait-str-eq-bin",
        &["(void*)kstr_0 == (void*)kstr_0", "(void*)kstr_0 != (void*)kstr_1"],
    );
    let csrc = std::fs::read_to_string("/tmp/krait-str-eq.c").unwrap();
    assert_eq!(csrc.matches("static unsigned char kstr_0[]").count(), 1, "{csrc}");
    assert_eq!(csrc.matches("static unsigned char kstr_").count(), 3, "{csrc}");

    write_src(
        "/tmp/krait-str-eq-lens.kr",
        "fn main() -> i32 { if \"\" == \"\" && \"hello\" == \"hello\" && \"ab\" == \"ab\" && \"hello\" != \"hell\" { 0 } else { 1 } }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-str-eq-lens.kr",
        "/tmp/krait-str-eq-lens.c",
        "/tmp/krait-str-eq-lens-bin",
        &["(void*)kstr_0 == (void*)kstr_0", "(void*)kstr_1 == (void*)kstr_1"],
    );

    write_src(
        "/tmp/krait-str-eq-buf.kr",
        "fn main() -> i32 {\n    let mut b: Buf = buf_new();\n    buf_push(&mut b, 97);\n    let s: str = buf_str(&b);\n    let t: str = buf_str(&b);\n    if s == t { 1 } else { 0 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-str-eq-buf.kr",
        "/tmp/krait-str-eq-buf.c",
        "/tmp/krait-str-eq-buf-bin",
        &["krait_buf_str"],
    );
}
