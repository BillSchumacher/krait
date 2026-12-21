//! Release packaging: versioned archives and SHA-256 checksums.

use krait_domain::{LinkMode, TargetTriple};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::Command;

#[derive(Clone, Debug)]
pub struct ReleaseOptions {
    pub version: String,
    pub target: String,
    pub out_dir: PathBuf,
    pub krait_bin: PathBuf,
    pub selfhost_bin: Option<PathBuf>,
    pub license: PathBuf,
    pub readme: PathBuf,
}

#[derive(Clone, Debug)]
pub struct ReleaseReport {
    pub archives: Vec<PathBuf>,
    pub checksums: PathBuf,
}

/// Linux release binaries are static. Darwin links libSystem.
pub fn release_link_mode(target: TargetTriple) -> LinkMode {
    if target.is_linux() {
        LinkMode::Static
    } else {
        LinkMode::Default
    }
}

/// File name for a host or self-host release archive.
pub fn archive_name(version: &str, target: &str, selfhost: bool) -> String {
    if selfhost {
        format!("krait-selfhost-{version}-{target}.tar.gz")
    } else {
        format!("krait-{version}-{target}.tar.gz")
    }
}

pub fn package_release(opts: &ReleaseOptions) -> Result<ReleaseReport, String> {
    fs::create_dir_all(&opts.out_dir).map_err(|e| e.to_string())?;
    let mut archives = Vec::new();
    archives.push(pack_one(opts, &opts.krait_bin, "krait", false)?);
    if let Some(selfhost) = &opts.selfhost_bin {
        archives.push(pack_one(opts, selfhost, "krait-selfhost", true)?);
    }
    let checksums = write_checksums(&opts.out_dir, &archives)?;
    Ok(ReleaseReport {
        archives,
        checksums,
    })
}

fn pack_one(
    opts: &ReleaseOptions,
    binary: &Path,
    bin_name: &str,
    selfhost: bool,
) -> Result<PathBuf, String> {
    if !binary.exists() {
        return Err(format!("missing binary {}", binary.display()));
    }
    let staging = opts.out_dir.join(format!(".stage-{bin_name}"));
    let _ = fs::remove_dir_all(&staging);
    fs::create_dir_all(&staging).map_err(|e| e.to_string())?;
    fs::copy(binary, staging.join(bin_name)).map_err(|e| e.to_string())?;
    fs::copy(&opts.license, staging.join("LICENSE")).map_err(|e| e.to_string())?;
    fs::copy(&opts.readme, staging.join("README.md")).map_err(|e| e.to_string())?;
    let archive = opts
        .out_dir
        .join(archive_name(&opts.version, &opts.target, selfhost));
    let status = Command::new("tar")
        .args([
            "-czf",
            archive.to_str().ok_or("archive path")?,
            "-C",
            staging.to_str().ok_or("staging path")?,
            bin_name,
            "LICENSE",
            "README.md",
        ])
        .status()
        .map_err(|e| format!("tar failed to start: {e}"))?;
    let _ = fs::remove_dir_all(&staging);
    if !status.success() {
        return Err(format!("tar failed for {}", archive.display()));
    }
    Ok(archive)
}

fn write_checksums(out_dir: &Path, archives: &[PathBuf]) -> Result<PathBuf, String> {
    let mut lines = Vec::new();
    let mut names: Vec<PathBuf> = archives.to_vec();
    names.sort();
    for archive in names {
        let digest = sha256_file(&archive)?;
        let name = archive
            .file_name()
            .and_then(|s| s.to_str())
            .ok_or("archive file name")?;
        lines.push(format!("{digest}  {name}"));
    }
    let path = out_dir.join("SHA256SUMS");
    let mut body = lines.join("\n");
    body.push('\n');
    fs::write(&path, body).map_err(|e| e.to_string())?;
    Ok(path)
}

fn sha256_file(path: &Path) -> Result<String, String> {
    let mut file = fs::File::open(path).map_err(|e| e.to_string())?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 8192];
    loop {
        let n = file.read(&mut buf).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hex_encode(&hasher.finalize()))
}

fn hex_encode(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0xf) as usize] as char);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn archive_names_include_version_and_go_target() {
        assert_eq!(
            archive_name("0.1.0", "linux-amd64", false),
            "krait-0.1.0-linux-amd64.tar.gz"
        );
        assert_eq!(
            archive_name("0.1.0", "linux-amd64", true),
            "krait-selfhost-0.1.0-linux-amd64.tar.gz"
        );
    }

    #[test]
    fn linux_releases_are_static_and_darwin_releases_are_not() {
        assert_eq!(
            release_link_mode(TargetTriple::X86_64LinuxMusl),
            LinkMode::Static
        );
        assert_eq!(
            release_link_mode(TargetTriple::Aarch64LinuxMusl),
            LinkMode::Static
        );
        assert_eq!(
            release_link_mode(TargetTriple::Aarch64Macos),
            LinkMode::Default
        );
    }
}
