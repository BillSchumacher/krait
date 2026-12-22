use std::fs;
use std::path::PathBuf;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn read(rel: &str) -> String {
    fs::read_to_string(repo_root().join(rel)).unwrap_or_else(|err| panic!("read {rel}: {err}"))
}

fn code_lines(text: &str) -> impl Iterator<Item = &str> {
    text.lines().map(|line| line.split('#').next().unwrap_or(""))
}

#[test]
fn ci_bootstrap_script_uses_the_previous_release_without_cargo() {
    let script = read("scripts/ci-bootstrap.sh");
    assert!(
        code_lines(&script).all(|line| !line.contains("cargo")),
        "ci-bootstrap.sh must not invoke cargo"
    );
    assert!(script.contains("krait-selfhost-"));
    assert!(script.contains("v0.1.3"));
    assert!(script.contains("SHA256SUMS"));
    assert!(script.contains("sha256sum -c"));
    assert!(script.contains("scripts/verify-selfhost-bootstrap.sh"));
    assert!(script.contains("KRAIT_SELFHOST_RELEASE=1"));
    assert!(script.contains("scripts/release.sh"));
    assert!(
        script.contains("KRAIT_BIN="),
        "both scripts must run from the downloaded binary"
    );
}

#[test]
fn ci_selfhost_job_does_not_install_rust() {
    let ci = read(".github/workflows/ci.yml");
    let test_job = ci
        .split("\n  test:\n")
        .nth(1)
        .expect("test job")
        .split("\n  selfhost:\n")
        .next()
        .expect("test job ends before selfhost");
    assert!(
        test_job.contains("cargo test") || test_job.contains("cargo nextest"),
        "the Rust test job still covers crates/"
    );

    let selfhost = ci.split("\n  selfhost:\n").nth(1).expect("selfhost job");
    assert!(
        !selfhost.lines().any(|line| {
            let trimmed = line.trim_end();
            trimmed.starts_with("  ")
                && !trimmed.starts_with("   ")
                && trimmed.ends_with(':')
        }),
        "selfhost must be the last job so this assertion sees only that job"
    );
    assert!(selfhost.contains("scripts/ci-bootstrap.sh"));
    assert!(selfhost.contains("clang") && selfhost.contains("lld"));
    assert!(!selfhost.contains("cargo"));
    assert!(!selfhost.contains("rust-toolchain"));
    assert!(!selfhost.contains("dtolnay"));
}
