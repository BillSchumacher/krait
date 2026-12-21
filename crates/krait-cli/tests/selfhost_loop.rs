use krait_adapters::{LlvmBackend, Z3Solver};
use krait_application::{build_source, BuildOptions};
use krait_domain::TargetTriple;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn dummy(output: PathBuf) -> BuildOptions {
    let cache = output
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("out")
        .to_string();
    BuildOptions {
        target: TargetTriple::host(),
        proved: false,
        release: false,
        emit_llvm: false,
        incremental: false,
        output,
        cache_dir: PathBuf::from(format!("/tmp/krait-selfhost-loop-cache-{cache}")),
        crate_type: "bin".into(),
        link: krait_domain::LinkMode::Default,
    }
}

fn runtime_lib() -> PathBuf {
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
            return direct;
        }
        let deps = root.join("deps");
        if let Ok(entries) = std::fs::read_dir(&deps) {
            for e in entries.flatten() {
                let name = e.file_name();
                let name = name.to_string_lossy();
                if name.starts_with("libkrait_runtime") && name.ends_with(".a") {
                    return e.path();
                }
            }
        }
    }
    panic!("libkrait_runtime.a not found");
}

fn compile_generated_c(c_path: &str, bin_path: &str) {
    let status = Command::new("clang")
        .args([
            c_path,
            runtime_lib().to_str().unwrap(),
            "-lpthread",
            "-ldl",
            "-lm",
            "-o",
            bin_path,
        ])
        .status()
        .expect("clang generated C");
    assert!(status.success(), "{status}");
}

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

#[test]
fn krait_compiler_written_in_krait_compiles_itself() {
    let path = repo_root().join("selfhost/krait.kr");
    let src = fs::read_to_string(&path).expect("selfhost/krait.kr");
    let host = PathBuf::from("/tmp/krait-selfhost-loop-host");
    let report = build_source(
        path.to_str().unwrap(),
        &src,
        &Z3Solver,
        &LlvmBackend,
        &dummy(host.clone()),
    );
    assert!(report.ok, "{:?}", report.diagnostics);

    let status = Command::new(&host)
        .current_dir(repo_root())
        .args(["selfhost/krait.kr", "/tmp/krait-selfhost-loop-stage1.c"])
        .status()
        .expect("host kraitc compiles itself");
    assert!(status.success(), "{status}");
    compile_generated_c(
        "/tmp/krait-selfhost-loop-stage1.c",
        "/tmp/krait-selfhost-loop-stage1",
    );

    let status = Command::new("/tmp/krait-selfhost-loop-stage1")
        .current_dir(repo_root())
        .args(["selfhost/krait.kr", "/tmp/krait-selfhost-loop-stage2.c"])
        .status()
        .expect("stage1 kraitc compiles itself");
    assert!(status.success(), "{status}");
    compile_generated_c(
        "/tmp/krait-selfhost-loop-stage2.c",
        "/tmp/krait-selfhost-loop-stage2",
    );

    let status = Command::new("/tmp/krait-selfhost-loop-stage2")
        .current_dir(repo_root())
        .args(["examples/add.kr", "/tmp/krait-selfhost-loop-add.c"])
        .status()
        .expect("stage2 kraitc compiles add.kr");
    assert!(status.success(), "{status}");
    compile_generated_c("/tmp/krait-selfhost-loop-add.c", "/tmp/krait-selfhost-loop-add");
    let run = Command::new("/tmp/krait-selfhost-loop-add")
        .status()
        .expect("run add");
    assert!(run.success(), "{run}");

    let rejected = Command::new("/tmp/krait-selfhost-loop-stage2")
        .current_dir(repo_root())
        .args(["examples/type_error.kr", "/tmp/krait-selfhost-loop-bad.c"])
        .status()
        .expect("stage2 rejects type error");
    assert!(!rejected.success(), "type error should be rejected");
}
