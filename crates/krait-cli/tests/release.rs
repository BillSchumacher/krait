use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn krait_bin() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

#[test]
fn krait_release_writes_tarball_and_sha256sums() {
    let dist = PathBuf::from("/tmp/krait-release-dist");
    let _ = fs::remove_dir_all(&dist);
    fs::create_dir_all(&dist).unwrap();
    let output = Command::new(krait_bin())
        .current_dir(repo_root())
        .args([
            "release",
            "--out",
            dist.to_str().unwrap(),
            "--target",
            "linux-amd64",
        ])
        .output()
        .expect("krait release");
    assert!(
        output.status.success(),
        "krait release failed: stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    let sums = dist.join("SHA256SUMS");
    assert!(sums.exists(), "missing SHA256SUMS");
    let listing: Vec<_> = fs::read_dir(&dist)
        .unwrap()
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    let tarball = listing
        .iter()
        .find(|n| n.starts_with("krait-") && n.ends_with(".tar.gz") && !n.contains("selfhost"))
        .cloned()
        .unwrap_or_else(|| panic!("missing krait tarball in {listing:?}"));
    assert!(
        tarball.contains("linux-amd64") || tarball.contains("x86_64"),
        "{tarball}"
    );
    let extract = PathBuf::from("/tmp/krait-release-extract");
    let _ = fs::remove_dir_all(&extract);
    fs::create_dir_all(&extract).unwrap();
    let tar = Command::new("tar")
        .args(["-tzf", dist.join(&tarball).to_str().unwrap()])
        .output()
        .expect("tar tzf");
    assert!(
        tar.status.success(),
        "{}",
        String::from_utf8_lossy(&tar.stderr)
    );
    let names = String::from_utf8_lossy(&tar.stdout);
    assert!(names.contains("krait"), "{names}");
    assert!(names.contains("libkrait_runtime.a"), "{names}");
    assert!(names.contains("LICENSE"), "{names}");
    assert!(names.contains("README.md"), "{names}");
    let check = Command::new("sha256sum")
        .args(["-c", "SHA256SUMS"])
        .current_dir(&dist)
        .output()
        .expect("sha256sum -c");
    assert!(
        check.status.success(),
        "checksum failed: {} {}",
        String::from_utf8_lossy(&check.stdout),
        String::from_utf8_lossy(&check.stderr)
    );
}

#[test]
fn krait_release_includes_selfhost_artifact() {
    let dist = PathBuf::from("/tmp/krait-release-selfhost-dist");
    let _ = fs::remove_dir_all(&dist);
    fs::create_dir_all(&dist).unwrap();
    let output = Command::new(krait_bin())
        .current_dir(repo_root())
        .args([
            "release",
            "--out",
            dist.to_str().unwrap(),
            "--target",
            "linux-amd64",
            "--selfhost",
        ])
        .output()
        .expect("krait release --selfhost");
    assert!(
        output.status.success(),
        "krait release --selfhost failed: stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    let listing: Vec<_> = fs::read_dir(&dist)
        .unwrap()
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    assert!(
        listing
            .iter()
            .any(|n| n.contains("selfhost") && n.ends_with(".tar.gz")),
        "expected krait-selfhost archive in {listing:?}"
    );
}

#[test]
fn darwin_release_selfhost_does_not_require_static_crt() {
    let dist = PathBuf::from("/tmp/krait-release-darwin-dist");
    let _ = fs::remove_dir_all(&dist);
    fs::create_dir_all(&dist).unwrap();
    let output = Command::new(krait_bin())
        .current_dir(repo_root())
        .args([
            "release",
            "--out",
            dist.to_str().unwrap(),
            "--target",
            "darwin-arm64",
            "--selfhost",
        ])
        .output()
        .expect("krait release --target darwin-arm64");
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        !stderr.contains("static linking requested"),
        "darwin release must not require a static CRT: {stderr}"
    );
    assert!(
        output.status.success(),
        "darwin release failed: stdout={} stderr={stderr}",
        String::from_utf8_lossy(&output.stdout)
    );
    let listing: Vec<_> = fs::read_dir(&dist)
        .unwrap()
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    assert!(
        listing
            .iter()
            .any(|n| n.contains("darwin-arm64") && n.ends_with(".tar.gz")),
        "expected darwin-arm64 archive in {listing:?}"
    );
}

#[test]
fn release_script_builds_archives_and_checksums() {
    let script = repo_root().join("scripts/release.sh");
    assert!(script.exists(), "scripts/release.sh must exist");
    let dist = repo_root().join("dist");
    let output = Command::new("bash")
        .arg(&script)
        .current_dir(repo_root())
        .env("KRAIT_DIST", dist.to_str().unwrap())
        .env("KRAIT_BIN", krait_bin())
        .output()
        .expect("scripts/release.sh");
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        output.status.success(),
        "release.sh failed: stdout={stdout} stderr={stderr}"
    );
    assert!(
        !stdout.contains("unknown-linux-musl"),
        "a host krait must not link a musl runtime into the gnu archive: {stdout}"
    );
    assert!(dist.join("SHA256SUMS").exists());
}
