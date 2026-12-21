mod common;

use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn capture(bin: &Path, args: &[&str]) -> std::process::Output {
    Command::new(bin)
        .current_dir(repo_root())
        .args(args)
        .output()
        .expect("run krait")
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-safety");
    let built = capture(
        &host(),
        &[
            "build",
            "selfhost/krait.kr",
            "--unproved",
            "-o",
            out.to_str().unwrap(),
        ],
    );
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    out
}

fn read_c(path: &str) -> String {
    std::fs::read_to_string(path).unwrap_or_else(|err| panic!("read {path}: {err}"))
}

#[test]
fn proved_build_elides_discharged_checks_and_rejects_the_rest() {
    let driver = build_driver();
    let proved = capture(
        &driver,
        &[
            "build",
            "examples/add.kr",
            "--emit-c",
            "/tmp/krait-safety-add.c",
        ],
    );
    assert!(
        proved.status.success(),
        "{}",
        String::from_utf8_lossy(&proved.stderr)
    );
    let proved_c = read_c("/tmp/krait-safety-add.c");
    assert!(
        proved_c.contains("proved: check elided"),
        "{proved_c}"
    );
    assert!(
        !proved_c.contains("krait_panic_overflow"),
        "{proved_c}"
    );

    let unproved = capture(
        &driver,
        &[
            "build",
            "examples/add.kr",
            "--unproved",
            "--emit-c",
            "/tmp/krait-safety-add-checked.c",
        ],
    );
    assert!(
        unproved.status.success(),
        "{}",
        String::from_utf8_lossy(&unproved.stderr)
    );
    let checked = read_c("/tmp/krait-safety-add-checked.c");
    assert!(checked.contains("krait_panic_overflow"), "{checked}");
    assert!(checked.contains("krait_add_i32"), "{checked}");

    std::fs::write(
        "/tmp/krait-safety-ovf.kr",
        "fn main() -> i32 {\n    let x: i32 = 2000000000;\n    x + x\n}\n",
    )
    .unwrap();
    let rejected = capture(&driver, &["check", "/tmp/krait-safety-ovf.kr"]);
    assert_eq!(rejected.status.code(), Some(1));
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0302"), "{err}");
    assert!(err.contains("no overflow"), "{err}");

    let kept = capture(
        &driver,
        &[
            "build",
            "/tmp/krait-safety-ovf.kr",
            "--unproved",
            "--emit-c",
            "/tmp/krait-safety-ovf.c",
        ],
    );
    assert!(
        kept.status.success(),
        "{}",
        String::from_utf8_lossy(&kept.stderr)
    );
    let ovf_c = read_c("/tmp/krait-safety-ovf.c");
    assert!(ovf_c.contains("krait_panic_overflow"), "{ovf_c}");
    assert!(ovf_c.contains("krait_add_i32"), "{ovf_c}");

    std::fs::write(
        "/tmp/krait-safety-div.kr",
        "fn main() -> i32 {\n    let n: i32 = 0;\n    1 / n\n}\n",
    )
    .unwrap();
    let div = capture(&driver, &["check", "/tmp/krait-safety-div.kr"]);
    assert_eq!(div.status.code(), Some(1));
    let div_err = String::from_utf8_lossy(&div.stderr);
    assert!(div_err.contains("K0303"), "{div_err}");

    let runtime = common::runtime_lib();
    let linked = capture(
        &driver,
        &[
            "build",
            "examples/add.kr",
            "--runtime",
            runtime.to_str().unwrap(),
            "--static",
            "-o",
            "/tmp/krait-safety-add",
        ],
    );
    assert!(
        linked.status.success(),
        "{}",
        String::from_utf8_lossy(&linked.stderr)
    );
    assert!(Command::new("/tmp/krait-safety-add").status().unwrap().success());
}
