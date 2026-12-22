use std::fs::{self, OpenOptions};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

#[allow(dead_code)]
pub fn runtime_lib() -> PathBuf {
    if let Some(found) = find_runtime_lib() {
        return found;
    }
    let status = Command::new("cargo")
        .args(["build", "-p", "krait-runtime"])
        .current_dir(repo_root())
        .status()
        .expect("build krait-runtime");
    assert!(status.success(), "cargo build -p krait-runtime failed");
    find_runtime_lib().expect("libkrait_runtime.a not found after cargo build")
}

/// Build `selfhost/krait.kr` once per (host binary, `selfhost/*` contents) and
/// reuse the cached executable across all integration test binaries.
#[allow(dead_code)]
pub fn selfhost_driver() -> PathBuf {
    let root = repo_root();
    let host = PathBuf::from(env!("CARGO_BIN_EXE_krait"));
    let hash = driver_fingerprint(&root, &host);
    let cache_dir = root.join("target").join("selfhost-test-cache");
    fs::create_dir_all(&cache_dir).expect("create selfhost test cache dir");
    let out = cache_dir.join(format!("krait-selfhost-{hash:016x}"));
    if out.exists() {
        return out;
    }
    let _guard = LockGuard::acquire(cache_dir.join("driver.lock"));
    if out.exists() {
        return out;
    }
    let tmp = cache_dir.join(format!("krait-selfhost-{hash:016x}.{}.tmp", std::process::id()));
    let built = Command::new(&host)
        .current_dir(&root)
        .args([
            "build",
            "selfhost/krait.kr",
            "--unproved",
            "--static",
            "-o",
            tmp.to_str().unwrap(),
        ])
        .output()
        .expect("build cached selfhost compiler");
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    fs::rename(&tmp, &out).expect("commit cached selfhost compiler");
    out
}

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn driver_fingerprint(root: &Path, host: &Path) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    let mut entries: Vec<PathBuf> = fs::read_dir(root.join("selfhost"))
        .expect("read selfhost dir")
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| {
            matches!(
                p.extension().and_then(|s| s.to_str()),
                Some("kr") | Some("s")
            )
        })
        .collect();
    entries.sort();
    for path in entries {
        if let Some(name) = path.file_name().and_then(|s| s.to_str()) {
            fnv_update(&mut h, name.as_bytes());
        }
        if let Ok(bytes) = fs::read(&path) {
            fnv_update(&mut h, &bytes);
        }
    }
    if let Ok(meta) = fs::metadata(host) {
        fnv_update(&mut h, &meta.len().to_le_bytes());
        if let Ok(modified) = meta.modified() {
            if let Ok(dur) = modified.duration_since(std::time::UNIX_EPOCH) {
                fnv_update(&mut h, &dur.as_nanos().to_le_bytes());
            }
        }
    }
    h
}

fn fnv_update(h: &mut u64, bytes: &[u8]) {
    for &b in bytes {
        *h ^= b as u64;
        *h = h.wrapping_mul(0x100000001b3);
    }
}

struct LockGuard(PathBuf);

impl LockGuard {
    fn acquire(path: PathBuf) -> Self {
        loop {
            match OpenOptions::new().write(true).create_new(true).open(&path) {
                Ok(_) => return Self(path),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                    std::thread::sleep(Duration::from_millis(50));
                }
                Err(e) => panic!("failed to acquire cache lock {path:?}: {e}"),
            }
        }
    }
}

impl Drop for LockGuard {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn find_runtime_lib() -> Option<PathBuf> {
    let mut roots = vec![
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../target/debug"),
        PathBuf::from("target/debug"),
    ];
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            roots.push(dir.to_path_buf());
            roots.push(dir.join(".."));
        }
    }
    for root in roots {
        let direct = root.join("libkrait_runtime.a");
        if direct.exists() {
            return Some(direct);
        }
        let deps = root.join("deps");
        if let Ok(entries) = fs::read_dir(&deps) {
            for entry in entries.flatten() {
                let name = entry.file_name();
                let name = name.to_string_lossy();
                if name.starts_with("libkrait_runtime") && name.ends_with(".a") {
                    return Some(entry.path());
                }
            }
        }
    }
    None
}
