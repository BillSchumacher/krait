use std::path::PathBuf;
use std::process::Command;

pub fn runtime_lib() -> PathBuf {
    if let Some(found) = find_runtime_lib() {
        return found;
    }
    let status = Command::new("cargo")
        .args(["build", "-p", "krait-runtime"])
        .current_dir(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .status()
        .expect("build krait-runtime");
    assert!(status.success(), "cargo build -p krait-runtime failed");
    find_runtime_lib().expect("libkrait_runtime.a not found after cargo build")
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
        if let Ok(entries) = std::fs::read_dir(&deps) {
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
