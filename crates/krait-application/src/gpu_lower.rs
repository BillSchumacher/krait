use krait_domain::ast::BinOp;
use krait_domain::mir::*;
use krait_domain::types::{ConstExpr, FloatTy, IntTy, Type};
use krait_domain::MirProgram;

pub fn nvptx_llvm(program: &MirProgram) -> Result<String, String> {
    let kernels: Vec<_> = program.functions.iter().filter(|f| f.gpu_kernel).collect();
    if kernels.is_empty() {
        return Err("no gpu kernel".into());
    }
    let mut ll = String::from("target triple = \"nvptx64-nvidia-cuda\"\n");
    for f in kernels {
        ll.push_str(&emit_nvptx_fn(f)?);
        ll.push_str(&format!(
            "!nvvm.annotations = !{{!0}}\n!0 = !{{ptr @{}, !\"kernel\", i32 1}}\n",
            f.name
        ));
    }
    Ok(ll)
}

pub fn metal_source(program: &MirProgram) -> Result<String, String> {
    let kernels: Vec<_> = program.functions.iter().filter(|f| f.gpu_kernel).collect();
    if kernels.is_empty() {
        return Err("no gpu kernel".into());
    }
    let mut msl = String::from("#include <metal_stdlib>\nusing namespace metal;\n");
    for f in kernels {
        msl.push_str(&emit_metal_fn(f)?);
    }
    Ok(msl)
}

fn emit_nvptx_fn(f: &MirFn) -> Result<String, String> {
    let mut s = String::new();
    let params: Vec<String> = f
        .params
        .iter()
        .map(|id| {
            let l = f.local(*id);
            format!("{} %{}", llvm_ty(&l.ty), sanitize(&l.name))
        })
        .collect();
    s.push_str(&format!(
        "define {} @{}({}) {{\nentry:\n",
        llvm_ty(&f.ret),
        f.name,
        params.join(", ")
    ));
    for local in &f.locals {
        if f.params.contains(&local.id) || local.ty == Type::Unit {
            continue;
        }
        s.push_str(&format!(
            "  %{} = alloca {}\n",
            sanitize(&local.name),
            llvm_ty(&local.ty)
        ));
    }
    for id in &f.params {
        let l = f.local(*id);
        s.push_str(&format!(
            "  %slot_{} = alloca {}\n  store {} %{}, ptr %slot_{}\n",
            sanitize(&l.name),
            llvm_ty(&l.ty),
            llvm_ty(&l.ty),
            sanitize(&l.name),
            sanitize(&l.name)
        ));
    }
    s.push_str("  br label %bb0\n");
    let mut tmp = 0u32;
    for block in &f.blocks {
        s.push_str(&format!("bb{}:\n", block.id.0));
        for stmt in &block.stmts {
            emit_nvptx_stmt(&mut s, f, stmt, &mut tmp)?;
        }
        match &block.term {
            Terminator::Return => {
                if f.ret == Type::Unit {
                    s.push_str("  ret void\n");
                } else if let Some(ret) = f.locals.iter().find(|l| l.name == "_ret") {
                    let t = fresh(&mut tmp);
                    s.push_str(&format!(
                        "  %{t} = load {}, ptr %{}\n  ret {} %{t}\n",
                        llvm_ty(&f.ret),
                        sanitize(&ret.name),
                        llvm_ty(&f.ret)
                    ));
                } else {
                    s.push_str("  ret void\n");
                }
            }
            Terminator::Goto(b) => s.push_str(&format!("  br label %bb{}\n", b.0)),
            Terminator::Branch {
                cond,
                then_b,
                else_b,
            } => {
                let (v, _) = emit_operand(&mut s, f, cond, &mut tmp)?;
                s.push_str(&format!(
                    "  br i1 {v}, label %bb{}, label %bb{}\n",
                    then_b.0, else_b.0
                ));
            }
            Terminator::Unreachable => s.push_str("  unreachable\n"),
        }
    }
    s.push_str("}\n");
    Ok(s)
}

fn emit_nvptx_stmt(
    s: &mut String,
    f: &MirFn,
    stmt: &MirStmt,
    tmp: &mut u32,
) -> Result<(), String> {
    match stmt {
        MirStmt::Assign { dest, rvalue, .. } => {
            let (v, ty) = emit_rvalue(s, f, rvalue, tmp)?;
            let ptr = place_ptr(s, f, dest, tmp)?;
            s.push_str(&format!("  store {ty} {v}, ptr {ptr}\n"));
            Ok(())
        }
        MirStmt::Check { .. } | MirStmt::Nop | MirStmt::FloatModeSwitch { .. } => Ok(()),
        _ => Ok(()),
    }
}

fn emit_rvalue(
    s: &mut String,
    f: &MirFn,
    rv: &Rvalue,
    tmp: &mut u32,
) -> Result<(String, String), String> {
    match rv {
        Rvalue::Use(op) => emit_operand(s, f, op, tmp),
        Rvalue::Binary { op, lhs, rhs } => {
            let (a, ty) = emit_operand(s, f, lhs, tmp)?;
            let (b, _) = emit_operand(s, f, rhs, tmp)?;
            let t = fresh(tmp);
            let inst = bin_inst(*op, &ty);
            let out_ty = if is_cmp(*op) { "i1".into() } else { ty.clone() };
            s.push_str(&format!("  %{t} = {inst} {ty} {a}, {b}\n"));
            Ok((format!("%{t}"), out_ty))
        }
        Rvalue::UnaryNeg(op) => {
            let (a, ty) = emit_operand(s, f, op, tmp)?;
            let t = fresh(tmp);
            if ty == "float" || ty == "double" {
                s.push_str(&format!("  %{t} = fneg {ty} {a}\n"));
            } else {
                s.push_str(&format!("  %{t} = sub {ty} 0, {a}\n"));
            }
            Ok((format!("%{t}"), ty))
        }
        Rvalue::UnaryNot(op) => {
            let (a, ty) = emit_operand(s, f, op, tmp)?;
            let t = fresh(tmp);
            s.push_str(&format!("  %{t} = xor {ty} {a}, true\n"));
            Ok((format!("%{t}"), ty))
        }
        Rvalue::Ref { place, .. } => {
            let ptr = place_ptr(s, f, place, tmp)?;
            Ok((ptr, "ptr".into()))
        }
        other => Err(format!("gpu lowering does not support {other:?}")),
    }
}

fn emit_operand(
    s: &mut String,
    f: &MirFn,
    op: &Operand,
    tmp: &mut u32,
) -> Result<(String, String), String> {
    match op {
        Operand::ConstInt(n, ty) => Ok((n.to_string(), llvm_ty(ty))),
        Operand::ConstFloat(v, ty) => Ok((llvm_float(v, ty), llvm_ty(ty))),
        Operand::ConstBool(b) => Ok((if *b { "1".into() } else { "0".into() }, "i1".into())),
        Operand::Copy(place) => {
            let ty = place_ty(f, place);
            let ptr = place_ptr(s, f, place, tmp)?;
            let t = fresh(tmp);
            let lty = llvm_ty(&ty);
            s.push_str(&format!("  %{t} = load {lty}, ptr {ptr}\n"));
            Ok((format!("%{t}"), lty))
        }
        Operand::ConstStr(_) => Err("gpu kernel cannot use strings".into()),
    }
}

fn place_ptr(s: &mut String, f: &MirFn, place: &Place, tmp: &mut u32) -> Result<String, String> {
    match place {
        Place::Local(id) => {
            let l = f.local(*id);
            if f.params.contains(id) {
                Ok(format!("%slot_{}", sanitize(&l.name)))
            } else {
                Ok(format!("%{}", sanitize(&l.name)))
            }
        }
        Place::Deref(id) => {
            let l = f.local(*id);
            let t = fresh(tmp);
            s.push_str(&format!("  %{t} = load ptr, ptr %{}\n", sanitize(&l.name)));
            Ok(format!("%{t}"))
        }
        Place::Index { base, indices } => {
            let l = f.local(*base);
            let slot = if f.params.contains(base) {
                format!("%slot_{}", sanitize(&l.name))
            } else {
                format!("%{}", sanitize(&l.name))
            };
            let base_ptr = if matches!(l.ty, Type::Ref { .. } | Type::Slice(_)) {
                let t = fresh(tmp);
                s.push_str(&format!("  %{t} = load ptr, ptr {slot}\n"));
                format!("%{t}")
            } else {
                slot
            };
            let (n, ety) = array_info(&l.ty);
            let mut idx = "0".to_string();
            if let Some(first) = indices.first() {
                idx = emit_operand(s, f, first, tmp)?.0;
            }
            let p = fresh(tmp);
            s.push_str(&format!(
                "  %{p} = getelementptr [{n} x {ety}], ptr {base_ptr}, i64 0, i64 {idx}\n"
            ));
            Ok(format!("%{p}"))
        }
        Place::Field { .. } => Err("gpu kernel cannot use struct fields".into()),
    }
}

fn emit_metal_fn(f: &MirFn) -> Result<String, String> {
    let mut body = String::new();
    let params: Vec<String> = f
        .params
        .iter()
        .map(|id| {
            let l = f.local(*id);
            format!("{} {}", metal_ty(&l.ty), sanitize(&l.name))
        })
        .collect();
    body.push_str(&format!(
        "kernel void {0}({1}, device {2}* out [[buffer(0)]], uint tid [[thread_position_in_grid]]) {{\n",
        f.name,
        params.join(", "),
        metal_ret(&f.ret)
    ));
    for block in &f.blocks {
        for stmt in &block.stmts {
            if let MirStmt::Assign { dest, rvalue, .. } = stmt {
                if let Place::Local(id) = dest {
                    let name = sanitize(&f.local(*id).name);
                    let expr = metal_rvalue(f, rvalue)?;
                    body.push_str(&format!("  {} {name} = {expr};\n", metal_ty(&f.local(*id).ty)));
                }
            }
        }
    }
    body.push_str("  out[tid] = _ret;\n}\n");
    Ok(body)
}

fn metal_rvalue(f: &MirFn, rv: &Rvalue) -> Result<String, String> {
    match rv {
        Rvalue::Use(op) => metal_operand(f, op),
        Rvalue::Binary { op, lhs, rhs } => Ok(format!(
            "({} {} {})",
            metal_operand(f, lhs)?,
            metal_op(*op),
            metal_operand(f, rhs)?
        )),
        Rvalue::UnaryNeg(op) => Ok(format!("(-{})", metal_operand(f, op)?)),
        Rvalue::UnaryNot(op) => Ok(format!("(!{})", metal_operand(f, op)?)),
        Rvalue::Ref { place, .. } => metal_place(f, place),
        other => Err(format!("metal lowering does not support {other:?}")),
    }
}

fn metal_operand(f: &MirFn, op: &Operand) -> Result<String, String> {
    match op {
        Operand::ConstInt(n, _) => Ok(n.to_string()),
        Operand::ConstFloat(v, _) => Ok(v.clone()),
        Operand::ConstBool(b) => Ok(if *b { "true".into() } else { "false".into() }),
        Operand::Copy(place) => metal_place(f, place),
        Operand::ConstStr(_) => Err("gpu kernel cannot use strings".into()),
    }
}

fn metal_place(f: &MirFn, place: &Place) -> Result<String, String> {
    match place {
        Place::Local(id) => Ok(sanitize(&f.local(*id).name)),
        Place::Deref(id) => Ok(format!("(*{})", sanitize(&f.local(*id).name))),
        Place::Index { base, indices } => {
            let mut s = sanitize(&f.local(*base).name);
            for idx in indices {
                s.push('[');
                s.push_str(&metal_operand(f, idx)?);
                s.push(']');
            }
            Ok(s)
        }
        Place::Field { .. } => Err("gpu kernel cannot use struct fields".into()),
    }
}

fn llvm_ty(ty: &Type) -> String {
    match ty {
        Type::Bool => "i1".into(),
        Type::Int(IntTy::I32 | IntTy::U32) => "i32".into(),
        Type::Int(_) => "i64".into(),
        Type::Float(FloatTy::F32) => "float".into(),
        Type::Float(FloatTy::F64) => "double".into(),
        Type::Ref { .. } | Type::Slice(_) | Type::Ptr { .. } => "ptr".into(),
        Type::Array(e, n) => format!("[{} x {}]", array_len(n), llvm_ty(e)),
        Type::Unit => "void".into(),
        _ => "ptr".into(),
    }
}

fn metal_ty(ty: &Type) -> String {
    match ty {
        Type::Float(_) => "float".into(),
        Type::Int(_) => "int".into(),
        Type::Bool => "bool".into(),
        Type::Ref { inner, .. } => format!("device {}*", metal_ty(inner)),
        Type::Array(e, _) => format!("device {}*", metal_ty(e)),
        _ => "float".into(),
    }
}

fn metal_ret(ty: &Type) -> String {
    if ty == &Type::Unit {
        "float".into()
    } else {
        metal_ty(ty)
    }
}

fn array_info(ty: &Type) -> (i128, String) {
    match ty {
        Type::Array(e, n) => (array_len(n), llvm_ty(e)),
        Type::Ref { inner, .. } | Type::Slice(inner) => array_info(inner),
        other => (1, llvm_ty(other)),
    }
}

fn array_len(n: &ConstExpr) -> i128 {
    match n {
        ConstExpr::Lit(v) => *v,
        _ => 4,
    }
}

fn place_ty(f: &MirFn, place: &Place) -> Type {
    match place {
        Place::Local(id) | Place::Deref(id) => f.local(*id).ty.clone(),
        Place::Field { base, index } => f
            .local(*base)
            .ty
            .struct_fields()
            .and_then(|fs| fs.get(*index as usize).map(|(_, t)| t.clone()))
            .unwrap_or_else(|| f.local(*base).ty.clone()),
        Place::Index { base, .. } => match &f.local(*base).ty {
            Type::Array(e, _) | Type::Slice(e) => *e.clone(),
            Type::Ref { inner, .. } => match inner.as_ref() {
                Type::Array(e, _) | Type::Slice(e) => *e.clone(),
                other => other.clone(),
            },
            other => other.clone(),
        },
    }
}

fn llvm_float(v: &str, ty: &Type) -> String {
    let cleaned = v.trim_end_matches(|c: char| c.is_ascii_alphabetic() || c == '_');
    match ty {
        Type::Float(FloatTy::F32) => {
            let x: f32 = cleaned.parse().unwrap_or(0.0);
            format!("0x{:016X}", (x as f64).to_bits())
        }
        _ => {
            let x: f64 = cleaned.parse().unwrap_or(0.0);
            format!("0x{:016X}", x.to_bits())
        }
    }
}

fn bin_inst(op: BinOp, ty: &str) -> &'static str {
    let fp = ty == "float" || ty == "double";
    match (op, fp) {
        (BinOp::Add, true) => "fadd",
        (BinOp::Sub, true) => "fsub",
        (BinOp::Mul, true) => "fmul",
        (BinOp::Div, true) => "fdiv",
        (BinOp::Add, false) => "add",
        (BinOp::Sub, false) => "sub",
        (BinOp::Mul, false) => "mul",
        (BinOp::Eq, true) => "fcmp oeq",
        (BinOp::Lt, true) => "fcmp olt",
        (BinOp::Eq, false) => "icmp eq",
        (BinOp::Lt, false) => "icmp slt",
        _ => "add",
    }
}

fn metal_op(op: BinOp) -> &'static str {
    match op {
        BinOp::Add => "+",
        BinOp::Sub => "-",
        BinOp::Mul => "*",
        BinOp::Div => "/",
        BinOp::Eq => "==",
        BinOp::Lt => "<",
        _ => "+",
    }
}

fn is_cmp(op: BinOp) -> bool {
    matches!(
        op,
        BinOp::Eq | BinOp::Ne | BinOp::Lt | BinOp::Le | BinOp::Gt | BinOp::Ge
    )
}

fn sanitize(name: &str) -> String {
    name.replace('.', "_")
}

fn fresh(tmp: &mut u32) -> u32 {
    *tmp += 1;
    *tmp
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pipeline::compile_to_mir;

    #[test]
    fn nvptx_llvm_contains_fmul_for_dot() {
        let src = "#[gpu_kernel]\nfn gpu_dot(a: &[f32; 2], b: &[f32; 2]) -> f32 { a[0] * b[0] + a[1] * b[1] }\n";
        let fe = compile_to_mir("g.kr", src).unwrap();
        let ll = nvptx_llvm(&fe.mir).unwrap();
        assert!(ll.contains("fmul"), "{ll}");
        assert!(ll.contains("@gpu_dot"), "{ll}");
    }
}
