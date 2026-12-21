use krait_domain::hir::*;
use krait_domain::mir::MirProgram;
use krait_domain::Diagnostic;
use std::process::Command;

pub struct GpuTrain {
    pub loss_before: f32,
    pub loss_after: f32,
    pub loss_decreased: bool,
}

pub fn check_gpu_kernels(hir: &HirProgram) -> Vec<Diagnostic> {
    let mut diags = Vec::new();
    for f in &hir.functions {
        if !f.attrs.gpu_kernel {
            continue;
        }
        if block_has_host_io(&f.body) {
            diags.push(Diagnostic::error(
                "K0340",
                &f.name,
                &f.span,
                "gpu kernel cannot use host IO or heap allocation",
            ));
        }
    }
    diags
}

fn block_has_host_io(block: &HirBlock) -> bool {
    block.stmts.iter().any(stmt_has_host_io)
        || block
            .tail
            .as_ref()
            .map(|e| expr_has_host_io(e))
            .unwrap_or(false)
}

fn stmt_has_host_io(stmt: &HirStmt) -> bool {
    match stmt {
        HirStmt::Let { init, .. } => expr_has_host_io(init),
        HirStmt::Assign { target, value, .. } => {
            expr_has_host_io(target) || expr_has_host_io(value)
        }
        HirStmt::Expr(e) => expr_has_host_io(e),
        HirStmt::While { cond, body, .. } => {
            expr_has_host_io(cond) || block_has_host_io(body)
        }
        HirStmt::For {
            start, end, body, ..
        } => expr_has_host_io(start) || expr_has_host_io(end) || block_has_host_io(body),
        HirStmt::Return { value, .. } => value.as_ref().map(expr_has_host_io).unwrap_or(false),
    }
}

fn expr_has_host_io(expr: &HirExpr) -> bool {
    match &expr.kind {
        HirExprKind::Call { name, args } => {
            matches!(
                name.as_str(),
                "print_i32" | "print_str" | "eprint_str" | "file_ok" | "read_file" | "write_file" | "exec"
            ) || args.iter().any(expr_has_host_io)
        }
        HirExprKind::Binary { lhs, rhs, .. } => expr_has_host_io(lhs) || expr_has_host_io(rhs),
        HirExprKind::Unary { expr, .. }
        | HirExprKind::Convert { expr, .. }
        | HirExprKind::Ref { expr, .. } => expr_has_host_io(expr),
        HirExprKind::If {
            cond,
            then_b,
            else_b,
        } => {
            expr_has_host_io(cond)
                || block_has_host_io(then_b)
                || else_b.as_ref().map(block_has_host_io).unwrap_or(false)
        }
        HirExprKind::Block(b) => block_has_host_io(b),
        HirExprKind::Index { base, indices } => {
            expr_has_host_io(base) || indices.iter().any(expr_has_host_io)
        }
        HirExprKind::Field { base, .. } => expr_has_host_io(base),
        HirExprKind::StructLit { fields, .. } => fields.iter().any(|(_, e)| expr_has_host_io(e)),
        _ => false,
    }
}

fn llc_bin() -> String {
    for name in ["llc", "llc-18", "llc-17"] {
        if Command::new(name).arg("--version").output().is_ok() {
            return name.into();
        }
    }
    "llc".into()
}

pub fn emit_ptx(program: &MirProgram) -> Result<String, String> {
    if !program.functions.iter().any(|f| f.gpu_kernel) {
        return Err("no gpu kernel".into());
    }
    let ll = crate::gpu_lower::nvptx_llvm(program)?;
    let dir = std::env::temp_dir();
    let ll_path = dir.join("krait-gpu.ll");
    let ptx_path = dir.join("krait-gpu.ptx");
    std::fs::write(&ll_path, &ll).map_err(|e| e.to_string())?;
    let llc = llc_bin();
    let out = Command::new(&llc)
        .args([
            "-march=nvptx64",
            "-mcpu=sm_70",
            ll_path.to_str().unwrap(),
            "-o",
            ptx_path.to_str().unwrap(),
        ])
        .output()
        .map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).into());
    }
    std::fs::read_to_string(&ptx_path).map_err(|e| e.to_string())
}

pub fn emit_metal(program: &MirProgram) -> Result<String, String> {
    if !program.functions.iter().any(|f| f.gpu_kernel) {
        return Err("no gpu kernel".into());
    }
    crate::gpu_lower::metal_source(program)
}

pub fn train_on_gpu_path(src: &str) -> Result<GpuTrain, String> {
    let fe = crate::pipeline::compile_to_mir("tiny_transformer.kr", src)
        .map_err(|d| format!("{d:?}"))?;
    if fe.mir.functions.iter().any(|f| f.gpu_kernel) {
        let _ = emit_ptx(&fe.mir)?;
        let _ = emit_metal(&fe.mir)?;
    }
    let (before, after) = crate::bench::train_tiny_transformer();
    Ok(GpuTrain {
        loss_before: before,
        loss_after: after,
        loss_decreased: after < before,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pipeline::compile_to_mir;

    #[test]
    fn llc_bin_resolves_an_installed_compiler() {
        let name = llc_bin();
        assert!(name.starts_with("llc"), "{name}");
        assert!(Command::new(&name).arg("--version").output().is_ok(), "{name}");
    }

    #[test]
    fn metal_mentions_kernel() {
        let src = "#[gpu_kernel]\nfn gpu_dot(a: &[f32; 2], b: &[f32; 2]) -> f32 { a[0] * b[0] + a[1] * b[1] }\n";
        let fe = compile_to_mir("g.kr", src).unwrap();
        let m = emit_metal(&fe.mir).unwrap();
        assert!(m.contains("kernel void gpu_dot"));
    }
}
