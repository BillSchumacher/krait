use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-array-fields-cc");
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
fn selfhost_compiles_array_fields_nested_and_const_generic_values() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-array-fields.kr",
        "struct Bag { xs: [i32; 2] }\nfn take(b: Bag) -> i32 { b.xs[1] }\nfn main() -> i32 {\n    let mut b: Bag = Bag { xs: [1, 2] };\n    let ys: [i32; 2] = b.xs;\n    b.xs = [4, 5];\n    b.xs[0] = 7;\n    if take(b) == 5 && ys[0] == 1 && b.xs[0] == 7 && b.xs[1] == 5 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-fields.kr",
        "/tmp/krait-array-fields.c",
        "/tmp/krait-array-fields-bin",
        &[],
        &[
            "typedef struct { int e[2]; } Ka_1_2;",
            "Ka_1_2 xs;",
            "b.xs.e[0]",
            "(Bag){(Ka_1_2){{1, 2}}}",
        ],
    );

    write_src(
        "/tmp/krait-array-nested.kr",
        "fn row(xs: [[i32; 2]; 2]) -> [i32; 2] { xs[1] }\nfn main() -> i32 {\n    let mut xs: [[i32; 2]; 2] = [[1, 2], [3, 4]];\n    xs[1][0] = 9;\n    let got: [i32; 2] = row(xs);\n    if got[0] == 9 && got[1] == 4 && xs[0][1] == 2 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-nested.kr",
        "/tmp/krait-array-nested.c",
        "/tmp/krait-array-nested-bin",
        &[],
        &[
            "typedef struct { int e[2]; } Ka_1_2;",
            "typedef struct { Ka_1_2 e[2]; } Ka_32_2;",
            "Ka_1_2 row(Ka_32_2)",
            "(Ka_32_2){{(Ka_1_2){{1, 2}}, (Ka_1_2){{3, 4}}}}",
        ],
    );

    write_src(
        "/tmp/krait-array-cg-val.kr",
        "fn first<const N: usize>(xs: [i32; N]) -> i32 { xs[0] }\nfn bump<const N: usize>(xs: [i32; N]) -> i32 {\n    xs[0] = 9;\n    xs[0]\n}\nfn at<const N: usize>(xs: [i32; N], i: usize) -> i32 requires { i < N } { xs[i] }\nfn main() -> i32 {\n    let xs: [i32; 2] = [4, 5];\n    let a: i32 = first(xs);\n    let b: i32 = bump(xs);\n    let c: i32 = at(xs, 1);\n    if a == 4 && b == 9 && c == 5 && xs[0] == 4 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-cg-val.kr",
        "/tmp/krait-array-cg-val.c",
        "/tmp/krait-array-cg-val-bin",
        &["--unproved"],
        &[
            "int first(int*, unsigned long);",
            "int bump(int*, unsigned long);",
            "int first(int* xs, unsigned long N)",
            "_cg",
            ".e; })",
        ],
    );

    let proved = krait(
        &driver,
        &["check", "/tmp/krait-array-cg-val.kr"],
    );
    assert!(
        !proved.status.success(),
        "proved check should reject xs[0] on [i32; N]"
    );
    let proved_err = String::from_utf8_lossy(&proved.stderr);
    assert!(proved_err.contains("K0301"), "{proved_err}");
}
