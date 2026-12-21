use krait_adapters::{find_runtime_lib, LlvmBackend, Z3Solver};
use krait_application::{
    build_source, package_release, release_link_mode, BuildOptions, ReleaseOptions,
};
use krait_domain::TargetTriple;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

pub fn cmd_release(args: &[String]) -> i32 {
    let mut out_dir = PathBuf::from("dist");
    let mut target = TargetTriple::host();
    let mut selfhost = false;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--out" => {
                i += 1;
                out_dir = PathBuf::from(args.get(i).cloned().unwrap_or_else(|| "dist".into()));
            }
            "--target" => {
                i += 1;
                let t = args.get(i).map(String::as_str).unwrap_or("");
                target = TargetTriple::parse(t).unwrap_or_else(|| {
                    eprintln!("unknown target `{t}`");
                    std::process::exit(2);
                });
            }
            "--selfhost" => selfhost = true,
            other => {
                eprintln!("unknown release option `{other}`");
                return 2;
            }
        }
        i += 1;
    }
    match run_release(&out_dir, target, selfhost) {
        Ok(report) => {
            for archive in &report {
                println!("released {}", archive.display());
            }
            0
        }
        Err(e) => {
            eprintln!("release failed: {e}");
            1
        }
    }
}

fn run_release(
    out_dir: &Path,
    target: TargetTriple,
    selfhost: bool,
) -> Result<Vec<PathBuf>, String> {
    let root = repo_root();
    let krait_bin = env::var("KRAIT_RELEASE_BIN")
        .map(PathBuf::from)
        .ok()
        .filter(|p| p.exists())
        .or_else(|| env::current_exe().ok())
        .ok_or("cannot locate krait binary")?;
    let mut selfhost_bin = None;
    if selfhost {
        selfhost_bin = Some(build_selfhost(&root, target, out_dir)?);
    }
    let runtime_lib = env::var("KRAIT_RUNTIME_LIB")
        .ok()
        .map(PathBuf::from)
        .filter(|p| p.is_file())
        .or_else(|| find_runtime_lib().map(PathBuf::from))
        .ok_or("libkrait_runtime.a not found; build it with `cargo build -p krait-runtime`")?;
    let report = package_release(&ReleaseOptions {
        version: env!("CARGO_PKG_VERSION").into(),
        target: target.go_name().into(),
        out_dir: out_dir.to_path_buf(),
        krait_bin,
        selfhost_bin,
        runtime_lib: Some(runtime_lib),
        license: root.join("LICENSE"),
        readme: root.join("README.md"),
    })?;
    let mut paths = report.archives;
    paths.push(report.checksums);
    Ok(paths)
}

fn build_selfhost(root: &Path, target: TargetTriple, out_dir: &Path) -> Result<PathBuf, String> {
    let src_path = root.join("selfhost/krait.kr");
    let src = fs::read_to_string(&src_path).map_err(|e| e.to_string())?;
    fs::create_dir_all(out_dir).map_err(|e| e.to_string())?;
    let output = out_dir.join("krait-selfhost");
    let report = build_source(
        src_path.to_str().unwrap(),
        &src,
        &Z3Solver,
        &LlvmBackend,
        &BuildOptions {
            target,
            proved: false,
            release: true,
            emit_llvm: false,
            incremental: false,
            output: output.clone(),
            cache_dir: out_dir.join(".selfhost-cache"),
            crate_type: "bin".into(),
            link: release_link_mode(target),
        },
    );
    if !report.ok {
        let msg = report
            .diagnostics
            .iter()
            .map(|d| d.message.clone())
            .collect::<Vec<_>>()
            .join("; ");
        return Err(format!("selfhost build failed: {msg}"));
    }
    Ok(output)
}

fn repo_root() -> PathBuf {
    if let Ok(cwd) = env::current_dir() {
        if cwd.join("LICENSE").exists() && cwd.join("selfhost/krait.kr").exists() {
            return cwd;
        }
    }
    env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."))
}
