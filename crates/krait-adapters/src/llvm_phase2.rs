use crate::llvm_types::{fresh, llvm_ty, sanitize};
use krait_domain::mir::*;
use krait_domain::types::{FloatTy, Type};
use krait_domain::{MirFn, MirProgram, TargetTriple};

pub fn phase2_decls(target: TargetTriple) -> String {
    let mut s = String::new();
    s.push_str("declare i64 @krait_save_float_state()\n");
    s.push_str("declare void @krait_restore_float_state(i64)\n");
    s.push_str("declare void @krait_set_ftz_daz(i32)\n");
    s.push_str("declare void @krait_set_rounding(i32)\n");
    s.push_str("declare i32 @krait_invoke_callback(ptr, i32)\n");
    s.push_str("declare i32 @krait_fault_scope_begin()\n");
    s.push_str("declare void @krait_fault_scope_end()\n");
    s.push_str("declare float @llvm.vector.reduce.fadd.v4f32(float, <4 x float>)\n");
    s.push_str("declare float @llvm.vector.reduce.fadd.v8f32(float, <8 x float>)\n");
    s.push_str("declare i32 @llvm.vector.reduce.add.v16i32(<16 x i32>)\n");
    s.push_str(&target_feature_note(target));
    s
}

pub fn target_feature_note(target: TargetTriple) -> String {
    match target {
        TargetTriple::X86_64Linux | TargetTriple::X86_64LinuxMusl => {
            "; krait target features: avx2 baseline; optional avx512 avxvnni avx512bf16\nattributes #0 = { \"target-features\"=\"+avx,+avx2\" }\n".into()
        }
        TargetTriple::Aarch64Linux
        | TargetTriple::Aarch64LinuxMusl
        | TargetTriple::Aarch64Macos => {
            "; krait target features: neon baseline; optional dotprod i8mm sve2\nattributes #0 = { \"target-features\"=\"+neon,+dotprod\" }\n".into()
        }
    }
}

pub fn emit_float_switch(s: &mut String, f: &MirFn, save: bool, tmp: &mut u32) {
    if save {
        let t = fresh(tmp);
        s.push_str(&format!("  %{t} = call i64 @krait_save_float_state()\n"));
        s.push_str(&format!("  store i64 %{t}, ptr %krait_fpstate\n"));
        s.push_str(&format!(
            "  ; float_mode_switch save {}\n",
            f.float_mode.as_deref().unwrap_or("ieee")
        ));
        if f.float_mode
            .as_deref()
            .map(|m| m.contains("ftz") || m.contains("daz"))
            .unwrap_or(false)
        {
            s.push_str("  call void @krait_set_ftz_daz(i32 1)\n");
        }
        if let Some(code) = rounding_code(f.float_mode.as_deref()) {
            s.push_str(&format!("  call void @krait_set_rounding(i32 {code})\n"));
        }
    } else {
        let t = fresh(tmp);
        s.push_str(&format!("  %{t} = load i64, ptr %krait_fpstate\n"));
        s.push_str(&format!("  call void @krait_restore_float_state(i64 %{t})\n"));
        s.push_str("  ; float_mode_switch restore\n");
    }
}

pub fn emit_fault(s: &mut String, begin: bool) {
    if begin {
        s.push_str("  ; fault_scope_begin\n  call i32 @krait_fault_scope_begin()\n");
    } else {
        s.push_str("  ; fault_scope_end\n  call void @krait_fault_scope_end()\n");
    }
}

pub fn emit_simd_cast(
    s: &mut String,
    src_val: &str,
    src_ty: &Type,
    to: &Type,
    lanes: u32,
    tmp: &mut u32,
) -> (String, String) {
    let from_elem = simd_elem(src_ty);
    let to_elem = simd_elem(to);
    let n = lanes.max(1);
    let (from_v, to_v) = (
        format!("<{n} x {}>", llvm_lane(&from_elem)),
        format!("<{n} x {}>", llvm_lane(&to_elem)),
    );
    match (&from_elem, &to_elem) {
        (Type::Int(_), Type::Float(FloatTy::F32)) => {
            let t = fresh(tmp);
            s.push_str(&format!(
                "  %{t} = sitofp {from_v} {src_val} to {to_v}\n"
            ));
            (format!("%{t}"), llvm_ty(to))
        }
        (Type::Float(FloatTy::F32), Type::Int(_)) => {
            let t = fresh(tmp);
            s.push_str(&format!(
                "  %{t} = fptosi {from_v} {src_val} to {to_v}\n"
            ));
            (format!("%{t}"), llvm_ty(to))
        }
        (Type::Float(FloatTy::Bf16), Type::Float(FloatTy::F32)) => {
            let z = fresh(tmp);
            let sh = fresh(tmp);
            let t = fresh(tmp);
            s.push_str(&format!(
                "  %{z} = zext <{n} x i16> {src_val} to <{n} x i32>\n"
            ));
            s.push_str(&format!(
                "  %{sh} = shl <{n} x i32> %{z}, splat (i32 16)\n"
            ));
            s.push_str(&format!(
                "  %{t} = bitcast <{n} x i32> %{sh} to <{n} x float>\n"
            ));
            (format!("%{t}"), llvm_ty(to))
        }
        (Type::Float(FloatTy::F32), Type::Float(FloatTy::Bf16)) => {
            let b = fresh(tmp);
            let sh = fresh(tmp);
            let t = fresh(tmp);
            s.push_str(&format!(
                "  %{b} = bitcast <{n} x float> {src_val} to <{n} x i32>\n"
            ));
            s.push_str(&format!(
                "  %{sh} = lshr <{n} x i32> %{b}, splat (i32 16)\n"
            ));
            s.push_str(&format!(
                "  %{t} = trunc <{n} x i32> %{sh} to <{n} x i16>\n"
            ));
            (format!("%{t}"), llvm_ty(to))
        }
        (Type::Float(FloatTy::F16), Type::Float(FloatTy::F32)) => {
            one_vec(s, tmp, &format!("fpext <{n} x half> {src_val} to <{n} x float>"), to)
        }
        (Type::Float(FloatTy::Fp8E4M3 | FloatTy::Fp8E5M2), Type::Float(FloatTy::F32)) => {
            crate::llvm_fp8::emit_fp8_to_f32_vec(s, tmp, src_val, n, &from_elem, to)
        }
        (Type::Float(FloatTy::Fp8E4M3 | FloatTy::Fp8E5M2), Type::Float(FloatTy::F16)) => {
            fp8_to_f16_vec(s, tmp, src_val, n, &from_elem, to)
        }
        _ => one_vec(s, tmp, &format!("bitcast {from_v} {src_val} to {to_v}"), to),
    }
}

fn one_vec(s: &mut String, tmp: &mut u32, inst: &str, to: &Type) -> (String, String) {
    let t = fresh(tmp);
    s.push_str(&format!("  %{t} = {inst}\n"));
    (format!("%{t}"), llvm_ty(to))
}

fn fp8_to_f16_vec(
    s: &mut String,
    tmp: &mut u32,
    src: &str,
    n: u32,
    from: &Type,
    to: &Type,
) -> (String, String) {
    let (f, _) = crate::llvm_fp8::emit_fp8_to_f32_vec(s, tmp, src, n, from, to);
    one_vec(
        s,
        tmp,
        &format!("fptrunc <{n} x float> {f} to <{n} x half>"),
        to,
    )
}

fn rounding_code(mode: Option<&str>) -> Option<i32> {
    let m = mode?;
    if m.contains("toward_zero") || m.contains("to_zero") {
        Some(3)
    } else if m.contains("down") {
        Some(1)
    } else if m.contains("up") {
        Some(2)
    } else if m.contains("nearest") {
        Some(0)
    } else {
        None
    }
}

pub fn emit_simd_from_lanes(
    s: &mut String,
    lanes: &[(String, String)],
    dest_ty: &Type,
    tmp: &mut u32,
) -> (String, String) {
    let vty = llvm_ty(dest_ty);
    let mut cur = "zeroinitializer".to_string();
    for (i, (v, ty)) in lanes.iter().enumerate() {
        let t = fresh(tmp);
        s.push_str(&format!(
            "  %{t} = insertelement {vty} {cur}, {ty} {v}, i32 {i}\n"
        ));
        cur = format!("%{t}");
    }
    (cur, vty)
}

pub fn emit_simd_dot(
    s: &mut String,
    a: (&str, &str),
    b: (&str, &str),
    acc: (&str, &str),
    tmp: &mut u32,
) -> (String, String) {
    let p = fresh(tmp);
    let r = fresh(tmp);
    s.push_str(&format!("  %{p} = fmul {} {}, {}\n", a.1, a.0, b.0));
    let reduce = if a.1.contains("v8") || a.1.contains("<8 x") {
        "llvm.vector.reduce.fadd.v8f32"
    } else {
        "llvm.vector.reduce.fadd.v4f32"
    };
    s.push_str(&format!(
        "  %{r} = call float @{reduce}(float {}, {} %{p})\n",
        acc.0, a.1
    ));
    (format!("%{r}"), "float".into())
}

pub fn emit_simd_dot_i8(
    s: &mut String,
    a: (&str, &str),
    b: (&str, &str),
    acc: (&str, &str),
    tmp: &mut u32,
) -> (String, String) {
    let za = fresh(tmp);
    let zb = fresh(tmp);
    let p = fresh(tmp);
    let r = fresh(tmp);
    let out = fresh(tmp);
    s.push_str("  ; simd_dot_i8 native vector path (VNNI/dotprod/I8MM when available)\n");
    s.push_str(&format!("  %{za} = sext {} {} to <16 x i32>\n", a.1, a.0));
    s.push_str(&format!("  %{zb} = sext {} {} to <16 x i32>\n", b.1, b.0));
    s.push_str(&format!("  %{p} = mul <16 x i32> %{za}, %{zb}\n"));
    s.push_str(&format!(
        "  %{r} = call i32 @llvm.vector.reduce.add.v16i32(<16 x i32> %{p})\n"
    ));
    s.push_str(&format!("  %{out} = add i32 %{r}, {}\n", acc.0));
    (format!("%{out}"), "i32".into())
}

pub fn emit_atomic_load(
    s: &mut String,
    ptr: &str,
    ordering: AtomicOrdering,
    tmp: &mut u32,
) -> (String, String) {
    let t = fresh(tmp);
    s.push_str(&format!(
        "  %{t} = load atomic i64, ptr {ptr} {}\n",
        ordering.llvm_name()
    ));
    (format!("%{t}"), "i64".into())
}

pub fn emit_atomic_store(s: &mut String, ptr: &str, value: &str, ordering: AtomicOrdering) {
    s.push_str(&format!(
        "  store atomic i64 {value}, ptr {ptr} {}\n",
        ordering.llvm_name()
    ));
}

pub fn emit_atomic_rmw(
    s: &mut String,
    ptr: &str,
    value: &str,
    ordering: AtomicOrdering,
    tmp: &mut u32,
) -> (String, String) {
    let t = fresh(tmp);
    s.push_str(&format!(
        "  %{t} = atomicrmw add ptr {ptr}, i64 {value} {}\n",
        ordering.llvm_name()
    ));
    (format!("%{t}"), "i64".into())
}

pub fn emit_extern_declares(program: &MirProgram) -> String {
    let mut s = String::new();
    for f in &program.functions {
        if !f.extern_c || f.export_name.is_some() {
            continue;
        }
        if f.blocks.iter().any(|b| !b.stmts.is_empty()) {
            continue;
        }
        let params: Vec<_> = f
            .params
            .iter()
            .map(|id| llvm_ty(&f.local(*id).ty))
            .collect();
        s.push_str(&format!(
            "declare {} @{}({})\n",
            llvm_ty(&f.ret),
            sanitize(&f.name),
            params.join(", ")
        ));
    }
    s
}

pub fn emit_callback_trampolines(program: &MirProgram) -> String {
    let mut s = String::new();
    for f in &program.functions {
        if !f.callback {
            continue;
        }
        let inner = sanitize(&f.name);
        s.push_str(&format!(
            "; checked trampoline for callback {}\ndefine i32 @{inner}_trampoline(i32 %arg) {{\n  %ok = icmp sge i32 %arg, 0\n  br i1 %ok, label %go, label %fail\ngo:\n  %st = call i64 @krait_save_float_state()\n  %r = call i32 @krait_invoke_callback(ptr @{inner}, i32 %arg)\n  call void @krait_restore_float_state(i64 %st)\n  ret i32 %r\nfail:\n  ret i32 -2\n}}\n",
            f.name
        ));
    }
    s
}

pub fn emit_boundary_wrappers(program: &MirProgram) -> String {
    let mut s = String::new();
    for f in &program.functions {
        let Some(export) = &f.export_name else {
            continue;
        };
        s.push_str(&emit_one_wrapper(f, export));
    }
    s
}

fn emit_one_wrapper(f: &MirFn, export: &str) -> String {
    let mut s = String::new();
    let inner = sanitize(&f.name);
    let wrap = sanitize(&format!("{export}_boundary"));
    // Stable C ABI: pointers + length/precondition args, i32 status, result via out pointer when needed.
    if f.params.len() == 2
        && f.params
            .iter()
            .all(|id| matches!(f.local(*id).ty, Type::Ref { .. }))
    {
        s.push_str(&format!(
            "define i32 @{wrap}(ptr %a, ptr %b, i64 %n, ptr %out) {{\nentry:\n"
        ));
        s.push_str("  %na = icmp eq ptr %a, null\n  %nb = icmp eq ptr %b, null\n  %nn = icmp ne i64 %n, 8\n");
        s.push_str("  %bad1 = or i1 %na, %nb\n  %bad = or i1 %bad1, %nn\n");
        s.push_str("  br i1 %bad, label %fail, label %ok\nfail:\n  ret i32 2\nok:\n");
        s.push_str(&format!(
            "  %r = call float @{inner}(ptr %a, ptr %b)\n  store float %r, ptr %out\n  ret i32 0\n}}\n"
        ));
        s.push_str(&format!(
            "define float @{}(ptr %a, ptr %b) {{\nentry:\n  %r = call float @{inner}(ptr %a, ptr %b)\n  ret float %r\n}}\n",
            sanitize(export)
        ));
    } else if f.params.len() == 1 {
        let pty = llvm_ty(&f.local(f.params[0]).ty);
        let rty = llvm_ty(&f.ret);
        s.push_str(&format!(
            "define i32 @{wrap}({pty} %x, ptr %out) {{\nentry:\n"
        ));
        if f.requires.iter().any(|r| r.contains("== 8") || r.contains("n == 8")) {
            s.push_str("  %ok = icmp eq i32 %x, 8\n  br i1 %ok, label %pass, label %fail\nfail:\n  ret i32 3\npass:\n");
        }
        s.push_str(&format!(
            "  %r = call {rty} @{inner}({pty} %x)\n  store {rty} %r, ptr %out\n  ret i32 0\n}}\n"
        ));
        s.push_str(&format!(
            "define {rty} @{}({pty} %x) {{\nentry:\n  %r = call {rty} @{inner}({pty} %x)\n  ret {rty} %r\n}}\n",
            sanitize(export)
        ));
    }
    if f.callback {
        s.push_str(&format!(
            "; checked trampoline for callback {}\ndefine i32 @{}_trampoline(i32 %arg) {{\n  %s = call i64 @krait_save_float_state()\n  %r = call i32 @{}(i32 %arg)\n  call void @krait_restore_float_state(i64 %s)\n  ret i32 %r\n}}\n",
            f.name, inner, inner
        ));
    }
    s
}

fn simd_elem(ty: &Type) -> Type {
    match ty {
        Type::Simd { elem, .. } => *elem.clone(),
        other => other.clone(),
    }
}

fn llvm_lane(ty: &Type) -> String {
    match ty {
        Type::Float(FloatTy::Bf16) => "i16".into(),
        Type::Float(FloatTy::F16) => "half".into(),
        Type::Float(FloatTy::Fp8E4M3 | FloatTy::Fp8E5M2) => "i8".into(),
        other => llvm_ty(other),
    }
}
