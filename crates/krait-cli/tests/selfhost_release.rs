use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

#[test]
fn selfhost_release_writes_archives_and_sha256sums_without_cargo() {
    let root = repo_root();
    let script = std::fs::read_to_string(root.join("scripts/release.sh")).unwrap();
    let before_cargo = script.split("cargo build").next().unwrap();
    assert!(
        before_cargo.contains("KRAIT_SELFHOST_RELEASE"),
        "the self-hosted release path must run before cargo"
    );
    assert!(before_cargo.contains("release --out"));

    let driver = PathBuf::from("/tmp/krait-selfhost-release-bin");
    let built = Command::new(host())
        .current_dir(&root)
        .args([
            "build",
            "selfhost/krait.kr",
            "--unproved",
            "--static",
            "-o",
            driver.to_str().unwrap(),
        ])
        .output()
        .expect("build selfhost driver");
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );

    let dist = PathBuf::from("/tmp/krait-selfhost-release-dist");
    let _ = std::fs::remove_dir_all(&dist);
    let ran = Command::new("bash")
        .arg(root.join("scripts/release.sh"))
        .current_dir(&root)
        .env("KRAIT_BIN", &driver)
        .env("KRAIT_SELFHOST_RELEASE", "1")
        .env("KRAIT_DIST", &dist)
        .env("KRAIT_TARGET", "linux-amd64")
        .env_remove("KRAIT_RUNTIME_LIB")
        .output()
        .expect("selfhost release.sh");
    let stdout = String::from_utf8_lossy(&ran.stdout);
    let stderr = String::from_utf8_lossy(&ran.stderr);
    assert!(
        ran.status.success(),
        "stdout={stdout} stderr={stderr}"
    );
    assert!(stdout.contains("selfhost release"));
    assert!(!stdout.contains("cargo"), "{stdout}");
    assert!(!stderr.contains("Compiling"), "{stderr}");

    let sums = std::fs::read_to_string(dist.join("SHA256SUMS")).expect("SHA256SUMS");
    assert!(sums.contains("krait-0.1.1-linux-amd64.tar.gz"), "{sums}");
    assert!(
        sums.contains("krait-selfhost-0.1.1-linux-amd64.tar.gz"),
        "{sums}"
    );
    let check = Command::new("sha256sum")
        .args(["-c", "SHA256SUMS"])
        .current_dir(&dist)
        .output()
        .expect("sha256sum -c");
    assert!(
        check.status.success(),
        "{} {}",
        String::from_utf8_lossy(&check.stdout),
        String::from_utf8_lossy(&check.stderr)
    );

    let archive = dist.join("krait-0.1.1-linux-amd64.tar.gz");
    let listing = Command::new("tar")
        .args(["-tzf", archive.to_str().unwrap()])
        .output()
        .expect("tar tzf");
    let names = String::from_utf8_lossy(&listing.stdout);
    assert!(names.contains("krait\n") || names.lines().any(|l| l == "krait"), "{names}");
    assert!(names.contains("LICENSE"), "{names}");
    assert!(names.contains("README.md"), "{names}");
    assert!(!names.contains("libkrait_runtime.a"), "{names}");

    let extract = PathBuf::from("/tmp/krait-selfhost-release-extract");
    let _ = std::fs::remove_dir_all(&extract);
    std::fs::create_dir_all(&extract).unwrap();
    let untar = Command::new("tar")
        .args(["-xzf", archive.to_str().unwrap(), "-C", extract.to_str().unwrap()])
        .status()
        .expect("tar extract");
    assert!(untar.success());
    assert_static(&extract.join("krait"));
}

fn assert_static(bin: &Path) {
    let ldd = Command::new("ldd").arg(bin).output().expect("ldd");
    let text = format!(
        "{}{}",
        String::from_utf8_lossy(&ldd.stdout),
        String::from_utf8_lossy(&ldd.stderr)
    );
    assert!(
        text.contains("not a dynamic executable") || text.contains("statically linked"),
        "{text}"
    );
}
