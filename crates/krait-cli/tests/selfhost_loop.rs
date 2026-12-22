use std::path::PathBuf;
use std::process::Command;

mod common;
use common::runtime_lib;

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
    let host = common::selfhost_driver();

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
    compile_generated_c(
        "/tmp/krait-selfhost-loop-add.c",
        "/tmp/krait-selfhost-loop-add",
    );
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
