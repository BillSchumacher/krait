use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn host() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_krait"))
}

fn build_driver(name: &str) -> PathBuf {
    let out = PathBuf::from(format!("/tmp/krait-selfhost-bounds-{name}"));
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

fn krait(driver: &PathBuf, args: &[&str]) -> std::process::Output {
    Command::new(driver)
        .current_dir(repo_root())
        .args(args)
        .output()
        .expect("run selfhost compiler")
}

fn read_c(path: &str) -> String {
    std::fs::read_to_string(path).unwrap_or_else(|err| panic!("read {path}: {err}"))
}

#[test]
fn selfhost_rejects_unproved_indexes_and_keeps_proved_ones() {
    let driver = build_driver("proved");

    let rejected = krait(&driver, &["check", "examples/failing_bounds.kr"]);
    assert_eq!(rejected.status.code(), Some(1));
    let err = String::from_utf8_lossy(&rejected.stderr);
    assert!(err.contains("K0301"), "{err}");
    assert!(err.contains("index is not proved to be in range"), "{err}");

    let built = krait(
        &driver,
        &[
            "build",
            "examples/failing_bounds.kr",
            "--static",
            "-o",
            "/tmp/krait-bounds-failing",
        ],
    );
    assert_eq!(built.status.code(), Some(1));
    let build_err = String::from_utf8_lossy(&built.stderr);
    assert!(build_err.contains("K0301"), "{build_err}");

    for src in [
        "examples/array.kr",
        "examples/at.kr",
        "examples/dot_bf16.kr",
        "examples/matmul_bf16.kr",
    ] {
        let checked = krait(&driver, &["check", src]);
        assert!(
            checked.status.success(),
            "{src} stdout={} stderr={}",
            String::from_utf8_lossy(&checked.stdout),
            String::from_utf8_lossy(&checked.stderr)
        );
    }

    let proved = krait(
        &driver,
        &[
            "build",
            "examples/at.kr",
            "--emit-c",
            "/tmp/krait-bounds-at-proved.c",
        ],
    );
    assert!(
        proved.status.success(),
        "{}",
        String::from_utf8_lossy(&proved.stderr)
    );
    let proved_c = read_c("/tmp/krait-bounds-at-proved.c");
    assert!(!proved_c.contains("krait_panic_bounds"), "{proved_c}");

    let unproved = krait(
        &driver,
        &[
            "build",
            "examples/at.kr",
            "--unproved",
            "--emit-c",
            "/tmp/krait-bounds-at-checked.c",
        ],
    );
    assert!(
        unproved.status.success(),
        "{}",
        String::from_utf8_lossy(&unproved.stderr)
    );
    let checked_c = read_c("/tmp/krait-bounds-at-checked.c");
    assert!(checked_c.contains("krait_panic_bounds"), "{checked_c}");

    let kept = krait(
        &driver,
        &[
            "build",
            "examples/failing_bounds.kr",
            "--unproved",
            "--static",
            "-o",
            "/tmp/krait-bounds-failing-unproved",
        ],
    );
    assert!(
        kept.status.success(),
        "{}",
        String::from_utf8_lossy(&kept.stderr)
    );
    let ran = Command::new("/tmp/krait-bounds-failing-unproved")
        .status()
        .expect("run unproved failing_bounds");
    assert_eq!(ran.code(), Some(2));

    let oob = PathBuf::from("/tmp/krait-bounds-oob.kr");
    std::fs::write(
        &oob,
        "fn main() -> i32 {\n    let xs: [i32; 4] = [10, 20, 30, 40];\n    xs[4]\n}\n",
    )
    .unwrap();
    let constant = krait(&driver, &["check", oob.to_str().unwrap()]);
    assert!(!constant.status.success(), "constant index 4 must be rejected");
    let oob_err = String::from_utf8_lossy(&constant.stderr);
    assert!(oob_err.contains("K0301"), "{oob_err}");
    assert!(oob_err.contains("4 < 4"), "{oob_err}");
}

#[test]
fn selfhost_index_assign_keeps_the_index_bound() {
    let driver = build_driver("assign");
    std::fs::write(
        "/tmp/krait-index-assign.kr",
        "fn n(xs: &mut [i32; 4], i: usize) -> i32 requires { i < 4 } { xs[i] = 9; xs[i] }\nfn g<const N: usize>(xs: &mut [i32; N], i: usize) -> i32 requires { i < N } { xs[i] = 8; xs[i] }\nfn main() -> i32 {\n    let mut a: [i32; 4] = [1, 2, 3, 4];\n    let mut b: [i32; 2] = [1, 2];\n    if n(&mut a, 1) == 9 && a[1] == 9 && g(&mut b, 0) == 8 && b[0] == 8 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let checked = krait(&driver, &["check", "/tmp/krait-index-assign.kr"]);
    assert!(
        checked.status.success(),
        "{}",
        String::from_utf8_lossy(&checked.stderr)
    );
    let built = krait(
        &driver,
        &[
            "build",
            "/tmp/krait-index-assign.kr",
            "--static",
            "-o",
            "/tmp/krait-index-assign-bin",
        ],
    );
    assert!(
        built.status.success(),
        "{}",
        String::from_utf8_lossy(&built.stderr)
    );
    let ran = Command::new("/tmp/krait-index-assign-bin")
        .status()
        .expect("run index assign");
    assert!(ran.success(), "{ran}");

    std::fs::write(
        "/tmp/krait-index-oob5.kr",
        "fn main() -> i32 { let xs: [i32; 4] = [1, 2, 3, 4]; xs[5] }\n",
    )
    .unwrap();
    let oob = krait(&driver, &["check", "/tmp/krait-index-oob5.kr"]);
    let err = String::from_utf8_lossy(&oob.stderr);
    assert!(!oob.status.success(), "{err}");
    assert!(err.contains("K0301"), "{err}");
    assert!(err.contains("5 < 4"), "{err}");
}

#[test]
fn selfhost_repeated_contracts_keep_the_tighter_bound() {
    let driver = build_driver("contracts");
    std::fs::write(
        "/tmp/krait-contracts.kr",
        "fn two(xs: &[i32; 4], i: usize, j: usize) -> i32 requires { i < 4 } requires { j < 4 } { xs[j] }\nfn swapped(xs: &[i32; 4], i: usize) -> i32 ensures { true } requires { i < 4 } { xs[i] }\nfn tight(xs: &[i32; 4], i: usize) -> i32 requires { i < 5 && i < 4 } { xs[i] }\nfn again(xs: &[i32; 4], i: usize) -> i32 requires { i < 8 } requires { i < 4 } { xs[i] }\nfn wrapped(xs: &[i32; 4], i: usize) -> i32 requires { forall k in 0..1 { i < 8 && i < 4 } } { xs[i] }\nfn main() -> i32 {\n    let a: [i32; 4] = [9, 8, 7, 6];\n    if two(&a, 0, 2) == 7 && swapped(&a, 1) == 8 && tight(&a, 1) == 8 && again(&a, 3) == 6 && wrapped(&a, 0) == 9 { 0 } else { 1 }\n}\n",
    )
    .unwrap();
    let checked = krait(&driver, &["check", "/tmp/krait-contracts.kr"]);
    assert!(
        checked.status.success(),
        "{}",
        String::from_utf8_lossy(&checked.stderr)
    );
    let built = krait(
        &driver,
        &[
            "build",
            "/tmp/krait-contracts.kr",
            "--static",
            "-o",
            "/tmp/krait-contracts-bin",
        ],
    );
    assert!(
        built.status.success(),
        "{}",
        String::from_utf8_lossy(&built.stderr)
    );
    let ran = Command::new("/tmp/krait-contracts-bin")
        .status()
        .expect("run contracts");
    assert!(ran.success(), "{ran}");

    std::fs::write(
        "/tmp/krait-contracts-or.kr",
        "fn n(xs: &[i32; 4], i: usize) -> i32 requires { i < 4 || i < 1 } { xs[i] }\nfn main() -> i32 { let a: [i32; 4] = [1, 2, 3, 4]; n(&a, 0) }\n",
    )
    .unwrap();
    let orr = krait(&driver, &["check", "/tmp/krait-contracts-or.kr"]);
    let err = String::from_utf8_lossy(&orr.stderr);
    assert!(!orr.status.success(), "{err}");
    assert!(err.contains("K0301"), "{err}");

    std::fs::write(
        "/tmp/krait-contracts-ens.kr",
        "fn n(x: i32) -> i32 ensures { x < 9 } ensures { x < 8 } { 0 }\nfn main() -> i32 { n(1) }\n",
    )
    .unwrap();
    let ens = krait(&driver, &["check", "/tmp/krait-contracts-ens.kr"]);
    assert!(
        ens.status.success(),
        "{}",
        String::from_utf8_lossy(&ens.stderr)
    );
}
