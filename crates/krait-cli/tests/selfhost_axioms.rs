use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-axioms-cc");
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

#[test]
fn selfhost_axioms_emits_foreign_contract_entries() {
    let driver = build_driver();

    let empty = krait(&driver, &["axioms", "examples/add.kr"]);
    assert!(empty.status.success());
    let empty_text = String::from_utf8_lossy(&empty.stdout);
    assert!(empty_text.contains("\"axioms\": []"), "{empty_text}");

    let gpu = krait(&driver, &["axioms", "examples/gpu_dot.kr"]);
    assert!(gpu.status.success());
    let gpu_text = String::from_utf8_lossy(&gpu.stdout);
    assert!(gpu_text.contains("\"name\": \"cublas_sdot\""), "{gpu_text}");
    assert!(gpu_text.contains("\"source\": \"foreign contract\""), "{gpu_text}");
    assert!(
        gpu_text.contains("\"source\": \"foreign contract: gpu vendor library\""),
        "{gpu_text}"
    );
    assert!(gpu_text.contains("\"gpu_dot\""), "{gpu_text}");
    assert!(gpu_text.contains("\"main\""), "{gpu_text}");

    let plain = "/tmp/krait-axioms-plain.kr";
    std::fs::write(
        plain,
        "extern \"C\" {\n    fn abs(n: i32) -> i32\n        requires { true }\n}\nfn main() -> i32 { abs(0) }\n",
    )
    .unwrap();
    let out = krait(&driver, &["axioms", plain]);
    assert!(out.status.success());
    let text = String::from_utf8_lossy(&out.stdout);
    assert!(text.contains("\"name\": \"abs\""), "{text}");
    assert!(text.contains("\"source\": \"foreign contract\""), "{text}");
    assert!(
        !text.contains("gpu vendor library"),
        "non-GPU extern should not be tagged as GPU vendor: {text}"
    );
}
