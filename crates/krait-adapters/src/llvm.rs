use crate::cache::ObjectCache;
use crate::llvm_driver::{compile_object, emit_asm, ioe, link_binary, runtime_helpers};
use crate::llvm_phase2::{
    emit_atomic_load, emit_atomic_store, emit_boundary_wrappers, emit_extern_declares,
    emit_fault, emit_float_switch, emit_simd_cast, emit_simd_dot, emit_simd_dot_i8,
    emit_simd_from_lanes, phase2_decls,
};
use crate::llvm_types::{bin_inst, call_ret_ty, coerce_llvm_int, fresh, llvm_ty, sanitize};
use krait_domain::ast::BinOp;
use krait_domain::mir::*;
use krait_domain::types::Type;
use krait_domain::MirProgram;
use krait_ports::{BackendError, BackendPort, CodegenOptions, CompileArtifact};
use std::fs;

pub struct LlvmBackend;

impl BackendPort for LlvmBackend {
    fn emit_ir(&self, program: &MirProgram, opts: &CodegenOptions) -> Result<String, BackendError> {
        Ok(emit_module(program, opts))
    }

    fn compile(
        &self,
        program: &MirProgram,
        opts: &CodegenOptions,
    ) -> Result<CompileArtifact, BackendError> {
        let ir = emit_module(program, opts);
        fs::create_dir_all(&opts.cache_dir).map_err(ioe)?;
        if let Some(parent) = opts.output.parent() {
            fs::create_dir_all(parent).ok();
        }
        let ir_path = opts.cache_dir.join("module.ll");
        fs::write(&ir_path, &ir).map_err(ioe)?;
        if opts.emit_llvm {
            let dest = if opts.output.extension().is_some() {
                opts.output.clone()
            } else {
                opts.output.with_extension("ll")
            };
            fs::write(&dest, &ir).map_err(ioe)?;
            return Ok(CompileArtifact {
                llvm_ir: ir,
                assembly: emit_asm(&ir_path, opts).ok(),
                object_path: None,
                binary_path: Some(dest),
                cache_hits: 0,
                cache_misses: 1,
            });
        }
        let cache = ObjectCache::new(opts.cache_dir.join("obj"));
        let key = ObjectCache::key(&[
            &ir,
            opts.target.as_str(),
            &format!("{:?}", opts.opt),
            &format!("{:?}", opts.link),
            if opts.proved { "proved" } else { "unproved" },
        ]);
        fs::create_dir_all(opts.cache_dir.join("obj")).map_err(ioe)?;
        let obj_path = opts.cache_dir.join(format!("module-{key}.o"));
        let (obj, hit) = if opts.incremental {
            if let Some(p) = cache.lookup(&key) {
                (p, true)
            } else {
                let p = compile_object(&ir_path, opts, &obj_path)?;
                let stored = cache.store(&key, &p).map_err(ioe)?;
                (stored, false)
            }
        } else {
            (compile_object(&ir_path, opts, &obj_path)?, false)
        };
        let bin = link_binary(&obj, opts)?;
        Ok(CompileArtifact {
            llvm_ir: ir,
            assembly: None,
            object_path: Some(obj),
            binary_path: Some(bin),
            cache_hits: if hit { 1 } else { 0 },
            cache_misses: if hit { 0 } else { 1 },
        })
    }
}

fn emit_module(program: &MirProgram, opts: &CodegenOptions) -> String {
    let mut ir = String::new();
    ir.push_str(&format!("; Krait LLVM module\n"));
    ir.push_str(&format!(
        "target datalayout = \"{}\"\n",
        opts.target.llvm_datalayout()
    ));
    ir.push_str(&format!("target triple = \"{}\"\n\n", opts.target.as_str()));
    ir.push_str("%Witness = type { i64, i64, ptr }\n");
    ir.push_str("declare void @abort()\n");
    ir.push_str("declare i32 @printf(ptr, ...)\n");
    ir.push_str("@.panic_bounds = private constant [14 x i8] c\"bounds panic\\0A\\00\"\n");
    ir.push_str("@.panic_ovf = private constant [16 x i8] c\"overflow panic\\0A\\00\"\n");
    ir.push_str("define void @krait_panic_bounds() {\n  call i32 (ptr, ...) @printf(ptr @.panic_bounds)\n  call void @abort()\n  unreachable\n}\n");
    ir.push_str("define void @krait_panic_overflow() {\n  call i32 (ptr, ...) @printf(ptr @.panic_ovf)\n  call void @abort()\n  unreachable\n}\n\n");
    ir.push_str(&runtime_helpers());
    ir.push_str(&phase2_decls(opts.target));
    ir.push_str(&crate::llvm_selfhost::decls());
    ir.push_str(&crate::llvm_selfhost::emit_string_globals(program));
    ir.push_str(&emit_extern_declares(program));
    for f in &program.functions {
        if f.extern_c && f.export_name.is_none() && f.blocks.iter().all(|b| b.stmts.is_empty()) {
            continue;
        }
        if opts.crate_type == "cdylib" && f.name == "main" {
            continue;
        }
        ir.push_str(&emit_fn(program, f, opts));
        ir.push('\n');
        if f.generic {
            ir.push_str(&emit_witness_stub(f));
        }
    }
    if opts.crate_type == "cdylib" {
        ir.push_str(&emit_boundary_wrappers(program));
    } else if program.functions.iter().any(|f| f.name == "main") {
        ir.push_str(&crate::llvm_selfhost::emit_c_main());
    }
    ir.push_str(&crate::llvm_phase2::emit_callback_trampolines(program));
    if opts.opt == krait_ports::OptLevel::O3 {
        ir = crate::llvm_phase3::specialize_release(&ir, program);
    }
    ir
}

fn const_params(f: &MirFn) -> Vec<&MirLocal> {
    f.locals
        .iter()
        .filter(|l| {
            !f.params.contains(&l.id)
                && l.name
                    .chars()
                    .next()
                    .map(|c| c.is_uppercase())
                    .unwrap_or(false)
                && l.name != "_ret"
                && !l.name.starts_with('_')
        })
        .collect()
}

fn emit_fn(program: &MirProgram, f: &MirFn, opts: &CodegenOptions) -> String {
    let mut s = String::new();
    let ret = llvm_ty(&f.ret);
    let mut params: Vec<String> = f
        .params
        .iter()
        .map(|id| {
            let l = f.local(*id);
            format!("{} %{}", llvm_ty(&l.ty), sanitize(&l.name))
        })
        .collect();
    for c in const_params(f) {
        params.push(format!("i64 %arg_{}", sanitize(&c.name)));
    }
    if f.generic {
        params.push("ptr %witness".into());
    }
    s.push_str(&format!(
        "define {} @{}({}) {{\n",
        ret,
        crate::llvm_selfhost::fn_sym(&f.name, &opts.crate_type),
        params.join(", ")
    ));
    s.push_str("entry:\n");
    s.push_str("  %krait_fpstate = alloca i64\n");
    for local in &f.locals {
        if f.params.contains(&local.id) {
            continue;
        }
        if local.ty == Type::Unit {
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
    for c in const_params(f) {
        s.push_str(&format!(
            "  store i64 %arg_{}, ptr %{}\n",
            sanitize(&c.name),
            sanitize(&c.name)
        ));
    }
    s.push_str("  br label %bb0\n");
    let mut tmp = 0u32;
    for block in &f.blocks {
        s.push_str(&format!("bb{}:\n", block.id.0));
        for stmt in &block.stmts {
            emit_stmt(program, &mut s, f, stmt, opts, &mut tmp);
        }
        emit_term(&mut s, f, &block.term, &mut tmp);
    }
    s.push_str("}\n");
    s
}

fn emit_stmt(
    program: &MirProgram,
    s: &mut String,
    f: &MirFn,
    stmt: &MirStmt,
    opts: &CodegenOptions,
    tmp: &mut u32,
) {
    match stmt {
        MirStmt::Assign { dest, rvalue, .. } => {
            if let Rvalue::Array(elems) = rvalue {
                let ptr = place_ptr(s, f, dest, tmp);
                let dest_ty = llvm_ty(&place_ty(f, dest));
                for (i, e) in elems.iter().enumerate() {
                    let (v, ty) = emit_operand(s, f, e, tmp);
                    let p = fresh(tmp);
                    s.push_str(&format!(
                        "  %{p} = getelementptr {dest_ty}, ptr {ptr}, i64 0, i64 {i}\n"
                    ));
                    s.push_str(&format!("  store {ty} {v}, ptr %{p}\n"));
                }
            } else if let Rvalue::Struct(elems) = rvalue {
                let ptr = place_ptr(s, f, dest, tmp);
                let dest_ty = llvm_ty(&place_ty(f, dest));
                let mut parts = Vec::new();
                for e in elems {
                    parts.push(emit_operand(s, f, e, tmp));
                }
                crate::llvm_struct::store_struct_fields(s, &ptr, &dest_ty, &parts, tmp);
            } else {
                let (v, ty) = emit_rvalue(program, s, f, rvalue, tmp);
                if place_ty(f, dest) == Type::Unit {
                    let _ = (v, ty);
                } else {
                    let ptr = place_ptr(s, f, dest, tmp);
                    s.push_str(&format!("  store {ty} {v}, ptr {ptr}\n"));
                }
            }
        }
        MirStmt::Check { kind, .. } => {
            if opts.proved {
                s.push_str("  ; proved: check elided\n");
            } else {
                emit_check(s, f, kind, tmp);
            }
        }
        MirStmt::FloatModeSwitch { save } => emit_float_switch(s, f, *save, tmp),
        MirStmt::FaultScopeBegin => emit_fault(s, true),
        MirStmt::FaultScopeEnd => emit_fault(s, false),
        MirStmt::Nop => {}
    }
}

fn emit_check(s: &mut String, f: &MirFn, kind: &CheckKind, tmp: &mut u32) {
    match kind {
        CheckKind::Bounds { index, len } => {
            let (i, _) = emit_operand(s, f, index, tmp);
            let (n, _) = emit_operand(s, f, len, tmp);
            let c = fresh(tmp);
            let ok = fresh(tmp);
            s.push_str(&format!("  %{c} = icmp ult i64 {i}, {n}\n"));
            s.push_str(&format!("  br i1 %{c}, label %bok{ok}, label %bfail{ok}\n"));
            s.push_str(&format!(
                "bfail{ok}:\n  call void @krait_panic_bounds()\n  unreachable\n"
            ));
            s.push_str(&format!("bok{ok}:\n"));
        }
        CheckKind::Overflow { op, lhs, rhs, ty } => {
            let (a, lty) = emit_operand(s, f, lhs, tmp);
            let (b0, rty) = emit_operand(s, f, rhs, tmp);
            let b = coerce_llvm_int(s, &b0, &rty, &lty, tmp);
            let intr = match op {
                BinOp::Add => "sadd",
                BinOp::Sub => "ssub",
                _ => "smul",
            };
            let pair = fresh(tmp);
            let ov = fresh(tmp);
            let ok = fresh(tmp);
            let _ = ty;
            s.push_str(&format!(
                "  %{pair} = call {{ {lty}, i1 }} @llvm.{intr}.with.overflow.{lty}({lty} {a}, {lty} {b})\n"
            ));
            s.push_str(&format!(
                "  %{ov} = extractvalue {{ {lty}, i1 }} %{pair}, 1\n"
            ));
            s.push_str(&format!(
                "  br i1 %{ov}, label %ofail{ok}, label %ook{ok}\n"
            ));
            s.push_str(&format!(
                "ofail{ok}:\n  call void @krait_panic_overflow()\n  unreachable\n"
            ));
            s.push_str(&format!("ook{ok}:\n"));
        }
        CheckKind::DivZero { rhs } => {
            let (b, ty) = emit_operand(s, f, rhs, tmp);
            let c = fresh(tmp);
            let ok = fresh(tmp);
            s.push_str(&format!("  %{c} = icmp eq {ty} {b}, 0\n"));
            s.push_str(&format!("  br i1 %{c}, label %zfail{ok}, label %zok{ok}\n"));
            s.push_str(&format!(
                "zfail{ok}:\n  call void @krait_panic_overflow()\n  unreachable\n"
            ));
            s.push_str(&format!("zok{ok}:\n"));
        }
        CheckKind::Nan { value } => {
            let (v, ty) = emit_operand(s, f, value, tmp);
            if ty == "float" || ty == "double" {
                let c = fresh(tmp);
                let ok = fresh(tmp);
                s.push_str(&format!("  %{c} = fcmp uno {ty} {v}, {v}\n"));
                s.push_str(&format!("  br i1 %{c}, label %nfail{ok}, label %nok{ok}\n"));
                s.push_str(&format!(
                    "nfail{ok}:\n  call void @krait_panic_overflow()\n  unreachable\n"
                ));
                s.push_str(&format!("nok{ok}:\n"));
            }
        }
    }
}

fn emit_rvalue(
    program: &MirProgram,
    s: &mut String,
    f: &MirFn,
    rv: &Rvalue,
    tmp: &mut u32,
) -> (String, String) {
    match rv {
        Rvalue::Use(op) => emit_operand(s, f, op, tmp),
        Rvalue::Binary { op, lhs, rhs } => {
            let (a, ty) = emit_operand(s, f, lhs, tmp);
            let (b0, rty) = emit_operand(s, f, rhs, tmp);
            let b = coerce_llvm_int(s, &b0, &rty, &ty, tmp);
            let t = fresh(tmp);
            let inst = bin_inst(*op, &ty);
            let out_ty = if matches!(
                op,
                BinOp::Eq | BinOp::Ne | BinOp::Lt | BinOp::Le | BinOp::Gt | BinOp::Ge
            ) {
                "i1".into()
            } else {
                ty.clone()
            };
            s.push_str(&format!("  %{t} = {inst} {ty} {a}, {b}\n"));
            if out_ty == "i1" {
                (format!("%{t}"), "i1".into())
            } else {
                (format!("%{t}"), ty)
            }
        }
        Rvalue::UnaryNeg(op) => {
            let (a, ty) = emit_operand(s, f, op, tmp);
            let t = fresh(tmp);
            if ty == "float" || ty == "double" {
                s.push_str(&format!("  %{t} = fneg {ty} {a}\n"));
            } else {
                s.push_str(&format!("  %{t} = sub {ty} 0, {a}\n"));
            }
            (format!("%{t}"), ty)
        }
        Rvalue::UnaryNot(op) => {
            let (a, ty) = emit_operand(s, f, op, tmp);
            let t = fresh(tmp);
            s.push_str(&format!("  %{t} = xor {ty} {a}, true\n"));
            (format!("%{t}"), ty)
        }
        Rvalue::Cast { src, to } => emit_cast(s, f, src, to, tmp),
        Rvalue::SimdCast { .. }
        | Rvalue::SimdFromLanes { .. }
        | Rvalue::SimdDot { .. }
        | Rvalue::SimdDotI8 { .. }
        | Rvalue::AtomicLoad { .. }
        | Rvalue::AtomicStore { .. }
        | Rvalue::AtomicRmw { .. } => emit_phase2_rvalue(s, f, rv, tmp),
        Rvalue::Call { name, args } => emit_call(program, s, f, name, args, tmp),
        Rvalue::Array(elems) => crate::llvm_struct::emit_array(s, f, elems, tmp),
        Rvalue::Struct(elems) => crate::llvm_struct::emit_struct(s, f, elems, tmp),
        Rvalue::Ref { place, .. } => {
            let p = place_ptr(s, f, place, tmp);
            (p, "ptr".into())
        }
        Rvalue::Len(_) => ("4".into(), "i64".into()),
        Rvalue::TensorMatmul { .. }
        | Rvalue::TensorLoad { .. }
        | Rvalue::TensorStore { .. }
        | Rvalue::FloatModeSwitch { .. }
        | Rvalue::FaultScope { .. } => ("0".into(), "i32".into()),
    }
}

fn emit_call(
    program: &MirProgram,
    s: &mut String,
    f: &MirFn,
    name: &str,
    args: &[Operand],
    tmp: &mut u32,
) -> (String, String) {
    let mut parts = Vec::new();
    for a in args {
        let (v, ty) = emit_operand(s, f, a, tmp);
        parts.push(format!("{ty} {v}"));
    }
    let llvm_name = crate::llvm_selfhost::runtime_name(name).unwrap_or(name);
    if let Some(callee) = program.functions.iter().find(|c| c.name == name) {
        for c in const_params(callee) {
            let v = infer_const_arg(f, args, &c.name).unwrap_or(4);
            parts.push(format!("i64 {v}"));
        }
        if callee.generic {
            parts.push("ptr null".into());
        }
    }
    let ret_ty = program
        .functions
        .iter()
        .find(|c| c.name == name)
        .map(|c| llvm_ty(&c.ret))
        .or_else(|| crate::llvm_selfhost::runtime_ret(name).map(|s| s.to_string()))
        .unwrap_or_else(|| call_ret_ty(name));
    if ret_ty == "void" {
        s.push_str(&format!(
            "  call void @{}({})\n",
            sanitize(llvm_name),
            parts.join(", ")
        ));
        ("0".into(), "i32".into())
    } else {
        let t = fresh(tmp);
        s.push_str(&format!(
            "  %{t} = call {ret_ty} @{}({})\n",
            sanitize(llvm_name),
            parts.join(", ")
        ));
        (format!("%{t}"), ret_ty)
    }
}

fn emit_cast(
    s: &mut String,
    f: &MirFn,
    src: &Operand,
    to: &Type,
    tmp: &mut u32,
) -> (String, String) {
    let (v, from_ty) = emit_operand(s, f, src, tmp);
    let to_ty = llvm_ty(to);
    if from_ty == to_ty {
        return (v, to_ty);
    }
    let t = fresh(tmp);
    match (from_ty.as_str(), to_ty.as_str()) {
        ("i16", "float") => {
            s.push_str(&format!(
                "  %{t} = call float @krait_bf16_to_f32(i16 {v})\n"
            ));
            (format!("%{t}"), "float".into())
        }
        ("float", "i16") => {
            s.push_str(&format!(
                "  %{t} = call i16 @krait_f32_to_bf16(float {v})\n"
            ));
            (format!("%{t}"), "i16".into())
        }
        ("i8", "float") => {
            s.push_str(&format!("  %{t} = call float @krait_fp8_to_f32(i8 {v})\n"));
            (format!("%{t}"), "float".into())
        }
        ("float", "double") => {
            s.push_str(&format!("  %{t} = fpext float {v} to double\n"));
            (format!("%{t}"), "double".into())
        }
        ("double", "float") => {
            s.push_str(&format!("  %{t} = fptrunc double {v} to float\n"));
            (format!("%{t}"), "float".into())
        }
        (a, b) if a.starts_with('i') && b.starts_with('i') => {
            let unsigned = crate::llvm_types::int_is_unsigned(&operand_type(f, src));
            let op = crate::llvm_types::int_cast_op(a, b, unsigned);
            s.push_str(&format!("  %{t} = {op} {a} {v} to {b}\n"));
            (format!("%{t}"), b.into())
        }
        (a, "float") if a.starts_with('i') => {
            s.push_str(&format!("  %{t} = sitofp {a} {v} to float\n"));
            (format!("%{t}"), "float".into())
        }
        _ => {
            s.push_str(&format!("  %{t} = bitcast {from_ty} {v} to {to_ty}\n"));
            (format!("%{t}"), to_ty)
        }
    }
}

pub(crate) fn emit_operand(s: &mut String, f: &MirFn, op: &Operand, tmp: &mut u32) -> (String, String) {
    match op {
        Operand::ConstInt(n, ty) => (n.to_string(), llvm_ty(ty)),
        Operand::ConstFloat(v, ty) => (crate::llvm_types::llvm_float_typed(v, ty), llvm_ty(ty)),
        Operand::ConstBool(b) => (if *b { "1".into() } else { "0".into() }, "i1".into()),
        Operand::ConstStr(s) => crate::llvm_selfhost::const_str_ptr(s),
        Operand::Copy(place) => {
            let ty = place_ty(f, place);
            if ty == Type::Unit {
                return ("0".into(), "i32".into());
            }
            let ptr = place_ptr(s, f, place, tmp);
            let t = fresh(tmp);
            let lty = llvm_ty(&ty);
            s.push_str(&format!("  %{t} = load {lty}, ptr {ptr}\n"));
            (format!("%{t}"), lty)
        }
    }
}

fn place_ptr(s: &mut String, f: &MirFn, place: &Place, tmp: &mut u32) -> String {
    match place {
        Place::Local(id) => {
            let l = f.local(*id);
            if f.params.contains(id) {
                format!("%slot_{}", sanitize(&l.name))
            } else {
                format!("%{}", sanitize(&l.name))
            }
        }
        Place::Deref(id) => {
            let l = f.local(*id);
            let t = fresh(tmp);
            s.push_str(&format!("  %{t} = load ptr, ptr %{}\n", sanitize(&l.name)));
            format!("%{t}")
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
            let mut idx_val = "0".to_string();
            if let Some(first) = indices.first() {
                let (v, _) = emit_operand(s, f, first, tmp);
                idx_val = v;
            }
            // Flatten extra indices with dummy stride 1 if unknown.
            for extra in indices.iter().skip(1) {
                let (v, _) = emit_operand(s, f, extra, tmp);
                let t = fresh(tmp);
                s.push_str(&format!("  %{t} = add i64 {idx_val}, {v}\n"));
                idx_val = format!("%{t}");
            }
            let p = fresh(tmp);
            s.push_str(&format!(
                "  %{p} = getelementptr [{n} x {ety}], ptr {base_ptr}, i64 0, i64 {idx_val}\n"
            ));
            format!("%{p}")
        }
        Place::Field { base, index } => crate::llvm_struct::field_ptr(s, f, *base, *index, tmp),
    }
}

fn place_ty(f: &MirFn, place: &Place) -> Type {
    match place {
        Place::Local(id) | Place::Deref(id) => f.local(*id).ty.clone(),
        Place::Index { base, .. } => elem_ty(&f.local(*base).ty),
        Place::Field { base, index } => crate::llvm_struct::field_ty(f, *base, *index),
    }
}

fn elem_ty(ty: &Type) -> Type {
    match ty {
        Type::Array(e, _) | Type::Slice(e) => *e.clone(),
        Type::Tensor { elem, .. } => *elem.clone(),
        Type::Ref { inner, .. } => elem_ty(inner),
        other => other.clone(),
    }
}

fn array_info(ty: &Type) -> (i128, String) {
    match ty {
        Type::Array(e, n) => {
            let len = match n {
                krait_domain::types::ConstExpr::Lit(v) => *v,
                _ => 16,
            };
            (len, llvm_ty(e))
        }
        Type::Tensor { elem, shape } => {
            let mut n = 1i128;
            for d in &shape.dims {
                n *= match d {
                    krait_domain::types::Dim::Const(v) => *v,
                    _ => 4,
                };
            }
            (n, llvm_ty(elem))
        }
        Type::Ref { inner, .. } => array_info(inner),
        Type::Slice(e) => (16, llvm_ty(e)),
        other => (1, llvm_ty(other)),
    }
}

fn emit_term(s: &mut String, f: &MirFn, term: &Terminator, tmp: &mut u32) {
    match term {
        Terminator::Goto(b) => s.push_str(&format!("  br label %bb{}\n", b.0)),
        Terminator::Branch {
            cond,
            then_b,
            else_b,
        } => {
            let (c, ty) = emit_operand(s, f, cond, tmp);
            let bit = if ty == "i1" {
                c
            } else {
                let t = fresh(tmp);
                s.push_str(&format!("  %{t} = icmp ne {ty} {c}, 0\n"));
                format!("%{t}")
            };
            s.push_str(&format!(
                "  br i1 {bit}, label %bb{}, label %bb{}\n",
                then_b.0, else_b.0
            ));
        }
        Terminator::Return => {
            if f.ret == Type::Unit {
                s.push_str("  ret void\n");
            } else if let Some(ret) = f.locals.iter().find(|l| l.name == "_ret") {
                if f.ret == Type::Unit {
                    s.push_str("  ret void\n");
                } else {
                    let t = fresh(tmp);
                    let ty = llvm_ty(&f.ret);
                    s.push_str(&format!(
                        "  %{t} = load {ty}, ptr %{}\n",
                        sanitize(&ret.name)
                    ));
                    s.push_str(&format!("  ret {ty} %{t}\n"));
                }
            } else {
                s.push_str(&format!("  ret {} 0\n", llvm_ty(&f.ret)));
            }
        }
        Terminator::Unreachable => s.push_str("  unreachable\n"),
    }
}

fn emit_witness_stub(f: &MirFn) -> String {
    format!(
        "; compile-once generic witness table for {}\n@witness_{} = global %Witness zeroinitializer\n",
        f.name,
        sanitize(&f.name)
    )
}

fn emit_phase2_rvalue(
    s: &mut String,
    f: &MirFn,
    rv: &Rvalue,
    tmp: &mut u32,
) -> (String, String) {
    match rv {
        Rvalue::SimdCast { src, to, lanes } => {
            let (v, _) = emit_operand(s, f, src, tmp);
            emit_simd_cast(s, &v, &operand_type(f, src), to, *lanes, tmp)
        }
        Rvalue::SimdFromLanes { lanes } => {
            let parts: Vec<_> = lanes.iter().map(|l| emit_operand(s, f, l, tmp)).collect();
            let vty = parts.first().map(|p| p.1.clone()).unwrap_or_else(|| "i32".into());
            let simd_ty = Type::Simd {
                elem: Box::new(lane_type(&vty)),
                lanes: parts.len() as u32,
            };
            emit_simd_from_lanes(s, &parts, &simd_ty, tmp)
        }
        Rvalue::SimdDot { a, b, acc } => {
            let aa = emit_operand(s, f, a, tmp);
            let bb = emit_operand(s, f, b, tmp);
            let ac = emit_operand(s, f, acc, tmp);
            emit_simd_dot(s, (&aa.0, &aa.1), (&bb.0, &bb.1), (&ac.0, &ac.1), tmp)
        }
        Rvalue::SimdDotI8 { a, b, acc } => {
            let aa = emit_operand(s, f, a, tmp);
            let bb = emit_operand(s, f, b, tmp);
            let ac = emit_operand(s, f, acc, tmp);
            emit_simd_dot_i8(s, (&aa.0, &aa.1), (&bb.0, &bb.1), (&ac.0, &ac.1), tmp)
        }
        Rvalue::AtomicLoad { ptr, ordering } => {
            let (p, _) = emit_operand(s, f, ptr, tmp);
            emit_atomic_load(s, &p, *ordering, tmp)
        }
        Rvalue::AtomicStore {
            ptr,
            value,
            ordering,
        } => {
            let (p, _) = emit_operand(s, f, ptr, tmp);
            let (v, _) = emit_operand(s, f, value, tmp);
            emit_atomic_store(s, &p, &v, *ordering);
            ("0".into(), "i32".into())
        }
        Rvalue::AtomicRmw {
            ptr,
            value,
            ordering,
        } => {
            let (p, _) = emit_operand(s, f, ptr, tmp);
            let (v, _) = emit_operand(s, f, value, tmp);
            crate::llvm_phase2::emit_atomic_rmw(s, &p, &v, *ordering, tmp)
        }
        _ => ("0".into(), "i32".into()),
    }
}

fn operand_type(f: &MirFn, op: &Operand) -> Type {
    match op {
        Operand::Copy(Place::Local(id) | Place::Deref(id)) => f.local(*id).ty.clone(),
        Operand::Copy(Place::Index { base, .. }) => f.local(*base).ty.clone(),
        Operand::Copy(Place::Field { base, index }) => {
            crate::llvm_struct::field_ty(f, *base, *index)
        }
        Operand::ConstInt(_, ty) | Operand::ConstFloat(_, ty) => ty.clone(),
        Operand::ConstBool(_) => Type::Bool,
        Operand::ConstStr(_) => Type::Str,
    }
}

fn lane_type(llvm: &str) -> Type {
    match llvm {
        "float" => Type::Float(krait_domain::types::FloatTy::F32),
        "i8" => Type::Int(krait_domain::types::IntTy::I8),
        "i16" => Type::Float(krait_domain::types::FloatTy::Bf16),
        _ => Type::Int(krait_domain::types::IntTy::I32),
    }
}

fn infer_const_arg(f: &MirFn, args: &[Operand], _name: &str) -> Option<i128> {
    for a in args {
        if let Operand::Copy(Place::Local(id)) = a {
            let ty = &f.local(*id).ty;
            let inner = match ty {
                Type::Ref { inner, .. } => inner.as_ref(),
                other => other,
            };
            if let Type::Array(_, krait_domain::types::ConstExpr::Lit(n)) = inner {
                return Some(*n);
            }
            if let Type::Tensor { shape, .. } = inner {
                if let Some(krait_domain::types::Dim::Const(n)) = shape.dims.first() {
                    return Some(*n);
                }
            }
        }
    }
    None
}


#[cfg(test)]
mod tests {
    use krait_domain::TargetTriple;

    #[test]
    fn phase1_triples_are_configured() {
        for t in TargetTriple::PHASE1 {
            let layout = t.llvm_datalayout();
            assert!(!layout.is_empty());
            assert!(t.as_str().contains("linux") || t.as_str().contains("darwin"));
        }
        assert!(TargetTriple::PHASE1.contains(&TargetTriple::Aarch64Linux));
        assert!(TargetTriple::PHASE1.contains(&TargetTriple::Aarch64Macos));
    }
}
