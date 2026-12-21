use std::path::{Path, PathBuf};
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver() -> PathBuf {
    let out = PathBuf::from("/tmp/krait-selfhost-array-ref-cc");
    let built = Command::new(host())
        .current_dir(repo_root())
        .args([
            "build",
            "selfhost/krait.kr",
            "--unproved",
            "--static",
            "-o",
            out.to_str().unwrap(),
        ])
        .output()
        .expect("build selfhost compiler");
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    out
}

fn krait(driver: &Path, args: &[&str]) -> std::process::Output {
    Command::new(driver)
        .current_dir(repo_root())
        .args(args)
        .output()
        .expect("run selfhost compiler")
}

fn write_src(path: &str, src: &str) {
    std::fs::write(path, src).unwrap();
}

fn build_emit_run(
    driver: &Path,
    src: &str,
    c_path: &str,
    bin: &str,
    extra: &[&str],
    needles: &[&str],
) {
    let mut args = vec!["build", src, "--static", "--emit-c", c_path, "-o", bin];
    args.extend_from_slice(extra);
    let built = krait(driver, &args);
    assert!(
        built.status.success(),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&built.stdout),
        String::from_utf8_lossy(&built.stderr)
    );
    let csrc = std::fs::read_to_string(c_path).unwrap();
    for needle in needles {
        assert!(csrc.contains(needle), "{needle}\n{csrc}");
    }
    let ran = Command::new(bin).status().expect("run built program");
    assert!(ran.success(), "{ran}");
}

#[test]
fn selfhost_materializes_array_literal_refs() {
    let driver = build_driver();

    write_src(
        "/tmp/krait-array-ref-lit.kr",
        "fn first(xs: &[i32; 1]) -> i32 { xs[0] }\nfn main() -> i32 {\n    let xs: &[i32; 1] = &[4];\n    if first(&[4]) == 4 && first(&([4])) == 4 && xs[0] == 4 && (&[4])[0] == 4 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-ref-lit.kr",
        "/tmp/krait-array-ref-lit.c",
        "/tmp/krait-array-ref-lit-bin",
        &[],
        &["&(Ka_1_1){{4}}.e"],
    );

    write_src(
        "/tmp/krait-array-ref-buf.kr",
        "fn first_len(xs: &[Buf; 1]) -> i32 { buf_len(&xs[0]) as i32 }\nfn main() -> i32 { if first_len(&[buf_new()]) == 0 { 0 } else { 1 } }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-ref-buf.kr",
        "/tmp/krait-array-ref-buf.c",
        "/tmp/krait-array-ref-buf-bin",
        &[],
        &["&(Ka_"],
    );

    write_src(
        "/tmp/krait-array-ref-mut.kr",
        "fn bump(xs: &mut [i32; 1]) -> i32 { xs[0] = 9; xs[0] }\nfn main() -> i32 { if bump(&mut [4]) == 9 { 0 } else { 1 } }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-ref-mut.kr",
        "/tmp/krait-array-ref-mut.c",
        "/tmp/krait-array-ref-mut-bin",
        &[],
        &["&(Ka_1_1){{4}}.e"],
    );

    write_src(
        "/tmp/krait-array-ref-tmp.kr",
        "fn pair() -> [i32; 1] { [4] }\nfn first(xs: &[i32; 1]) -> i32 { xs[0] }\nfn main() -> i32 {\n    if first(&pair()) == 4 && first(&(if true { [4] } else { [5] })) == 4 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-ref-tmp.kr",
        "/tmp/krait-array-ref-tmp.c",
        "/tmp/krait-array-ref-tmp-bin",
        &[],
        &["&((Ka_1_1[]){pair()})[0].e"],
    );

    write_src(
        "/tmp/krait-array-ref-place.kr",
        "fn first(xs: &[i32; 2]) -> i32 { xs[1] }\nfn bump(xs: &mut [i32; 2]) { xs[0] = 9; }\nfn main() -> i32 {\n    let mut named: [i32; 2] = [1, 2];\n    let mut xss: [[i32; 2]; 1] = [[3, 4]];\n    named[0] = 7;\n    bump(&mut xss[0]);\n    if first(&named) == 2 && first(&xss[0]) == 4 && named[0] == 7 && xss[0][0] == 9 { 0 } else { 1 }\n}\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-ref-place.kr",
        "/tmp/krait-array-ref-place.c",
        "/tmp/krait-array-ref-place-bin",
        &[],
        &["first(&named.e)", "first(&xss.e[0].e)", "bump(&xss.e[0].e)"],
    );

    write_src(
        "/tmp/krait-array-ref-cg.kr",
        "fn first<const N: usize>(xs: &[i32; N]) -> i32 { xs[0] }\nfn main() -> i32 { if first(&[4]) == 4 { 0 } else { 1 } }\n",
    );
    build_emit_run(
        &driver,
        "/tmp/krait-array-ref-cg.kr",
        "/tmp/krait-array-ref-cg.c",
        "/tmp/krait-array-ref-cg-bin",
        &["--unproved"],
        &["&(Ka_1_1){{4}}.e"],
    );
}
