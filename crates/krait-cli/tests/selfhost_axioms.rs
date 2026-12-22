mod common;

use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}


fn build_driver() -> PathBuf {
    common::selfhost_driver()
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
    assert!(
        gpu_text.contains("\"name\": \"gpu_kernel:gpu_dot\""),
        "{gpu_text}"
    );
    assert!(
        gpu_text.contains("\"source\": \"hardware model: cuda/metal gpu execution\""),
        "{gpu_text}"
    );
    assert!(gpu_text.contains("\"gpu_dot\""), "{gpu_text}");
    assert!(gpu_text.contains("\"main\""), "{gpu_text}");

    let attrs = "/tmp/krait-axioms-attrs.kr";
    std::fs::write(
        attrs,
        "#[float_mode(ftz, daz)]\nfn fast(x: f32) -> f32 { x }\n#[callback]\nfn hook(x: i32) -> i32 { x }\nfn main() -> i32 { hook(0) }\n",
    )
    .unwrap();
    let aout = krait(&driver, &["axioms", attrs]);
    assert!(aout.status.success());
    let atext = String::from_utf8_lossy(&aout.stdout);
    assert!(atext.contains("\"name\": \"float_mode:fast\""), "{atext}");
    assert!(
        atext.contains("\"source\": \"hardware model: MXCSR/FPCR save-restore\""),
        "{atext}"
    );
    assert!(atext.contains("\"name\": \"callback:hook\""), "{atext}");
    assert!(atext.contains("\"source\": \"checked trampoline\""), "{atext}");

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
