mod common;

use std::path::Path;
use std::process::Command;

fn krait(driver: &Path, args: &[&str]) -> std::process::Output {
    Command::new(driver)
        .current_dir(std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."))
        .args(args)
        .output()
        .expect("run selfhost compiler")
}

#[test]
fn selfhost_supports_never_type() {
    let driver = common::selfhost_driver();

    let path = "/tmp/krait-never.kr";
    let cpath = "/tmp/krait-never.c";
    std::fs::write(
        path,
        concat!(
            "extern \"C\" { fn krait_die() -> !; }\n",
            "fn diverge(flag: bool) -> i32 {\n",
            "    if flag { return krait_die(); }\n",
            "    42\n",
            "}\n",
            "fn main() -> i32 { if diverge(false) == 42 { 0 } else { 1 } }\n",
        ),
    )
    .unwrap();
    let built = krait(&driver, &["build", path, "--emit-c", cpath]);
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let csrc = std::fs::read_to_string(cpath).unwrap();
    assert!(csrc.contains("void krait_die("), "{csrc}");
}
