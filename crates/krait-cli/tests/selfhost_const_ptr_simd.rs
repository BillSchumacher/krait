use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-const-ptr-simd-cc");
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
        &["build", src, "--dynamic", "--emit-c", c_path, "-o", bin],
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

fn check_err(driver: &Path, path: &str, message: &str) {
    let rejected = krait(driver, &["check", path]);
    assert_eq!(rejected.status.code(), Some(1), "{path}");
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0201"), "{path}: {err}");
    assert!(err.contains(message), "{path}: {err}");
}

#[test]
fn selfhost_supports_const_fns_raw_ptrs_simd_and_device_tensor() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-const-fns.kr",
        "fn fmin(xs: [i32; min(2, 5)]) -> i32 { xs[0] }\nfn fmax(xs: [i32; max(2, 3)]) -> i32 { xs[0] }\nfn fceil(xs: [i32; ceil_div(5, 2)]) -> i32 { xs[0] }\nfn main() -> i32 {\n    let a: [i32; 2] = [1, 2];\n    let b: [i32; 3] = [3, 4, 5];\n    if fmin(a) == 1 && fmax(b) == 3 && fceil(b) == 3 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-const-fns.kr",
        "/tmp/krait-const-fns.c",
        "/tmp/krait-const-fns-bin",
        &["int fmin(Ka_1_2);", "int fmax(Ka_1_3);", "int fceil(Ka_1_3);"],
    );

    write_src(
        "/tmp/krait-raw-ptr.kr",
        "fn take_const(p: *const i32) -> i32 { 0 }\nfn take_mut(p: *mut bf16) -> i32 { 0 }\nfn take_void(p: *const ()) -> i32 { 0 }\nfn main() -> i32 { 0 }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-raw-ptr.kr",
        "/tmp/krait-raw-ptr.c",
        "/tmp/krait-raw-ptr-bin",
        &[
            "int take_const(int*);",
            "int take_mut(unsigned short*);",
            "int take_void(void*);",
        ],
    );

    write_src(
        "/tmp/krait-simd-dev.kr",
        "#[forbid_nan]\n#[gpu_kernel]\nfn widen(v: Simd<i32, 4>, w: Simd<bf16, 8>) -> i32 { 0 }\n#[total]\n#[specialize]\n#[float_mode(ftz, daz)]\n#[runtime_check]\nfn dev_same(a: &DeviceTensor<f32, [4], cuda>, b: &DeviceTensor<f32, [8], cuda>) -> i32 { 0 }\nfn main() -> i32 { 0 }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-simd-dev.kr",
        "/tmp/krait-simd-dev.c",
        "/tmp/krait-simd-dev-bin",
        &[
            "typedef struct { int e[4]; } Kv_1_4;",
            "typedef struct { unsigned short e[8]; } Kv_11_8;",
            "int widen(Kv_1_4, Kv_11_8);",
            "int dev_same(void*, void*);",
        ],
    );

    write_src(
        "/tmp/krait-dev-mismatch.kr",
        "fn main(a: DeviceTensor<f32, [4], cuda>) -> i32 {\n    let b: DeviceTensor<f32, [4], metal> = a;\n    0\n}\n",
    );
    check_err(
        &driver,
        "/tmp/krait-dev-mismatch.kr",
        "let type mismatch: DeviceTensor vs DeviceTensor",
    );

    write_src(
        "/tmp/krait-host-dev-mismatch.kr",
        "fn main(a: DeviceTensor<f32, [4], cuda>) -> i32 {\n    let b: Tensor<f32, [4]> = a;\n    0\n}\n",
    );
    check_err(
        &driver,
        "/tmp/krait-host-dev-mismatch.kr",
        "let type mismatch: Tensor vs DeviceTensor",
    );
}
