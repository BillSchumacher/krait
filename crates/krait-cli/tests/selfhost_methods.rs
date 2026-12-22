mod common;

use std::path::Path;
use std::process::Command;

fn krait(driver: &Path, args: &[&str]) -> std::process::Output {
    Command::new(driver)
        .current_dir(std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(args)
        .output()
        .expect("run selfhost compiler")
}

#[test]
fn selfhost_supports_float_preds_and_simd_cast() {
    let driver = common::selfhost_driver();

    let ok_path = "/tmp/krait-methods-ok.kr";
    let ok_c = "/tmp/krait-methods-ok.c";
    let ok_bin = "/tmp/krait-methods-ok-bin";
    std::fs::write(
        ok_path,
        concat!(
            "fn check_f32(x: f32) -> bool { x.is_finite() && !x.is_nan() }\n",
            "fn check_f64_ref(x: &f64) -> bool { x.is_finite() && !x.is_nan() }\n",
            "fn check_bf16(x: bf16) -> bool { x.is_finite() }\n",
            "fn cast_vec(v: Simd<i32, 4>) -> Simd<f32, 4> { v.cast::<f32>() }\n",
            "fn cast_vec_ref(v: &Simd<f32, 4>) -> Simd<i32, 4> { v.cast::<i32>() }\n",
            "fn main() -> i32 {\n",
            "    let a: f32 = 1.5;\n",
            "    if !check_f32(a) { return 1; }\n",
            "    let b: f64 = 2.0;\n",
            "    if !check_f64_ref(&b) { return 2; }\n",
            "    let c: bf16 = 0.5;\n",
            "    if !check_bf16(c) { return 3; }\n",
            "    0\n",
            "}\n",
        ),
    )
    .unwrap();
    let ok = krait(&driver, &["build", ok_path, "--emit-c", ok_c]);
    assert!(
        ok.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&ok.stdout),
        String::from_utf8_lossy(&ok.stderr)
    );
    let csrc = std::fs::read_to_string(ok_c).unwrap();
    assert!(csrc.contains("__builtin_isfinite("), "{csrc}");
    assert!(csrc.contains("__builtin_isnan("), "{csrc}");
    assert!(csrc.contains("krait_bf16_to_f32("), "{csrc}");
    assert!(csrc.contains("Kv_1_4"), "{csrc}");
    assert!(csrc.contains("Kv_10_4"), "{csrc}");

    let built = krait(&driver, &["build", ok_path, "--dynamic", "-o", ok_bin]);
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let run = Command::new(ok_bin).output().expect("run compiled binary");
    assert_eq!(run.status.code(), Some(0));

    let bad_float_path = "/tmp/krait-methods-bad-float.kr";
    std::fs::write(
        bad_float_path,
        "fn bad(x: i32) -> bool { x.is_finite() }\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let bad_float = krait(&driver, &["check", bad_float_path]);
    assert_eq!(bad_float.status.code(), Some(1), "{bad_float_path}");

    let bad_cast_path = "/tmp/krait-methods-bad-cast.kr";
    std::fs::write(
        bad_cast_path,
        "fn bad(x: i32) -> f32 { x.cast::<f32>() }\nfn main() -> i32 { 0 }\n",
    )
    .unwrap();
    let bad_cast = krait(&driver, &["check", bad_cast_path]);
    assert_eq!(bad_cast.status.code(), Some(1), "{bad_cast_path}");
}
