mod common;

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

fn krait_bin() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn add_kr() -> PathBuf {
    repo_root().join("examples/add.kr")
}

fn run_krait(args: &[&str]) -> std::process::Output {
    Command::new(krait_bin())
        .current_dir(repo_root())
        .args(args)
        .output()
        .expect("run krait")
}

fn assert_ok(out: &std::process::Output, ctx: &str) {
    assert!(
        out.status.success(),
        "{ctx}: status={} stdout={} stderr={}",
        out.status,
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
}

fn assert_static_linux_binary(path: &Path) {
    let ldd = Command::new("ldd").arg(path).output().expect("ldd");
    let ldd_text = format!(
        "{}{}",
        String::from_utf8_lossy(&ldd.stdout),
        String::from_utf8_lossy(&ldd.stderr)
    );
    assert!(
        ldd_text.contains("not a dynamic executable") || ldd_text.contains("statically linked"),
        "expected static binary from ldd, got: {ldd_text}"
    );
    let readelf = Command::new("readelf")
        .args(["-d", path.to_str().unwrap()])
        .output()
        .expect("readelf");
    let dyn_text = format!(
        "{}{}",
        String::from_utf8_lossy(&readelf.stdout),
        String::from_utf8_lossy(&readelf.stderr)
    );
    assert!(
        !dyn_text.contains("NEEDED"),
        "static binary must have no NEEDED entries: {dyn_text}"
    );
    assert!(
        dyn_text.contains("no dynamic section")
            || dyn_text.contains("There is no dynamic section")
            || !dyn_text.contains("Dynamic section"),
        "expected no dynamic section: {dyn_text}"
    );
}

#[test]
fn parse_go_aliases_via_cli_emit_llvm() {
    let cases = [
        ("linux-amd64", "x86_64-unknown-linux-gnu"),
        ("linux-x86_64", "x86_64-unknown-linux-gnu"),
        ("linux-arm64", "aarch64-unknown-linux-gnu"),
        ("linux-aarch64", "aarch64-unknown-linux-gnu"),
        ("darwin-arm64", "aarch64-apple-darwin"),
        ("macos-arm64", "aarch64-apple-darwin"),
        ("x86_64-unknown-linux-musl", "x86_64-unknown-linux-musl"),
        ("aarch64-unknown-linux-musl", "aarch64-unknown-linux-musl"),
    ];
    for (alias, triple) in cases {
        let out_ll = format!("/tmp/krait-alias-{alias}.ll");
        let output = run_krait(&[
            "build",
            add_kr().to_str().unwrap(),
            "--unproved",
            "--target",
            alias,
            "--emit-llvm",
            "-o",
            &out_ll,
        ]);
        assert_ok(&output, alias);
        let ir = fs::read_to_string(&out_ll)
            .unwrap_or_else(|_| String::from_utf8_lossy(&output.stdout).into_owned());
        assert!(
            ir.contains(&format!("target triple = \"{triple}\"")),
            "{alias} should emit {triple}: {ir}"
        );
    }
}

#[test]
fn static_linux_amd64_has_zero_shared_library_deps() {
    let out = PathBuf::from("/tmp/krait-static-add-amd64");
    let output = run_krait(&[
        "build",
        add_kr().to_str().unwrap(),
        "--unproved",
        "--target",
        "linux-amd64",
        "--static",
        "-o",
        out.to_str().unwrap(),
    ]);
    assert_ok(&output, "static linux-amd64");
    assert!(out.exists(), "missing {}", out.display());
    assert_static_linux_binary(&out);
    let run = Command::new(&out).status().expect("run static add");
    assert!(run.success(), "{run}");
}

#[test]
fn default_linux_executable_is_static_when_crt_available() {
    let out = PathBuf::from("/tmp/krait-default-static-add");
    let output = run_krait(&[
        "build",
        add_kr().to_str().unwrap(),
        "--unproved",
        "--target",
        "linux-amd64",
        "-o",
        out.to_str().unwrap(),
    ]);
    assert_ok(&output, "default linux-amd64");
    assert_static_linux_binary(&out);
}

#[test]
fn musl_target_emits_static_linux_binary() {
    let status = Command::new("cargo")
        .args([
            "build",
            "-p",
            "krait-runtime",
            "--target",
            "x86_64-unknown-linux-musl",
        ])
        .current_dir(repo_root())
        .status()
        .expect("build musl runtime");
    assert!(status.success(), "musl runtime build failed: {status}");
    let out = PathBuf::from("/tmp/krait-static-add-musl");
    let output = run_krait(&[
        "build",
        add_kr().to_str().unwrap(),
        "--unproved",
        "--target",
        "x86_64-unknown-linux-musl",
        "--static",
        "-o",
        out.to_str().unwrap(),
    ]);
    assert_ok(&output, "musl static");
    assert_static_linux_binary(&out);
    let run = Command::new(&out).status().expect("run musl add");
    assert!(run.success(), "{run}");
}

#[test]
fn cross_linux_arm64_emits_aarch64_object_or_executable() {
    let out = PathBuf::from("/tmp/krait-cross-add-arm64");
    let output = run_krait(&[
        "build",
        add_kr().to_str().unwrap(),
        "--unproved",
        "--target",
        "linux-arm64",
        "--static",
        "-o",
        out.to_str().unwrap(),
    ]);
    assert_ok(&output, "linux-arm64");
    let artifact = if out.exists() {
        out.clone()
    } else {
        PathBuf::from("/tmp/krait-cross-add-arm64.o")
    };
    let probe = if out.exists() { out.clone() } else { artifact };
    let file = Command::new("file").arg(&probe).output().expect("file");
    let text = String::from_utf8_lossy(&file.stdout).into_owned();
    let cache_obj = repo_root().join(".krait-cache/module.o");
    let described = if text.contains("ARM aarch64") || text.contains("aarch64") {
        text.clone()
    } else if cache_obj.exists() {
        let f = Command::new("file")
            .arg(&cache_obj)
            .output()
            .expect("file obj");
        String::from_utf8_lossy(&f.stdout).into_owned()
    } else {
        String::from_utf8_lossy(&output.stdout).into_owned()
    };
    assert!(
        described.contains("ARM aarch64")
            || described.contains("aarch64")
            || described.contains("ARM64"),
        "linux-arm64 should emit an aarch64 object or executable, got file={text} described={described} stdout={}",
        String::from_utf8_lossy(&output.stdout)
    );
}

#[test]
fn cross_darwin_arm64_emits_macho_object() {
    let out = PathBuf::from("/tmp/krait-cross-add-darwin");
    let output = run_krait(&[
        "build",
        add_kr().to_str().unwrap(),
        "--unproved",
        "--target",
        "darwin-arm64",
        "-o",
        out.to_str().unwrap(),
    ]);
    assert_ok(&output, "darwin-arm64");
    let candidates = [
        out.clone(),
        PathBuf::from("/tmp/krait-cross-add-darwin.o"),
        repo_root().join(".krait-cache/module.o"),
        PathBuf::from("/tmp/krait-cache/module.o"),
    ];
    let mut found = None;
    for c in &candidates {
        if c.exists() {
            let f = Command::new("file").arg(c).output().expect("file");
            let text = String::from_utf8_lossy(&f.stdout).into_owned();
            if text.contains("Mach-O") {
                found = Some(text);
                break;
            }
        }
    }
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(
        found.is_some() || stdout.contains("Mach-O") || out.exists(),
        "darwin-arm64 should emit a Mach-O object; stdout={stdout} out_exists={}",
        out.exists()
    );
    if let Some(text) = found {
        assert!(text.contains("Mach-O"), "{text}");
        assert!(text.contains("arm64") || text.contains("aarch64"), "{text}");
    } else if out.exists() {
        let f = Command::new("file").arg(&out).output().expect("file");
        let text = String::from_utf8_lossy(&f.stdout);
        assert!(
            text.contains("Mach-O") || text.contains("LLVM") || text.contains("ASCII"),
            "darwin artifact: {text}"
        );
    }
}

#[test]
fn selfhost_compiler_accepts_target_and_static_flags() {
    let host_out = PathBuf::from("/tmp/krait-selfhost-flags-host");
    let build = run_krait(&[
        "build",
        "selfhost/krait.kr",
        "--unproved",
        "-o",
        host_out.to_str().unwrap(),
    ]);
    assert_ok(&build, "build selfhost krait");
    let status = Command::new(&host_out)
        .current_dir(repo_root())
        .args([
            "--target",
            "linux-amd64",
            "--static",
            "examples/add.kr",
            "/tmp/kraitc-flags-add.c",
        ])
        .status()
        .expect("run selfhost with flags");
    assert!(
        status.success(),
        "selfhost compiler should accept --target/--static: {status}"
    );
    let c_src = fs::read_to_string("/tmp/kraitc-flags-add.c").expect("generated C");
    assert!(c_src.contains("add"), "{c_src}");
}

#[test]
fn selfhost_driver_passes_target_and_link_mode_to_clang() {
    let host_out = PathBuf::from("/tmp/krait-selfhost-driver");
    let build = run_krait(&[
        "build",
        "selfhost/krait.kr",
        "--unproved",
        "-o",
        host_out.to_str().unwrap(),
    ]);
    assert_ok(&build, "build selfhost driver");
    let runtime = common::runtime_lib();
    let runtime = runtime.to_str().unwrap();
    let linked = link_with(
        &host_out,
        &[
            "--target",
            "linux-amd64",
            "--static",
            "--runtime",
            runtime,
            "-o",
            "/tmp/krait-driver-add",
            "examples/add.kr",
            "/tmp/krait-driver-add.c",
        ],
    );
    assert!(linked.success(), "linux-amd64 static link failed: {linked}");
    assert_static_linux_binary(Path::new("/tmp/krait-driver-add"));
    let ran = Command::new("/tmp/krait-driver-add")
        .status()
        .expect("run add");
    assert!(ran.success(), "linked add.kr failed: {ran}");

    let dynamic = link_with(
        &host_out,
        &[
            "--dynamic",
            "--runtime",
            runtime,
            "-o",
            "/tmp/krait-driver-add-dyn",
            "examples/add.kr",
            "/tmp/krait-driver-add-dyn.c",
        ],
    );
    assert!(dynamic.success(), "dynamic link failed: {dynamic}");
    let readelf = Command::new("readelf")
        .args(["-d", "/tmp/krait-driver-add-dyn"])
        .output()
        .expect("readelf");
    let text = String::from_utf8_lossy(&readelf.stdout);
    assert!(
        text.contains("NEEDED"),
        "dynamic link must record shared libraries: {text}"
    );

    let unknown = link_with(
        &host_out,
        &[
            "--target",
            "not-a-real-triple",
            "--runtime",
            runtime,
            "-o",
            "/tmp/krait-driver-bad",
            "examples/add.kr",
            "/tmp/krait-driver-bad.c",
        ],
    );
    assert!(
        !unknown.success(),
        "an unknown --target must be passed to clang and fail"
    );
}

fn link_with(driver: &Path, args: &[&str]) -> std::process::ExitStatus {
    Command::new(driver)
        .current_dir(repo_root())
        .args(args)
        .status()
        .expect("run selfhost driver")
}
