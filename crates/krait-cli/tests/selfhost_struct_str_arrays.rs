use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-struct-str-arrays-cc");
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
fn selfhost_compiles_struct_and_str_arrays() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-struct-arrays.kr",
        "struct P { x: i32 }\nfn first(xs: [P; 2]) -> i32 { xs[0].x }\nfn bump(xs: [P; 2]) -> i32 {\n    xs[0].x = 9;\n    xs[0].x\n}\nfn main() -> i32 {\n    let mut xs: [P; 2] = [P { x: 4 }, P { x: 5 }];\n    let p: P = xs[1];\n    let a: i32 = first(xs);\n    let b: i32 = bump(xs);\n    xs[0].x = 7;\n    if a == 4 && b == 9 && p.x == 5 && xs[0].x == 7 && xs[1].x == 5 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-struct-arrays.kr",
        "/tmp/krait-struct-arrays.c",
        "/tmp/krait-struct-arrays-bin",
        &[
            "typedef struct { P e[2]; } Ka_32_2;",
            "int first(Ka_32_2)",
            "xs.e[0].x = 7;",
        ],
    );

    write_src(
        "/tmp/krait-struct-array-ref.kr",
        "struct P { x: i32 }\nfn first(xs: &[P; 2]) -> i32 { xs[0].x }\nfn main() -> i32 {\n    let xs: [P; 2] = [P { x: 4 }, P { x: 5 }];\n    if first(&xs) == 4 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-struct-array-ref.kr",
        "/tmp/krait-struct-array-ref.c",
        "/tmp/krait-struct-array-ref-bin",
        &["int first(P (*)[2])", "first(&xs.e)"],
    );

    write_src(
        "/tmp/krait-struct-array-field.kr",
        "struct P { x: i32 }\nstruct Bag { xs: [P; 2] }\nfn main() -> i32 {\n    let b: Bag = Bag { xs: [P { x: 1 }, P { x: 2 }] };\n    if b.xs[1].x == 2 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-struct-array-field.kr",
        "/tmp/krait-struct-array-field.c",
        "/tmp/krait-struct-array-field-bin",
        &["struct P {", "typedef struct { P e[2]; } Ka_32_2;", "Ka_32_2 xs;"],
    );

    write_src(
        "/tmp/krait-str-arrays.kr",
        "struct Bag { xs: [str; 2] }\nfn main() -> i32 {\n    let xs: [str; 2] = [\"a\", \"bb\"];\n    let b: Bag = Bag { xs: [\"ok\", \"no\"] };\n    if str_len(xs[1]) == 2 && str_len(b.xs[0]) == 2 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-str-arrays.kr",
        "/tmp/krait-str-arrays.c",
        "/tmp/krait-str-arrays-bin",
        &["typedef struct { void* e[2]; }", "Ka_32_2 xs;"],
    );
}
