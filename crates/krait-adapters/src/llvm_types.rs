use krait_domain::ast::BinOp;
use krait_domain::types::{FloatTy, IntTy, Type};

pub fn llvm_ty(ty: &Type) -> String {
    match ty {
        Type::Bool => "i1".into(),
        Type::Int(IntTy::I8 | IntTy::U8) => "i8".into(),
        Type::Int(IntTy::I16 | IntTy::U16) => "i16".into(),
        Type::Int(IntTy::I32 | IntTy::U32) => "i32".into(),
        Type::Int(_) => "i64".into(),
        Type::Float(FloatTy::F32) => "float".into(),
        Type::Float(FloatTy::F64) => "double".into(),
        Type::Float(FloatTy::F16 | FloatTy::Bf16) => "i16".into(),
        Type::Float(FloatTy::Fp8E4M3 | FloatTy::Fp8E5M2) => "i8".into(),
        Type::Ref { .. }
        | Type::Slice(_)
        | Type::Ptr { .. }
        | Type::Str
        | Type::Buf
        | Type::DeviceTensor { .. } => "ptr".into(),
        Type::Enum(_) => "i32".into(),
        Type::Struct { fields, .. } => {
            let fs: Vec<_> = fields.iter().map(|(_, t)| llvm_ty(t)).collect();
            format!("{{ {} }}", fs.join(", "))
        }
        Type::Array(e, n) => {
            let len = match n {
                krait_domain::types::ConstExpr::Lit(v) => *v,
                _ => 16,
            };
            format!("[{len} x {}]", llvm_ty(e))
        }
        Type::Tensor { elem, shape } => {
            let mut n = 1i128;
            for d in &shape.dims {
                n *= match d {
                    krait_domain::types::Dim::Const(v) => *v,
                    _ => 4,
                };
            }
            format!("[{n} x {}]", llvm_ty(elem))
        }
        Type::Simd { elem, lanes } => format!("<{lanes} x {}>", llvm_scalar(elem)),
        Type::Unit => "void".into(),
        _ => "i64".into(),
    }
}

fn int_width(llvm: &str) -> Option<u32> {
    match llvm {
        "i1" => Some(1),
        "i8" => Some(8),
        "i16" => Some(16),
        "i32" => Some(32),
        "i64" => Some(64),
        _ => None,
    }
}

/// LLVM integer cast opcode: trunc when narrowing, zext for unsigned/bool
/// widening, sext for signed widening.
pub fn int_cast_op(from: &str, to: &str, unsigned: bool) -> &'static str {
    match (int_width(from), int_width(to)) {
        (Some(a), Some(b)) if b < a => "trunc",
        (Some(a), Some(b)) if b > a && unsigned => "zext",
        (Some(_), Some(_)) => "sext",
        _ => "sext",
    }
}

pub fn coerce_llvm_int(
    s: &mut String,
    val: &str,
    from: &str,
    to: &str,
    tmp: &mut u32,
) -> String {
    if from == to || int_width(from).is_none() || int_width(to).is_none() {
        return val.to_string();
    }
    let unsigned = from == "i1" || from == "i8" || from == "i64";
    let op = int_cast_op(from, to, unsigned);
    let t = fresh(tmp);
    s.push_str(&format!("  %{t} = {op} {from} {val} to {to}\n"));
    format!("%{t}")
}

pub fn int_is_unsigned(ty: &Type) -> bool {
    match ty {
        Type::Bool => true,
        Type::Int(i) => !i.signed(),
        _ => false,
    }
}

pub fn llvm_scalar(ty: &Type) -> String {
    match ty {
        Type::Float(FloatTy::F16) => "half".into(),
        Type::Float(FloatTy::Bf16) => "i16".into(),
        other => llvm_ty(other),
    }
}

pub fn llvm_float(v: &str) -> String {
    llvm_float_typed(v, &Type::Float(FloatTy::F64))
}

/// LLVM rejects decimal float literals that are not exact in the destination
/// type. Emit the IEEE hex encoding instead: f32 values use the widened f64 bits.
pub fn llvm_float_typed(v: &str, ty: &Type) -> String {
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

pub fn bin_inst(op: BinOp, ty: &str) -> &'static str {
    let fp = ty == "float" || ty == "double" || ty == "half";
    match (op, fp) {
        (BinOp::Add, true) => "fadd",
        (BinOp::Sub, true) => "fsub",
        (BinOp::Mul, true) => "fmul",
        (BinOp::Div, true) => "fdiv",
        (BinOp::Add, false) => "add",
        (BinOp::Sub, false) => "sub",
        (BinOp::Mul, false) => "mul",
        (BinOp::Div, false) => "sdiv",
        (BinOp::Rem, false) => "srem",
        (BinOp::Eq, true) => "fcmp oeq",
        (BinOp::Ne, true) => "fcmp one",
        (BinOp::Lt, true) => "fcmp olt",
        (BinOp::Le, true) => "fcmp ole",
        (BinOp::Gt, true) => "fcmp ogt",
        (BinOp::Ge, true) => "fcmp oge",
        (BinOp::Eq, false) => "icmp eq",
        (BinOp::Ne, false) => "icmp ne",
        (BinOp::Lt, false) => "icmp slt",
        (BinOp::Le, false) => "icmp sle",
        (BinOp::Gt, false) => "icmp sgt",
        (BinOp::Ge, false) => "icmp sge",
        (BinOp::And, _) => "and",
        (BinOp::Or, _) => "or",
        _ => "add",
    }
}

pub fn sanitize(s: &str) -> String {
    let mut o: String = s
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '_' })
        .collect();
    if o.chars()
        .next()
        .map(|c| c.is_ascii_digit())
        .unwrap_or(false)
    {
        o.insert(0, 'v');
    }
    o
}

pub fn fresh(tmp: &mut u32) -> u32 {
    *tmp += 1;
    *tmp
}

pub fn call_ret_ty(name: &str) -> String {
    match name {
        "scale_f32" | "simd_dot" => "float".into(),
        "simd_dot_i8" | "add" | "at" | "get" | "main" => "i32".into(),
        "atomic_load_relaxed" | "atomic_load_acquire" | "atomic_load_seqcst" | "str_len"
        | "krait_str_len" => "i64".into(),
        "str_byte" | "krait_str_byte" => "i8".into(),
        "read_file" | "krait_read_file" => "ptr".into(),
        "matmul_bf16" | "atomic_store_relaxed" | "atomic_store_release" | "fault_scope_begin"
        | "fault_scope_end" | "print_i32" | "print_str" | "krait_print_i32" | "krait_print_str" => {
            "void".into()
        }
        _ => "i32".into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn llvm_ty_str_is_ptr_and_enum_is_i32() {
        assert_eq!(llvm_ty(&Type::Str), "ptr");
        assert_eq!(llvm_ty(&Type::Enum("Kind".into())), "i32");
    }

    #[test]
    fn integer_cast_opcodes_trunc_zext_sext() {
        assert_eq!(int_cast_op("i64", "i8", true), "trunc");
        assert_eq!(int_cast_op("i32", "i8", false), "trunc");
        assert_eq!(int_cast_op("i8", "i64", true), "zext");
        assert_eq!(int_cast_op("i8", "i32", false), "sext");
        assert_eq!(int_cast_op("i1", "i32", true), "zext");
        assert!(int_is_unsigned(&Type::Int(krait_domain::types::IntTy::U8)));
        assert!(int_is_unsigned(&Type::Bool));
        assert!(!int_is_unsigned(&Type::Int(krait_domain::types::IntTy::I32)));
    }

    #[test]
    fn coerce_llvm_int_truncates_wider_operand() {
        let mut s = String::new();
        let mut tmp = 0;
        let v = coerce_llvm_int(&mut s, "%5", "i64", "i32", &mut tmp);
        assert_eq!(v, "%1");
        assert!(s.contains("trunc i64 %5 to i32"), "{s}");
    }

    #[test]
    fn selfhost_builtin_return_types() {
        assert_eq!(call_ret_ty("krait_str_len"), "i64");
        assert_eq!(call_ret_ty("krait_read_file"), "ptr");
        assert_eq!(call_ret_ty("krait_print_i32"), "void");
    }

    #[test]
    fn llvm_float_emits_hex_for_inexact_f32() {
        let hex = llvm_float_typed("0.1", &Type::Float(FloatTy::F32));
        assert_eq!(hex, "0x3FB99999A0000000");
        let ir = format!("define float @t() {{\n  ret float {hex}\n}}\n");
        std::fs::write("/tmp/krait-float-hex.ll", ir).unwrap();
        let status = std::process::Command::new("clang")
            .args(["-c", "/tmp/krait-float-hex.ll", "-o", "/tmp/krait-float-hex.o"])
            .status()
            .unwrap();
        assert!(status.success());
    }
}
