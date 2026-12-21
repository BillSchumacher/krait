use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-inline-mods-cc");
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
fn selfhost_compiles_inline_modules() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-inline-mods.kr",
        "mod m {\n    fn helper() -> i32 { 0 }\n    fn zero() -> i32 { helper() }\n}\nmod n {\n    fn one() -> i32 { 1 }\n}\nuse m::zero;\nfn main() -> i32 {\n    if zero() != 0 { return 1; }\n    if n::one() != 1 { return 2; }\n    0\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-inline-mods.kr",
        "/tmp/krait-inline-mods.c",
        "/tmp/krait-inline-mods-bin",
        &["int m__zero(void)", "int n__one(void)"],
    );

    write_src(
        "/tmp/krait-inline-mod-struct.kr",
        "mod m {\n    struct P { x: i32 }\n    fn zero() -> P { P { x: 0 } }\n}\nfn main() -> i32 { m::zero().x }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-inline-mod-struct.kr",
        "/tmp/krait-inline-mod-struct.c",
        "/tmp/krait-inline-mod-struct-bin",
        &["m__P"],
    );

    write_src(
        "/tmp/krait-inline-mod-enum.kr",
        "mod m {\n    enum E { A, B }\n    fn tag() -> E { E::B }\n}\nuse m::E;\nfn main() -> i32 {\n    match m::tag() {\n        E::B => 0,\n        _ => 1,\n    }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-inline-mod-enum.kr",
        "/tmp/krait-inline-mod-enum.c",
        "/tmp/krait-inline-mod-enum-bin",
        &["int m__tag(void)"],
    );

    let dir = PathBuf::from("/tmp/krait-inline-file-mod");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(
        dir.join("outer.kr"),
        "mod inner {\n    fn one() -> i32 { 1 }\n}\nfn get() -> i32 { inner::one() }\n",
    )
    .unwrap();
    let main_path = dir.join("main.kr");
    std::fs::write(
        &main_path,
        "mod outer;\nfn main() -> i32 { if outer::get() == 1 { 0 } else { 1 } }\n",
    )
    .unwrap();
    build_emit_run(
        &driver,
        main_path.to_str().unwrap(),
        "/tmp/krait-inline-file-mod.c",
        "/tmp/krait-inline-file-mod-bin",
        &["int outer__get(void)", "int outer__inner__one(void)"],
    );

    let missing = krait(&driver, &["check", "examples/lex_sample.kr"]);
    assert_eq!(missing.status.code(), Some(1));
    let err = String::from_utf8_lossy(&missing.stderr);
    assert!(err.contains("K0002"), "{err}");
}
