use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

#[test]
fn selfcompile_script_uses_krait_without_cargo() {
    let script = repo_root().join("scripts/selfcompile.sh");
    let text = std::fs::read_to_string(&script).expect("scripts/selfcompile.sh");
    assert!(
        text.lines().all(|line| {
            let code = line.split('#').next().unwrap_or("");
            !code.contains("cargo")
        }),
        "selfcompile.sh must compile with the krait binary, not cargo"
    );
    assert!(
        text.contains("selfhost/krait.kr"),
        "selfcompile.sh must compile the Krait compiler"
    );
    assert!(
        text.lines().all(|line| {
            let code = line.split('#').next().unwrap_or("");
            !code.contains("clang")
        }),
        "selfcompile.sh must let the krait driver link"
    );
    assert!(
        text.contains("--static"),
        "selfcompile.sh must pass the static link flag to the driver"
    );
    assert!(
        text.lines().all(|line| {
            let code = line.split('#').next().unwrap_or("");
            !code.contains("--runtime") && !code.contains("KRAIT_RUNTIME_LIB")
        }),
        "selfcompile.sh must link the runtime the compiler emits, not an archive"
    );
    assert!(
        text.contains(" build ") && text.contains(" check "),
        "selfcompile.sh must use the host check and build commands"
    );
}

#[test]
fn docs_describe_the_selfhost_driver_link() {
    let root = repo_root();
    let readme = std::fs::read_to_string(root.join("README.md")).expect("README");
    let spec = std::fs::read_to_string(root.join("docs/SPEC.md")).expect("SPEC");
    let retiring =
        std::fs::read_to_string(root.join("docs/RETIRING_RUST.md")).expect("RETIRING_RUST");
    for (name, text) in [
        ("README", readme),
        ("SPEC", spec),
        ("RETIRING_RUST", retiring),
    ] {
        assert!(
            text.contains("--runtime")
                && text.contains("--static")
                && text.contains("selfhost/krait.kr"),
            "{name} must document the self-hosted driver"
        );
        assert!(
            text.contains("-fuse-ld=lld") || text.contains("fuse-ld=lld"),
            "{name} must document the static lld link"
        );
    }
}

#[test]
fn verify_selfhost_bootstrap_script_reaches_stage3_fixed_point() {
    let script = repo_root().join("scripts/verify-selfhost-bootstrap.sh");
    assert!(
        script.exists(),
        "scripts/verify-selfhost-bootstrap.sh must exist"
    );
    let output = Command::new("bash")
        .arg(&script)
        .current_dir(repo_root())
        .env("KRAIT_BIN", env!("CARGO_BIN_EXE_krait"))
        .env_remove("KRAIT_RUNTIME_LIB")
        .output()
        .expect("run bootstrap verification");
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        output.status.success(),
        "bootstrap verification failed: stdout={stdout} stderr={stderr}"
    );
    assert!(
        stdout.contains("stage2") && stdout.contains("stage3"),
        "expected stage2/stage3 fixed-point report: {stdout}"
    );
    assert!(
        stdout.to_lowercase().contains("fixed-point")
            || stdout.to_lowercase().contains("fixed point")
            || stdout.contains("equivalent"),
        "expected fixed-point equivalence message: {stdout}"
    );
}
