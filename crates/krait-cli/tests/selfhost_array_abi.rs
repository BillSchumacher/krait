use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-array-abi-cc");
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
fn selfhost_compiles_by_value_array_abi() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-array-abi.kr",
        "fn pair() -> [i32; 2] { [1, 2] }\nfn first(xs: [i32; 2]) -> i32 { xs[0] }\nfn bump(xs: [i32; 2]) -> i32 {\n    xs[0] = 9;\n    xs[0]\n}\nfn main() -> i32 {\n    let xs: [i32; 2] = pair();\n    let mut ys: [i32; 2] = [0, 0];\n    ys = [4, 5];\n    let a: i32 = first(xs);\n    let b: i32 = first([7, 8]);\n    let c: i32 = bump(xs);\n    if a == 1 && b == 7 && c == 9 && xs[0] == 1 && ys[0] == 4 && ys[1] == 5 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-abi.kr",
        "/tmp/krait-array-abi.c",
        "/tmp/krait-array-abi-bin",
        &[
            "typedef struct { int e[2]; } Ka_1_2;",
            "Ka_1_2 pair(void)",
            "int first(Ka_1_2)",
            "return (Ka_1_2){{1, 2}};",
            "ys = (Ka_1_2){{4, 5}};",
            "first((Ka_1_2){{7, 8}})",
            "xs.e[0]",
        ],
    );

    write_src(
        "/tmp/krait-array-abi-i64.kr",
        "fn pair() -> [i64; 2] { [1, 2] }\nfn first(xs: [i64; 2]) -> i64 { xs[0] }\nfn main() -> i32 {\n    let xs: [i64; 2] = pair();\n    let y: i64 = first([3, 4]);\n    if xs[1] == 2 && y == 3 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-abi-i64.kr",
        "/tmp/krait-array-abi-i64.c",
        "/tmp/krait-array-abi-i64-bin",
        &[
            "typedef struct { long long e[2]; } Ka_15_2;",
            "Ka_15_2 pair(void)",
            "long long first(Ka_15_2)",
            "first((Ka_15_2){{3, 4}})",
        ],
    );

    write_src(
        "/tmp/krait-array-abi-copy.kr",
        "fn pair() -> [i32; 2] { return [1, 2]; }\nfn copy(xs: [i32; 2]) -> [i32; 2] { xs }\nfn pick(flag: bool) -> [i32; 2] {\n    if flag { [3, 4] } else { [5, 6] }\n}\nenum Side { Left, Right }\nfn choose(s: Side) -> [i32; 2] {\n    match s {\n        Side::Left => [7, 8],\n        Side::Right => [9, 10],\n    }\n}\nfn main() -> i32 {\n    let a: [i32; 2] = pair();\n    let b: [i32; 2] = copy(a);\n    let mut c: [i32; 2] = [0, 0];\n    c = b;\n    let d: [i32; 2] = pick(true);\n    let e: [i32; 2] = choose(Side::Right);\n    if a[0] == 1 && b[1] == 2 && c[0] == 1 && d[0] == 3 && e[1] == 10 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-abi-copy.kr",
        "/tmp/krait-array-abi-copy.c",
        "/tmp/krait-array-abi-copy-bin",
        &[
            "Ka_1_2 copy(Ka_1_2)",
            "return xs;",
            "_if0 = (Ka_1_2){{3, 4}};",
            "_r1 = (Ka_1_2){{9, 10}};",
            "c = b;",
        ],
    );

    write_src(
        "/tmp/krait-array-abi-ref.kr",
        "fn first(xs: &[i64; 2]) -> i64 { xs[0] }\nfn main() -> i32 {\n    let mut xs: [i64; 2] = [1, 2];\n    xs[0] = 7;\n    let y: i64 = first(&xs);\n    if y == 7 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-abi-ref.kr",
        "/tmp/krait-array-abi-ref.c",
        "/tmp/krait-array-abi-ref-bin",
        &["long long (*xs)[2]", "&xs.e"],
    );
}
