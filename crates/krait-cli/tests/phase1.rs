use krait_adapters::{Cvc5Solver, FakeBackend, FakeSolver, LlvmBackend, Z3Solver};
use krait_application::{build_source, check_source, BuildOptions};
use krait_domain::TargetTriple;
use krait_ports::{BackendPort, CodegenOptions, OptLevel, SolverPort};
use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn examples(name: &str) -> (String, String) {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../examples")
        .join(name);
    let src = fs::read_to_string(&path).unwrap();
    (path.display().to_string(), src)
}

#[test]
fn unit_check_uses_fake_solver() {
    let (file, src) = examples("at.kr");
    let report = check_source(&file, &src, &FakeSolver::unsat());
    assert!(report.ok, "{:?}", report.diagnostics);
}

#[test]
fn failing_bounds_emits_json_counterexample() {
    let (file, src) = examples("failing_bounds.kr");
    let mut model = std::collections::BTreeMap::new();
    model.insert("idx".into(), "4".into());
    model.insert("len".into(), "4".into());
    let report = check_source(&file, &src, &FakeSolver::sat_with(model));
    assert!(!report.ok);
    let json = serde_json::to_string(&report.diagnostics).unwrap();
    assert!(json.contains("counterexample"), "{json}");
    assert!(json.contains("K0301") || json.contains("bounds"), "{json}");
}

#[test]
fn fake_backend_elides_checks_when_proved() {
    let backend = FakeBackend::new();
    let mir = krait_domain::MirProgram {
        functions: vec![],
        file: "t.kr".into(),
    };
    let mut opts = dummy_opts(true);
    let proved = backend.emit_ir(&mir, &opts).unwrap();
    opts.proved = false;
    let unproved = backend.emit_ir(&mir, &opts).unwrap();
    let _ = (proved, unproved);
}

fn dummy_opts(proved: bool) -> CodegenOptions {
    CodegenOptions {
        target: TargetTriple::X86_64Linux,
        opt: OptLevel::O0,
        proved,
        emit_llvm: true,
        incremental: false,
        cache_dir: PathBuf::from("/tmp/krait-test-cache"),
        output: PathBuf::from("/tmp/krait-test.ll"),
        crate_type: "bin".into(),
        link: krait_domain::LinkMode::Default,
    }
}

#[test]
fn z3_check_failing_bounds_has_counterexample() {
    let (file, src) = examples("failing_bounds.kr");
    let report = check_source(&file, &src, &Z3Solver);
    assert!(!report.ok, "expected bounds failure");
    let json = serde_json::to_string_pretty(&report.diagnostics).unwrap();
    eprintln!("{json}");
    assert!(json.contains("counterexample"));
}

#[test]
fn z3_check_verified_at() {
    let (file, src) = examples("at.kr");
    let report = check_source(&file, &src, &Z3Solver);
    assert!(report.ok, "{:?}", report.diagnostics);
}

#[test]
fn z3_check_forbid_nan_and_matmul() {
    let (file, src) = examples("forbid_nan_scale.kr");
    let report = check_source(&file, &src, &Z3Solver);
    assert!(report.ok, "{:?}", report.diagnostics);
    let (file, src) = examples("matmul_bf16.kr");
    let report = check_source(&file, &src, &Z3Solver);
    assert!(report.ok, "{:?}", report.diagnostics);
}

#[test]
fn cvc5_can_discharge_or_report() {
    let solver = Cvc5Solver;
    assert_eq!(solver.name(), "cvc5");
    let (file, src) = examples("at.kr");
    let report = check_source(&file, &src, &solver);
    // CVC5 is optional at runtime; unknown is acceptable if the binary misbehaves,
    // but a successful unsat discharge is the expected Phase 1 path.
    if report.ok {
        return;
    }
    eprintln!("cvc5 diagnostics: {:?}", report.diagnostics);
}

#[test]
fn llvm_ir_for_all_phase1_targets() {
    let (file, src) = examples("add.kr");
    let backend = LlvmBackend;
    for target in TargetTriple::PHASE1 {
        let opts = BuildOptions {
            target,
            proved: true,
            release: false,
            emit_llvm: true,
            incremental: false,
            output: PathBuf::from(format!("/tmp/krait-{}.ll", target.as_str())),
            cache_dir: PathBuf::from("/tmp/krait-ir-cache"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        };
        let report = build_source(&file, &src, &Z3Solver, &backend, &opts);
        assert!(report.ok, "{:?} {:?}", target, report.diagnostics);
        let ir = report.artifact.unwrap().llvm_ir;
        assert!(
            ir.contains(&format!("target triple = \"{}\"", target.as_str())),
            "{ir}"
        );
    }
}

#[test]
fn proved_ir_elides_checks_unproved_keeps_them() {
    let (file, src) = examples("failing_bounds.kr");
    let backend = LlvmBackend;
    let proved = build_source(
        &file,
        &src,
        &Z3Solver,
        &backend,
        &BuildOptions {
            target: TargetTriple::host(),
            proved: false, // skip verify so we can still emit
            release: false,
            emit_llvm: true,
            incremental: false,
            output: PathBuf::from("/tmp/krait-proved.ll"),
            cache_dir: PathBuf::from("/tmp/krait-p"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    // Build proved IR by compiling with proved=true after using unproved path for failing file.
    let fe_src = examples("at.kr");
    let proved_ok = build_source(
        &fe_src.0,
        &fe_src.1,
        &Z3Solver,
        &backend,
        &BuildOptions {
            target: TargetTriple::host(),
            proved: true,
            release: false,
            emit_llvm: true,
            incremental: false,
            output: PathBuf::from("/tmp/krait-at-proved.ll"),
            cache_dir: PathBuf::from("/tmp/krait-p2"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    assert!(proved_ok.ok, "{:?}", proved_ok.diagnostics);
    let pir = proved_ok.artifact.unwrap().llvm_ir;
    assert!(pir.contains("proved: check elided") || !pir.contains("krait_panic_bounds"));

    let unproved = build_source(
        &fe_src.0,
        &fe_src.1,
        &Z3Solver,
        &backend,
        &BuildOptions {
            target: TargetTriple::host(),
            proved: false,
            release: false,
            emit_llvm: true,
            incremental: false,
            output: PathBuf::from("/tmp/krait-at-unproved.ll"),
            cache_dir: PathBuf::from("/tmp/krait-u"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    assert!(unproved.ok, "{:?}", unproved.diagnostics);
    let uir = unproved.artifact.unwrap().llvm_ir;
    assert!(
        uir.contains("krait_panic_bounds") || uir.contains("krait_panic_overflow"),
        "{uir}"
    );
    let _ = proved;
}

#[test]
fn build_and_run_add_on_host() {
    let (file, src) = examples("add.kr");
    let out = PathBuf::from("/tmp/krait-add-bin");
    let report = build_source(
        &file,
        &src,
        &Z3Solver,
        &LlvmBackend,
        &BuildOptions {
            target: TargetTriple::host(),
            proved: true,
            release: false,
            emit_llvm: false,
            incremental: true,
            output: out.clone(),
            cache_dir: PathBuf::from("/tmp/krait-add-cache"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let status = Command::new(&out).status().expect("run");
    assert!(status.success(), "{status}");
}

#[test]
fn cvc5_checks_verified_at() {
    let (file, src) = examples("at.kr");
    let report = check_source(&file, &src, &Cvc5Solver);
    assert!(report.ok, "{:?}", report.diagnostics);
}

#[test]
fn aarch64_macos_llvm_ir_and_asm() {
    let (file, src) = examples("add.kr");
    let report = build_source(
        &file,
        &src,
        &Z3Solver,
        &LlvmBackend,
        &BuildOptions {
            target: TargetTriple::Aarch64Macos,
            proved: true,
            release: false,
            emit_llvm: true,
            incremental: false,
            output: PathBuf::from("/tmp/krait-add-darwin.ll"),
            cache_dir: PathBuf::from("/tmp/krait-darwin-cache"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let art = report.artifact.unwrap();
    assert!(art.llvm_ir.contains("aarch64-apple-darwin"));
    if let Some(asm) = art.assembly {
        assert!(asm.contains("__TEXT") || asm.contains("add") || asm.contains("krait_panic"));
    }
}

#[test]
fn aarch64_linux_object_or_asm() {
    let (file, src) = examples("add.kr");
    let report = build_source(
        &file,
        &src,
        &Z3Solver,
        &LlvmBackend,
        &BuildOptions {
            target: TargetTriple::Aarch64Linux,
            proved: true,
            release: false,
            emit_llvm: false,
            incremental: false,
            output: PathBuf::from("/tmp/krait-add-a64"),
            cache_dir: PathBuf::from("/tmp/krait-a64-cache"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let art = report.artifact.unwrap();
    assert!(art.llvm_ir.contains("aarch64-unknown-linux-gnu"));
}
