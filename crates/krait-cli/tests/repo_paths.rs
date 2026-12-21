use std::fs;
use std::path::{Path, PathBuf};

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn collect_files(dir: &Path, out: &mut Vec<PathBuf>) {
    let entries = fs::read_dir(dir).unwrap_or_else(|err| panic!("read {}: {err}", dir.display()));
    for entry in entries {
        let path = entry.expect("dir entry").path();
        let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
        if name == ".git" || name == "target" || name == "dist" || name == ".krait-cache" {
            continue;
        }
        if path.is_dir() {
            collect_files(&path, out);
        } else {
            out.push(path);
        }
    }
}

fn is_text_source(path: &Path) -> bool {
    matches!(
        path.extension().and_then(|ext| ext.to_str()),
        Some("md" | "yml" | "yaml" | "rs" | "sh" | "kr" | "py" | "toml")
    )
}

#[test]
fn repo_does_not_cite_missing_workspace_paths() {
    let root = repo_root();
    let mut files = Vec::new();
    collect_files(&root, &mut files);
    let mut missing = Vec::new();
    for path in files {
        if !is_text_source(&path) || path.ends_with("tests/repo_paths.rs") {
            continue;
        }
        let Ok(text) = fs::read_to_string(&path) else {
            continue;
        };
        for (idx, line) in text.lines().enumerate() {
            if let Some(start) = line.find("/workspace/") {
                let cited = line[start..]
                    .split(|c: char| c.is_whitespace() || matches!(c, '`' | ')' | '"' | '\'' | ','))
                    .next()
                    .unwrap_or("");
                let relative = cited.trim_start_matches("/workspace/");
                if relative.is_empty() || !root.join(relative).exists() {
                    missing.push(format!(
                        "{}:{} cites missing {cited}",
                        path.display(),
                        idx + 1
                    ));
                }
            }
        }
    }
    assert!(
        missing.is_empty(),
        "docs and sources must not cite missing local paths:\n{}",
        missing.join("\n")
    );
}

#[test]
fn ci_installs_qemu_user_instead_of_virtual_static_package() {
    let ci = fs::read_to_string(repo_root().join(".github/workflows/ci.yml")).expect("ci.yml");
    assert!(
        !ci.contains("qemu-user-static"),
        "Ubuntu 26.04 has no qemu-user-static install candidate; use qemu-user"
    );
    assert!(
        ci.contains("qemu-user"),
        "CI should install qemu-user for ARM64 user-mode emulation"
    );
    assert!(
        ci.contains("musl-tools"),
        "CI should install musl-tools for static musl release builds"
    );
    assert!(
        ci.contains("x86_64-unknown-linux-musl"),
        "CI should add the musl Rust target used by static musl tests"
    );
    assert!(
        ci.contains("python3-numpy"),
        "CI should install python3-numpy for the release kernel baseline"
    );
}
