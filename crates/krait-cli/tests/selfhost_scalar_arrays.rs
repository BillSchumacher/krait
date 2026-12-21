use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-scalar-arrays-cc");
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

fn build_emit_run(driver: &Path, src: &str, c_path: &str, bin: &str, needle: &str) {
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
    assert!(csrc.contains(needle), "{csrc}");
    let ran = Command::new(bin).status().expect("run built program");
    assert!(ran.success(), "{ran}");
}

fn check_ok(driver: &Path, path: &str) {
    let checked = krait(driver, &["check", path]);
    assert!(
        checked.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&checked.stdout),
        String::from_utf8_lossy(&checked.stderr)
    );
}

fn check_err(driver: &Path, path: &str, message: &str) {
    let rejected = krait(driver, &["check", path]);
    assert_eq!(rejected.status.code(), Some(1), "{path}");
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0201"), "{path}: {err}");
    assert!(err.contains(message), "{path}: {err}");
}

#[test]
fn selfhost_compiles_scalar_arrays_and_conversions() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-scalar-arrays-i64.kr",
        "fn first(xs: &[i64; 2]) -> i64 { xs[0] }\nfn main() -> i32 {\n    let mut xs: [i64; 2] = [1, 2];\n    xs[0] = 7;\n    let y: i64 = first(&xs);\n    if y == 7 && xs[1] == 2 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-i64.kr",
        "/tmp/krait-scalar-arrays-i64.c",
        "/tmp/krait-scalar-arrays-i64-bin",
        "long long xs[2]",
    );

    write_src(
        "/tmp/krait-scalar-arrays-f64.kr",
        "fn main() -> i32 {\n    let xs: [f64; 2] = [1.0, 2.0];\n    if xs[0] == 1.0 && xs[1] == 2.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-f64.kr",
        "/tmp/krait-scalar-arrays-f64.c",
        "/tmp/krait-scalar-arrays-f64-bin",
        "double xs[2]",
    );

    write_src(
        "/tmp/krait-scalar-arrays-u8.kr",
        "fn main() -> i32 {\n    let xs: [u8; 2] = [1, 2];\n    if xs[0] == 1 && xs[1] == 2 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-u8.kr",
        "/tmp/krait-scalar-arrays-u8.c",
        "/tmp/krait-scalar-arrays-u8-bin",
        "unsigned char xs[2]",
    );

    write_src(
        "/tmp/krait-scalar-arrays-bool.kr",
        "fn main() -> i32 {\n    let xs: [bool; 2] = [true, false];\n    if xs[0] && xs[1] == false { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-bool.kr",
        "/tmp/krait-scalar-arrays-bool.c",
        "/tmp/krait-scalar-arrays-bool-bin",
        "int xs[2]",
    );

    write_src(
        "/tmp/krait-scalar-arrays-f16.kr",
        "fn main() -> i32 {\n    let xs: [f16; 2] = [1.0, 2.0];\n    let a: f32 = xs[0].to::<f32>();\n    let b: f32 = xs[1].to::<f32>();\n    if a == 1.0 && b == 2.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-f16.kr",
        "/tmp/krait-scalar-arrays-f16.c",
        "/tmp/krait-scalar-arrays-f16-bin",
        "krait_f32_to_f16(1.0)",
    );

    write_src(
        "/tmp/krait-scalar-arrays-bf16.kr",
        "fn main() -> i32 {\n    let mut xs: [bf16; 2] = [1.0, 0.0];\n    xs[1] = 2.0;\n    let a: f32 = xs[0].to::<f32>();\n    let b: f32 = xs[1].to::<f32>();\n    if a == 1.0 && b == 2.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-bf16.kr",
        "/tmp/krait-scalar-arrays-bf16.c",
        "/tmp/krait-scalar-arrays-bf16-bin",
        "krait_f32_to_bf16(2.0)",
    );

    write_src(
        "/tmp/krait-scalar-arrays-tensor.kr",
        "fn set(t: &mut Tensor<f64, [2]>, i: usize)\n    requires { i < 2 }\n{\n    t[i] = 1.5;\n}\nfn get(t: &Tensor<i64, [2]>, i: usize) -> i64\n    requires { i < 2 }\n{\n    t[i]\n}\nfn main() -> i32 { 0 }\n",
    );
    check_ok(&driver, "/tmp/krait-scalar-arrays-tensor.kr");
    let tensor_built = krait(
        &driver,
        &[
            "build",
            "/tmp/krait-scalar-arrays-tensor.kr",
            "--static",
            "--emit-c",
            "/tmp/krait-scalar-arrays-tensor.c",
            "-o",
            "/tmp/krait-scalar-arrays-tensor-bin",
        ],
    );
    assert!(
        tensor_built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&tensor_built.stdout),
        String::from_utf8_lossy(&tensor_built.stderr)
    );
    let tensor_c = std::fs::read_to_string("/tmp/krait-scalar-arrays-tensor.c").unwrap();
    assert!(tensor_c.contains("void set(double*"), "{tensor_c}");
    assert!(tensor_c.contains("long long get(long long*"), "{tensor_c}");

    write_src(
        "/tmp/krait-scalar-arrays-mismatch.kr",
        "fn main() -> i32 {\n    let xs: [i32; 2] = [1, 2];\n    let ys: [i64; 2] = xs;\n    if ys[0] == 1 { 0 } else { 1 }\n}\n",
    );
    check_err(
        &driver,
        "/tmp/krait-scalar-arrays-mismatch.kr",
        "let type mismatch: [i64; 2] vs [i32; 2]",
    );

    write_src(
        "/tmp/krait-scalar-arrays-to-i64.kr",
        "fn main() -> i32 {\n    let x: i32 = 7;\n    let y: i64 = x.to::<i64>();\n    if y == 7 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-to-i64.kr",
        "/tmp/krait-scalar-arrays-to-i64.c",
        "/tmp/krait-scalar-arrays-to-i64-bin",
        "((long long)(x))",
    );

    write_src(
        "/tmp/krait-scalar-arrays-to-f32.kr",
        "fn main() -> i32 {\n    let x: i32 = 3;\n    let y: f32 = x.to::<f32>();\n    if y == 3.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-to-f32.kr",
        "/tmp/krait-scalar-arrays-to-f32.c",
        "/tmp/krait-scalar-arrays-to-f32-bin",
        "((float)(x))",
    );

    write_src(
        "/tmp/krait-scalar-arrays-to-i32.kr",
        "fn main() -> i32 {\n    let x: f32 = 3.9;\n    let y: i32 = x.to::<i32>();\n    if y == 3 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-to-i32.kr",
        "/tmp/krait-scalar-arrays-to-i32.c",
        "/tmp/krait-scalar-arrays-to-i32-bin",
        "((int)(x))",
    );

    write_src(
        "/tmp/krait-scalar-arrays-to-f16.kr",
        "fn main() -> i32 {\n    let x: f32 = 1.0;\n    let y: f16 = x.to::<f16>();\n    let z: f32 = y.to::<f32>();\n    if z == 1.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-to-f16.kr",
        "/tmp/krait-scalar-arrays-to-f16.c",
        "/tmp/krait-scalar-arrays-to-f16-bin",
        "krait_f32_to_f16",
    );

    write_src(
        "/tmp/krait-scalar-arrays-to-f64.kr",
        "fn main() -> i32 {\n    let x: i64 = 16777217;\n    let y: f64 = x.to::<f64>();\n    if y == 16777217.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-to-f64.kr",
        "/tmp/krait-scalar-arrays-to-f64.c",
        "/tmp/krait-scalar-arrays-to-f64-bin",
        "((double)(x))",
    );

    write_src(
        "/tmp/krait-scalar-arrays-bf16-reassign.kr",
        "fn main() -> i32 {\n    let mut x: bf16 = 1.0;\n    x = 2.0;\n    let y: f32 = x.to::<f32>();\n    if y == 2.0 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-scalar-arrays-bf16-reassign.kr",
        "/tmp/krait-scalar-arrays-bf16-reassign.c",
        "/tmp/krait-scalar-arrays-bf16-reassign-bin",
        "krait_f32_to_bf16(2.0)",
    );
}
