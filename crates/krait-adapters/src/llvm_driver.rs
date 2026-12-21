use crate::llvm_link::{
    can_emit_executable, emit_unlinked_object, find_runtime_lib, link_executable, resolve_link_mode,
};
use krait_ports::{BackendError, CodegenOptions, OptLevel};
use std::path::{Path, PathBuf};
use std::process::Command;

pub fn runtime_helpers() -> String {
    r#"
define float @krait_bf16_to_f32(i16 %x) {
  %z = zext i16 %x to i32
  %s = shl i32 %z, 16
  %f = bitcast i32 %s to float
  ret float %f
}
define i16 @krait_f32_to_bf16(float %x) {
  %b = bitcast float %x to i32
  %s = lshr i32 %b, 16
  %t = trunc i32 %s to i16
  ret i16 %t
}
define float @krait_fp8_to_f32(i8 %x) {
  %z = zext i8 %x to i32
  %sign_sh = lshr i32 %z, 7
  %sign = shl i32 %sign_sh, 31
  %exp_sh = lshr i32 %z, 3
  %exp = and i32 %exp_sh, 15
  %mant = and i32 %z, 7
  %exp_b = add i32 %exp, 120
  %exp_s = shl i32 %exp_b, 23
  %mant_s = shl i32 %mant, 20
  %n1 = or i32 %sign, %exp_s
  %norm = or i32 %n1, %mant_s
  %f = bitcast i32 %norm to float
  ret float %f
}
"#
    .into()
}

pub fn compile_object(
    ir: &Path,
    opts: &CodegenOptions,
    obj: &Path,
) -> Result<PathBuf, BackendError> {
    let obj = obj.to_path_buf();
    let opt = match opts.opt {
        OptLevel::O0 => "-O0",
        OptLevel::O1 => "-O1",
        OptLevel::O3 => "-O3",
    };
    let mut cmd = Command::new("clang");
    cmd.args([
        "-c",
        opt,
        "-target",
        opts.target.as_str(),
        ir.to_str().unwrap(),
        "-o",
        obj.to_str().unwrap(),
    ]);
    if opts.crate_type == "cdylib" || opts.link == krait_domain::LinkMode::Dynamic {
        cmd.arg("-fPIC");
    }
    if opts.target.is_aarch64() {
        cmd.args(["-march=armv8-a+simd"]);
    } else {
        cmd.args(["-mavx2"]);
    }
    let out = cmd
        .output()
        .map_err(|e| BackendError {
            message: format!("clang failed to start: {e}"),
        })?;
    if !out.status.success() {
        return Err(BackendError {
            message: format!(
                "clang compile failed for {}: {}",
                opts.target,
                String::from_utf8_lossy(&out.stderr)
            ),
        });
    }
    Ok(obj)
}

pub fn link_binary(obj: &Path, opts: &CodegenOptions) -> Result<PathBuf, BackendError> {
    if opts.crate_type == "cdylib" {
        return link_cdylib(obj, opts);
    }
    if !can_emit_executable(opts.target) {
        return emit_unlinked_object(obj, &opts.output);
    }
    let static_link = resolve_link_mode(opts)?;
    link_executable(obj, opts, static_link)
}

fn link_cdylib(obj: &Path, opts: &CodegenOptions) -> Result<PathBuf, BackendError> {
    let mut cmd = Command::new("clang");
    cmd.arg(obj.to_str().unwrap());
    cmd.args(["-shared", "-fPIC"]);
    if let Some(rt) = find_runtime_lib() {
        cmd.arg(rt);
        cmd.args(["-lpthread", "-ldl", "-lm"]);
    }
    cmd.args(["-o", opts.output.to_str().unwrap()]);
    let out = cmd.output().map_err(|e| BackendError {
        message: e.to_string(),
    })?;
    if !out.status.success() {
        return Err(BackendError {
            message: String::from_utf8_lossy(&out.stderr).into(),
        });
    }
    Ok(opts.output.clone())
}

pub fn emit_asm(ir: &Path, opts: &CodegenOptions) -> Result<String, BackendError> {
    let llc = find_llc();
    let mattr = if opts.target.is_aarch64() {
        "+neon,+dotprod"
    } else {
        "+avx2"
    };
    let out = Command::new(&llc)
        .args([
            "-mtriple",
            opts.target.as_str(),
            "-mattr",
            mattr,
            ir.to_str().unwrap(),
            "-o",
            "-",
        ])
        .output()
        .map_err(|e| BackendError {
            message: format!("{llc}: {e}"),
        })?;
    if !out.status.success() {
        return Err(BackendError {
            message: String::from_utf8_lossy(&out.stderr).into(),
        });
    }
    Ok(String::from_utf8_lossy(&out.stdout).into())
}

fn find_llc() -> String {
    for c in ["llc", "llc-18", "/usr/lib/llvm-18/bin/llc"] {
        if Command::new(c).arg("--version").output().is_ok() {
            return c.into();
        }
    }
    "llc".into()
}

pub fn ioe(e: std::io::Error) -> BackendError {
    BackendError {
        message: e.to_string(),
    }
}
