use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-enum-arrays-cc");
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
fn selfhost_compiles_enum_arrays() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-enum-arrays.kr",
        "enum E { A, B }\nfn pick(xs: [E; 2]) -> E { xs[1] }\nfn bump(xs: [E; 2]) -> E {\n    xs[0] = E::B;\n    xs[0]\n}\nfn main() -> i32 {\n    let mut xs: [E; 2] = [E::A, E::B];\n    let a: E = pick(xs);\n    let b: E = bump(xs);\n    xs[0] = E::B;\n    let left: i32 = match a { E::B => 0, _ => 1 };\n    let copied: i32 = match b { E::B => 0, _ => 1 };\n    let stored: i32 = match xs[0] { E::B => 0, _ => 1 };\n    let kept: i32 = match xs[1] { E::A => 1, _ => 0 };\n    if left == 0 && copied == 0 && stored == 0 && kept == 0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-enum-arrays.kr",
        "/tmp/krait-enum-arrays.c",
        "/tmp/krait-enum-arrays-bin",
        &[
            "typedef struct { int e[2]; } Ka_32_2;",
            "int pick(Ka_32_2)",
            "xs.e[0] = 1;",
        ],
    );

    write_src(
        "/tmp/krait-enum-array-ref.kr",
        "enum E { A, B }\nfn second(xs: &[E; 2]) -> E { xs[1] }\nfn main() -> i32 {\n    let xs: [E; 2] = [E::A, E::B];\n    match second(&xs) {\n        E::B => 0,\n        _ => 1,\n    }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-enum-array-ref.kr",
        "/tmp/krait-enum-array-ref.c",
        "/tmp/krait-enum-array-ref-bin",
        &["int second(int (*)[2])", "second(&xs.e)"],
    );

    write_src(
        "/tmp/krait-enum-array-field.kr",
        "enum E { A, B }\nstruct Bag { xs: [E; 2] }\nfn main() -> i32 {\n    let b: Bag = Bag { xs: [E::A, E::B] };\n    match b.xs[1] {\n        E::B => 0,\n        _ => 1,\n    }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-enum-array-field.kr",
        "/tmp/krait-enum-array-field.c",
        "/tmp/krait-enum-array-field-bin",
        &["Ka_32_2 xs;"],
    );
}
