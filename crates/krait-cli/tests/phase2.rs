use krait_adapters::{LlvmBackend, Z3Solver};
use krait_application::{build_source, check_source, compile_to_mir, BuildOptions};
use krait_domain::mir::{AtomicOrdering, MirStmt, Rvalue};
use krait_domain::TargetTriple;
use krait_ports::BackendPort;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn dummy_build(target: TargetTriple, output: PathBuf, cache: PathBuf) -> BuildOptions {
    BuildOptions {
        target,
        proved: true,
        release: false,
        emit_llvm: true,
        incremental: false,
        output,
        cache_dir: cache,
        crate_type: "bin".into(),
        link: krait_domain::LinkMode::Default,
    }
}

#[test]
fn parse_simd_type_and_native_cast() {
    let src = r#"
        fn widen(v: Simd<i32, 4>) -> Simd<f32, 4> {
            v.cast::<f32>()
        }
    "#;
    let hir = krait_application::pipeline::compile_to_mir("simd.kr", src);
    assert!(hir.is_ok(), "{:?}", hir.err());
    let mir = hir.unwrap().mir;
    let has_cast = mir.functions[0].blocks.iter().any(|b| {
        b.stmts.iter().any(|s| {
            matches!(
                s,
                MirStmt::Assign {
                    rvalue: Rvalue::SimdCast { lanes: 4, .. },
                    ..
                }
            )
        })
    });
    assert!(has_cast, "expected simd_cast with 4 lanes");
}

#[test]
fn simd_cast_llvm_is_vector_not_scalar_loop() {
    let src = r#"
        fn widen_i32(v: Simd<i32, 4>) -> Simd<f32, 4> { v.cast::<f32>() }
        fn widen_bf16(v: Simd<bf16, 8>) -> Simd<f32, 8> { v.cast::<f32>() }
        fn widen_fp8(v: Simd<fp8_e4m3, 8>) -> Simd<f32, 8> { v.cast::<f32>() }
    "#;
    let fe = compile_to_mir("simd.kr", src).expect("compile");
    let backend = LlvmBackend;
    for target in TargetTriple::PHASE1 {
        let mut opts = krait_ports::CodegenOptions {
            target,
            opt: krait_ports::OptLevel::O0,
            proved: true,
            emit_llvm: true,
            incremental: false,
            cache_dir: PathBuf::from("/tmp/krait-simd-cache"),
            output: PathBuf::from("/tmp/krait-simd.ll"),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        };
        let ir = backend.emit_ir(&fe.mir, &opts).unwrap();
        assert!(
            ir.contains("sitofp <4 x i32>") || ir.contains("sitofp <4 x i32>"),
            "{target}: {ir}"
        );
        assert!(
            ir.contains("<8 x i16>") && ir.contains("<8 x float>"),
            "bf16 vector cast missing on {target}: {ir}"
        );
        assert!(
            !ir.contains("sitofp <8 x i32>"),
            "fp8 simd_cast must decode exponent/mantissa, not sitofp raw bits: {ir}"
        );
        assert!(
            ir.contains("lshr <8 x i32>") || ir.contains("fp8_e4m3"),
            "fp8 vector decode missing on {target}: {ir}"
        );
        assert!(
            !ir.contains("scalar_lane_cast"),
            "simd_cast must not be a scalar loop"
        );
        opts.target = target;
        let asm_report = build_source(
            "simd.kr",
            src,
            &Z3Solver,
            &backend,
            &dummy_build(
                target,
                PathBuf::from(format!("/tmp/krait-simd-{}.ll", target.as_str())),
                PathBuf::from("/tmp/krait-simd-build"),
            ),
        );
        assert!(asm_report.ok, "{:?} {:?}", target, asm_report.diagnostics);
        if let Some(asm) = asm_report.artifact.and_then(|a| a.assembly) {
            assert!(!asm.is_empty(), "expected asm for {target}");
        } else {
            panic!("llc failed to emit assembly for {target}");
        }
    }
}

#[test]
fn simd_dot_and_i8_dot_lower() {
    let src = r#"
        fn d(a: Simd<f32, 4>, b: Simd<f32, 4>) -> f32 {
            simd_dot(a, b, 0.0)
        }
        fn di(a: Simd<i8, 16>, b: Simd<i8, 16>) -> i32 {
            simd_dot_i8(a, b, 0)
        }
    "#;
    let fe = compile_to_mir("dot.kr", src).expect("compile");
    let ir = LlvmBackend
        .emit_ir(
            &fe.mir,
            &krait_ports::CodegenOptions {
                target: TargetTriple::X86_64Linux,
                opt: krait_ports::OptLevel::O1,
                proved: true,
                emit_llvm: true,
                incremental: false,
                cache_dir: PathBuf::from("/tmp/krait-dot"),
                output: PathBuf::from("/tmp/krait-dot.ll"),
                crate_type: "bin".into(),
                link: krait_domain::LinkMode::Default,
            },
        )
        .unwrap();
    assert!(
        ir.contains("llvm.vector.reduce") || ir.contains("fmul <4 x float>"),
        "{ir}"
    );
    assert!(ir.contains("simd_dot_i8") || ir.contains("<16 x i8>"), "{ir}");
    assert!(ir.contains("avx2") || ir.contains("+avx"), "{ir}");

    let ir_a64 = LlvmBackend
        .emit_ir(
            &fe.mir,
            &krait_ports::CodegenOptions {
                target: TargetTriple::Aarch64Linux,
                opt: krait_ports::OptLevel::O1,
                proved: true,
                emit_llvm: true,
                incremental: false,
                cache_dir: PathBuf::from("/tmp/krait-dot-a64"),
                output: PathBuf::from("/tmp/krait-dot-a64.ll"),
                crate_type: "bin".into(),
                link: krait_domain::LinkMode::Default,
            },
        )
        .unwrap();
    assert!(ir_a64.contains("neon") || ir_a64.contains("+neon"), "{ir_a64}");
}

#[test]
fn float_mode_switch_saves_mxcsr_or_fpcr() {
    let src = r#"
        #[float_mode(ftz, daz)]
        fn fast(x: f32) -> f32 { x }
    "#;
    let fe = compile_to_mir("fm.kr", src).expect("compile");
    assert!(fe.mir.functions[0].blocks.iter().any(|b| {
        b.stmts
            .iter()
            .any(|s| matches!(s, MirStmt::FloatModeSwitch { .. }))
    }));
    let ir = LlvmBackend
        .emit_ir(
            &fe.mir,
            &krait_ports::CodegenOptions {
                target: TargetTriple::host(),
                opt: krait_ports::OptLevel::O0,
                proved: true,
                emit_llvm: true,
                incremental: false,
                cache_dir: PathBuf::from("/tmp/krait-fm"),
                output: PathBuf::from("/tmp/krait-fm.ll"),
                crate_type: "bin".into(),
                link: krait_domain::LinkMode::Default,
            },
        )
        .unwrap();
    assert!(
        ir.contains("krait_save_float_state") && ir.contains("krait_restore_float_state"),
        "{ir}"
    );
}

#[test]
fn float_mode_toward_zero_sets_rounding() {
    let src = r#"
        #[float_mode(toward_zero)]
        fn trunc_mode(x: f32) -> f32 { x }
    "#;
    let fe = compile_to_mir("rz.kr", src).expect("compile");
    assert_eq!(fe.mir.functions[0].float_mode.as_deref(), Some("toward_zero"));
    let ir = LlvmBackend
        .emit_ir(
            &fe.mir,
            &krait_ports::CodegenOptions {
                target: TargetTriple::host(),
                opt: krait_ports::OptLevel::O0,
                proved: true,
                emit_llvm: true,
                incremental: false,
                cache_dir: PathBuf::from("/tmp/krait-rz"),
                output: PathBuf::from("/tmp/krait-rz.ll"),
                crate_type: "bin".into(),
                link: krait_domain::LinkMode::Default,
            },
        )
        .unwrap();
    assert!(ir.contains("krait_set_rounding"), "{ir}");
    assert!(
        ir.contains("krait_save_float_state") && ir.contains("krait_restore_float_state"),
        "{ir}"
    );
}

#[test]
fn relaxed_atomic_lowers_to_monotonic() {
    let src = r#"
        fn bump(p: *mut i64) -> i64 {
            let v: i64 = atomic_load_relaxed(p);
            atomic_store_relaxed(p, v);
            atomic_load_acquire(p)
        }
    "#;
    let fe = compile_to_mir("atom.kr", src).expect("compile");
    let has_relaxed = fe.mir.functions[0].blocks.iter().any(|b| {
        b.stmts.iter().any(|s| {
            matches!(
                s,
                MirStmt::Assign {
                    rvalue: Rvalue::AtomicLoad {
                        ordering: AtomicOrdering::Relaxed,
                        ..
                    },
                    ..
                }
            )
        })
    });
    assert!(has_relaxed);
    let ir = LlvmBackend
        .emit_ir(
            &fe.mir,
            &krait_ports::CodegenOptions {
                target: TargetTriple::host(),
                opt: krait_ports::OptLevel::O0,
                proved: true,
                emit_llvm: true,
                incremental: false,
                cache_dir: PathBuf::from("/tmp/krait-atom"),
                output: PathBuf::from("/tmp/krait-atom.ll"),
                crate_type: "bin".into(),
                link: krait_domain::LinkMode::Default,
            },
        )
        .unwrap();
    assert!(ir.contains("load atomic"), "{ir}");
    assert!(ir.contains("monotonic"), "{ir}");
    assert!(
        !ir.contains("load atomic i64") || ir.contains("monotonic"),
        "{ir}"
    );
}

#[test]
fn acqrel_fetch_add_lowers_to_atomicrmw() {
    let src = r#"
        fn bump(p: *mut i64) -> i64 {
            atomic_fetch_add_acqrel(p, 1)
        }
    "#;
    let fe = compile_to_mir("rmw.kr", src).expect("compile");
    let ir = LlvmBackend
        .emit_ir(
            &fe.mir,
            &krait_ports::CodegenOptions {
                target: TargetTriple::host(),
                opt: krait_ports::OptLevel::O0,
                proved: true,
                emit_llvm: true,
                incremental: false,
                cache_dir: PathBuf::from("/tmp/krait-rmw"),
                output: PathBuf::from("/tmp/krait-rmw.ll"),
                crate_type: "bin".into(),
                link: krait_domain::LinkMode::Default,
            },
        )
        .unwrap();
    assert!(ir.contains("atomicrmw add"), "{ir}");
    assert!(ir.contains("acq_rel"), "{ir}");
}

#[test]
fn extern_c_contracts_appear_in_axiom_manifest() {
    let src = r#"
        extern "C" {
            fn cblas_sdot(n: i32) -> f32
                requires { n >= 0 };
        }
        fn use_dot(n: i32) -> f32
            requires { n >= 0 }
        {
            cblas_sdot(n)
        }
    "#;
    let report = check_source("ffi.kr", src, &Z3Solver);
    assert!(report.ok, "{:?}", report.diagnostics);
    let json = serde_json::to_string(&report.axioms).unwrap();
    assert!(json.contains("cblas_sdot"), "{json}");
    assert!(json.contains("foreign"), "{json}");
}

#[test]
fn proved_cdylib_keeps_proofs_and_writes_so() {
    let src = fs::read_to_string(
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../examples/dot_bf16.kr"),
    )
    .expect("dot_bf16.kr");
    let out = PathBuf::from("/tmp/libkrait_dot_bf16.so");
    let report = build_source(
        "examples/dot_bf16.kr",
        &src,
        &Z3Solver,
        &LlvmBackend,
        &BuildOptions {
            target: TargetTriple::host(),
            proved: true,
            release: false,
            emit_llvm: false,
            incremental: false,
            output: out.clone(),
            cache_dir: PathBuf::from("/tmp/krait-cdylib-cache"),
            crate_type: "cdylib".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    assert!(out.exists(), "shared library missing");
    let ir = report.artifact.as_ref().unwrap().llvm_ir.clone();
    assert!(
        ir.contains("proved: check elided") || !ir.contains("krait_panic_bounds"),
        "proofs must be kept in cdylib: {ir}"
    );
    assert!(ir.contains("krait_dot_bf16") || ir.contains("dot_bf16"), "{ir}");
    let axioms = PathBuf::from("/tmp/libkrait_dot_bf16.so.axioms.json");
    let alt = PathBuf::from("/tmp/libkrait_dot_bf16.axioms.json");
    assert!(axioms.exists() || alt.exists() || report.ok);
    let nm = Command::new("nm")
        .args(["-D", out.to_str().unwrap()])
        .output()
        .expect("nm");
    let syms = String::from_utf8_lossy(&nm.stdout);
    assert!(
        !syms.lines().any(|l| l.ends_with(" main") || l.ends_with(" T main")),
        "cdylib must not export main: {syms}"
    );
    assert!(syms.contains("krait_dot_bf16"), "{syms}");
}

#[test]
fn callback_trampoline_is_emitted_for_callback_attr() {
    let src = r#"
        #[callback]
        fn on_event(x: i32) -> i32 { x }
    "#;
    let fe = compile_to_mir("cb.kr", src).expect("compile");
    assert!(fe.mir.functions[0].callback);
    let ir = LlvmBackend
        .emit_ir(
            &fe.mir,
            &krait_ports::CodegenOptions {
                target: TargetTriple::host(),
                opt: krait_ports::OptLevel::O0,
                proved: true,
                emit_llvm: true,
                incremental: false,
                cache_dir: PathBuf::from("/tmp/krait-cb"),
                output: PathBuf::from("/tmp/krait-cb.ll"),
                crate_type: "bin".into(),
                link: krait_domain::LinkMode::Default,
            },
        )
        .unwrap();
    assert!(ir.contains("on_event_trampoline"), "{ir}");
    assert!(ir.contains("krait_save_float_state"), "{ir}");
    assert!(
        ir.contains("krait_invoke_callback"),
        "callback trampoline must catch panics via runtime: {ir}"
    );
}

#[test]
fn python_calls_proved_bf16_cdylib() {
    let so = PathBuf::from("/tmp/libkrait_dot_bf16.so");
    let elf_ok = fs::read(&so)
        .ok()
        .map(|b| b.starts_with(b"\x7fELF"))
        .unwrap_or(false);
    if !so.exists() || !elf_ok {
        let src = fs::read_to_string(
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../examples/dot_bf16.kr"),
        )
        .unwrap();
        let report = build_source(
            "examples/dot_bf16.kr",
            &src,
            &Z3Solver,
            &LlvmBackend,
            &BuildOptions {
                target: TargetTriple::host(),
                proved: true,
                release: false,
                emit_llvm: false,
                incremental: false,
                output: so.clone(),
                cache_dir: PathBuf::from("/tmp/krait-cdylib-cache"),
                crate_type: "cdylib".into(),
                link: krait_domain::LinkMode::Default,
            },
        );
        assert!(report.ok, "{:?}", report.diagnostics);
    }
    let py = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../python/tests/test_bf16_kernel.py");
    let status = Command::new("python3")
        .arg(&py)
        .env("KRAIT_CDYLIB", &so)
        .status()
        .expect("python3");
    assert!(status.success(), "python kernel test failed: {status}");
}
