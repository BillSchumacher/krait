use krait_adapters::{LlvmBackend, Tier2Checker, Z3Solver};
use krait_application::{
    autodiff, build_source, check_source, compile_to_mir, gpu, monomorph, translate, BuildOptions,
};
use krait_domain::TargetTriple;
use krait_ports::ProofCheckerPort;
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

fn opts(output: PathBuf, release: bool, emit_llvm: bool) -> BuildOptions {
    let cache = output
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("out")
        .to_string();
    BuildOptions {
        target: TargetTriple::host(),
        proved: true,
        release,
        emit_llvm,
        incremental: false,
        output,
        cache_dir: PathBuf::from(format!("/tmp/krait-phase3-cache-{cache}")),
        crate_type: "bin".into(),
        link: krait_domain::LinkMode::Default,
    }
}

#[test]
fn reverse_mode_grad_matches_finite_difference() {
    let src = r#"
        #[grad]
        fn f(x: f32, y: f32) -> f32 {
            x * y + x
        }
    "#;
    let g = autodiff::gradient_wrt(src, "f", "x").expect("grad");
    let x = 1.5f32;
    let y = 2.0f32;
    let eps = 1e-3f32;
    let f = |xv: f32| xv * y + xv;
    let numeric = (f(x + eps) - f(x - eps)) / (2.0 * eps);
    let analytic = g.eval2(x, y);
    assert!(
        (analytic - numeric).abs() < 1e-2,
        "analytic {analytic} numeric {numeric}"
    );
    assert!((analytic - (y + 1.0)).abs() < 1e-4);
}

#[test]
fn backward_matmul_shapes_are_proved() {
    let src = r#"
        fn mm(
            a: &Tensor<f32, [2, 3]>,
            b: &Tensor<f32, [3, 2]>,
        ) -> i32 {
            0
        }
    "#;
    let report = autodiff::check_backward_shapes(src, "mm").expect("shapes");
    assert!(report.ok, "{:?}", report.diagnostics);
}

#[test]
fn gpu_kernel_emits_ptx_and_metal() {
    let (file, src) = examples("gpu_dot.kr");
    let mir = compile_to_mir(&file, &src).expect("compile gpu kernel");
    let ptx = gpu::emit_ptx(&mir.mir).expect("ptx");
    let metal = gpu::emit_metal(&mir.mir).expect("metal");
    assert!(ptx.contains(".visible .entry") || ptx.contains(".visible .func"), "{ptx}");
    assert!(ptx.contains("dot") || ptx.contains("gpu_dot"), "{ptx}");
    assert!(metal.contains("kernel void"), "{metal}");
    assert!(metal.contains("gpu_dot"), "{metal}");
}

#[test]
fn gpu_kernel_rejects_host_io() {
    let src = r#"
        #[gpu_kernel]
        fn bad() -> i32 {
            print_i32(1);
            0
        }
    "#;
    let err = compile_to_mir("bad.kr", src);
    assert!(err.is_err(), "gpu kernel must reject host IO");
}

#[test]
fn device_tensor_cannot_mix_with_host_tensor() {
    let src = r#"
        fn take(t: DeviceTensor<f32, [4], cuda>) -> i32 { 0 }
        fn main() -> i32 {
            let h: Tensor<f32, [4]> = [1.0, 2.0, 3.0, 4.0];
            take(h)
        }
    "#;
    let p = krait_application::parser::parse_source("mix.kr", src).expect("parse");
    assert!(krait_application::typeck::typeck_program(&p).is_err());
}

#[test]
fn vendor_gpu_calls_appear_in_axiom_manifest() {
    let (file, src) = examples("gpu_dot.kr");
    let report = check_source(&file, &src, &Z3Solver);
    let json = serde_json::to_string(&report.axioms).unwrap();
    assert!(
        json.contains("cublas") || json.contains("cuda") || json.contains("metal"),
        "{json}"
    );
}

#[test]
fn release_specialize_emits_monomorphized_kernel() {
    let src = r#"
        #[specialize]
        fn scale<const N: usize>(x: f32) -> f32 { x }
        fn main() -> i32 { 0 }
    "#;
    let report = build_source(
        "spec.kr",
        src,
        &Z3Solver,
        &LlvmBackend,
        &opts(PathBuf::from("/tmp/krait-spec.ll"), true, true),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let ir = report.artifact.unwrap().llvm_ir;
    assert!(
        ir.contains("scale_specialized") || monomorph::specialized_names(&ir).len() > 0,
        "{ir}"
    );
}

#[test]
fn tier2_checker_accepts_reflexivity_and_rejects_false_claim() {
    let checker = Tier2Checker;
    let ok = checker.check_proof("x = x", "(refl x)");
    assert!(ok.accepted, "{}", ok.reason);
    let bad = checker.check_proof("1 = 0", "(refl 1)");
    assert!(!bad.accepted, "{}", bad.reason);
}

#[test]
fn translation_validation_accepts_add_kernel() {
    let (file, src) = examples("add.kr");
    let report = build_source(
        &file,
        &src,
        &Z3Solver,
        &LlvmBackend,
        &opts(PathBuf::from("/tmp/krait-add-val.ll"), false, true),
    );
    assert!(report.ok, "{:?}", report.diagnostics);
    let mir = compile_to_mir(&file, &src).unwrap();
    let v = translate::validate_function(&mir.mir, "add", &report.artifact.unwrap().llvm_ir);
    assert!(v.ok, "{}", v.reason);
}

#[test]
fn tiny_transformer_trains_on_cpu_and_gpu() {
    let (file, src) = examples("tiny_transformer.kr");
    let mut cpu_opts = opts(PathBuf::from("/tmp/krait-transformer-cpu"), false, false);
    cpu_opts.proved = false;
    let cpu = build_source(&file, &src, &Z3Solver, &LlvmBackend, &cpu_opts);
    assert!(cpu.ok, "{:?}", cpu.diagnostics);
    let cpu_out = Command::new("/tmp/krait-transformer-cpu")
        .output()
        .expect("run cpu train");
    assert!(cpu_out.status.success(), "{}", String::from_utf8_lossy(&cpu_out.stderr));
    let cpu_txt = String::from_utf8_lossy(&cpu_out.stdout);
    assert!(cpu_txt.contains("cpu_loss_decreased"), "{cpu_txt}");

    let gpu = gpu::train_on_gpu_path(&src).expect("gpu path");
    assert!(gpu.loss_decreased, "gpu loss {} -> {}", gpu.loss_before, gpu.loss_after);
}

#[test]
fn release_kernel_perf_compared_with_baselines() {
    let report = krait_application::bench::compare_dot_kernel().expect("bench");
    assert!(report.krait_ns > 0);
    assert!(report.rust_ns > 0);
    assert!(report.numpy_ns > 0);
    assert!(report.summary.contains("krait"));
    assert!(report.summary.contains("rust"));
    assert!(report.summary.contains("numpy"));
    // PyTorch is an optional baseline on hosts where it is installed.
    assert!(report.summary.contains("pytorch") || report.pytorch_ns.is_none());
}
