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

fn assert_same(driver: &Path, args: &[&str]) {
    let host_out = capture(&host(), args);
    let self_out = capture(driver, args);
    let host_stdout = String::from_utf8_lossy(&host_out.stdout);
    let self_stdout = String::from_utf8_lossy(&self_out.stdout);
    let host_stderr = String::from_utf8_lossy(&host_out.stderr);
    let self_stderr = String::from_utf8_lossy(&self_out.stderr);
    assert_eq!(
        host_out.status.code(),
        self_out.status.code(),
        "{args:?} stdout host={host_stdout} self={self_stdout} stderr host={host_stderr} self={self_stderr}"
    );
    assert_eq!(host_out.stdout, self_out.stdout, "{args:?}");
    assert_eq!(host_out.stderr, self_out.stderr, "{args:?}");
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-cli-test");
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

#[test]
fn selfhost_commands_match_host_diagnostics() {
    let driver = build_driver();
    assert_same(&driver, &[]);
    assert_same(&driver, &["nope"]);
    assert_same(&driver, &["check", "examples/add.kr"]);
    assert_same(&driver, &["check", "examples/type_error.kr"]);
    assert_same(&driver, &["check", "examples/type_error.kr", "--json"]);
    assert_same(&driver, &["check", "examples/add.kr", "--json"]);
    assert_same(&driver, &["check", "/tmp/krait-no-such.kr"]);
    assert_same(&driver, &["check", "examples/add.kr", "--nope"]);
    assert_same(&driver, &["axioms", "examples/add.kr"]);
    assert_same(&driver, &["axioms", "examples/type_error.kr"]);
    assert_same(
        &driver,
        &[
            "build",
            "examples/type_error.kr",
            "-o",
            "/tmp/krait-cli-type-error",
        ],
    );
    let runtime = common::runtime_lib();
    let rt = runtime.to_str().unwrap();
    let built = capture(
        &driver,
        &[
            "build",
            "examples/add.kr",
            "--runtime",
            rt,
            "--static",
            "-o",
            "/tmp/krait-cli-add",
        ],
    );
    assert!(
        built.status.success(),
        "{}",
        String::from_utf8_lossy(&built.stderr)
    );
    assert_eq!(built.stdout, b"built /tmp/krait-cli-add\n");
    assert!(Command::new("/tmp/krait-cli-add").status().unwrap().success());
    let tested = capture(
        &driver,
        &[
            "test",
            "examples/add.kr",
            "--runtime",
            rt,
            "--static",
            "-o",
            "/tmp/krait-cli-test-add",
        ],
    );
    assert!(
        tested.status.success(),
        "{}",
        String::from_utf8_lossy(&tested.stderr)
    );
    assert_eq!(tested.stdout, b"test ok: examples/add.kr\n");
    std::fs::write("/tmp/krait-cli-exit1.kr", "fn main() -> i32 {\n    1\n}\n").unwrap();
    let failed = capture(
        &driver,
        &[
            "test",
            "/tmp/krait-cli-exit1.kr",
            "--runtime",
            rt,
            "--static",
            "-o",
            "/tmp/krait-cli-exit1",
        ],
    );
    assert_eq!(failed.status.code(), Some(1));
    assert_eq!(failed.stderr, b"test failed: exit status: 1\n");
}

#[test]
fn docs_name_selfhost_host_commands() {
    for name in ["README.md", "docs/SPEC.md", "docs/RETIRING_RUST.md"] {
        let text = std::fs::read_to_string(repo_root().join(name)).expect(name);
        for phrase in ["krait check", "krait build", "krait test", "krait axioms"] {
            assert!(text.contains(phrase), "{name} missing {phrase}");
        }
    }
}
