use krait_domain::mir::*;
use krait_domain::types::Type;
use krait_domain::MirProgram;
use std::collections::BTreeSet;
use std::hash::{Hash, Hasher};

pub fn decls() -> String {
    let mut s = String::new();
    s.push_str("declare i64 @krait_str_len(ptr)\n");
    s.push_str("declare i8 @krait_str_byte(ptr, i64)\n");
    s.push_str("declare ptr @krait_read_file(ptr)\n");
    s.push_str("declare i32 @krait_write_file(ptr, ptr)\n");
    s.push_str("declare void @krait_print_i32(i32)\n");
    s.push_str("declare void @krait_print_str(ptr)\n");
    s.push_str("declare void @krait_eprint_str(ptr)\n");
    s.push_str("declare i32 @krait_file_ok(ptr)\n");
    s.push_str("declare ptr @krait_buf_new()\n");
    s.push_str("declare void @krait_buf_push(ptr, i8)\n");
    s.push_str("declare i64 @krait_buf_len(ptr)\n");
    s.push_str("declare i8 @krait_buf_byte(ptr, i64)\n");
    s.push_str("declare ptr @krait_buf_str(ptr)\n");
    s.push_str("declare void @krait_args_init(i32, ptr)\n");
    s.push_str("declare i64 @krait_arg_count()\n");
    s.push_str("declare ptr @krait_arg(i64)\n");
    s.push_str("declare i32 @krait_exec(ptr, ptr)\n");
    s
}

pub fn fn_sym(name: &str, crate_type: &str) -> String {
    if name == "main" && crate_type != "cdylib" {
        "krait_user_main".into()
    } else {
        crate::llvm_types::sanitize(name)
    }
}

pub fn emit_c_main() -> String {
    "define i32 @main(i32 %argc, ptr %argv) {\nentry:\n  call void @krait_args_init(i32 %argc, ptr %argv)\n  %r = call i32 @krait_user_main()\n  ret i32 %r\n}\n".into()
}

pub fn runtime_name(name: &str) -> Option<&'static str> {
    Some(match name {
        "str_len" => "krait_str_len",
        "str_byte" => "krait_str_byte",
        "read_file" => "krait_read_file",
        "write_file" => "krait_write_file",
        "print_i32" => "krait_print_i32",
        "print_str" => "krait_print_str",
        "eprint_str" => "krait_eprint_str",
        "file_ok" => "krait_file_ok",
        "buf_new" => "krait_buf_new",
        "buf_push" => "krait_buf_push",
        "buf_len" => "krait_buf_len",
        "buf_byte" => "krait_buf_byte",
        "buf_str" => "krait_buf_str",
        "arg_count" => "krait_arg_count",
        "arg" => "krait_arg",
        "exec" => "krait_exec",
        _ => return None,
    })
}

pub fn runtime_ret(name: &str) -> Option<&'static str> {
    Some(match name {
        "str_len" | "buf_len" | "arg_count" => "i64",
        "str_byte" | "buf_byte" => "i8",
        "read_file" | "buf_new" | "buf_str" | "arg" => "ptr",
        "write_file" | "exec" | "file_ok" => "i32",
        "print_i32" | "print_str" | "eprint_str" | "buf_push" => "void",
        _ => return None,
    })
}

pub fn emit_string_globals(program: &MirProgram) -> String {
    let mut out = String::new();
    for s in collect_strings(program) {
        out.push_str(&emit_one_string(&s));
    }
    out
}

pub fn const_str_ptr(s: &str) -> (String, String) {
    (format!("@{}", str_sym(s)), "ptr".into())
}

pub fn str_sym(s: &str) -> String {
    let mut h = std::collections::hash_map::DefaultHasher::new();
    s.hash(&mut h);
    format!(".krait_str_{:x}_{}", h.finish(), s.len())
}

fn collect_strings(program: &MirProgram) -> BTreeSet<String> {
    let mut out = BTreeSet::new();
    for f in &program.functions {
        for block in &f.blocks {
            for stmt in &block.stmts {
                collect_stmt(stmt, &mut out);
            }
            collect_term(&block.term, &mut out);
        }
    }
    out
}

fn collect_stmt(stmt: &MirStmt, out: &mut BTreeSet<String>) {
    match stmt {
        MirStmt::Assign { dest, rvalue, .. } => {
            collect_place(dest, out);
            collect_rvalue(rvalue, out);
        }
        MirStmt::Check { kind, .. } => collect_check(kind, out),
        _ => {}
    }
}

fn collect_check(kind: &CheckKind, out: &mut BTreeSet<String>) {
    match kind {
        CheckKind::Bounds { index, len } => {
            collect_operand(index, out);
            collect_operand(len, out);
        }
        CheckKind::Overflow { lhs, rhs, .. } => {
            collect_operand(lhs, out);
            collect_operand(rhs, out);
        }
        CheckKind::DivZero { rhs } => collect_operand(rhs, out),
        CheckKind::Nan { value } => collect_operand(value, out),
    }
}

fn collect_rvalue(rv: &Rvalue, out: &mut BTreeSet<String>) {
    match rv {
        Rvalue::Use(op) | Rvalue::UnaryNeg(op) | Rvalue::UnaryNot(op) | Rvalue::Len(op) => {
            collect_operand(op, out)
        }
        Rvalue::Binary { lhs, rhs, .. } => {
            collect_operand(lhs, out);
            collect_operand(rhs, out);
        }
        Rvalue::Cast { src, .. } | Rvalue::SimdCast { src, .. } => collect_operand(src, out),
        Rvalue::Call { args, .. }
        | Rvalue::Array(args)
        | Rvalue::Struct(args)
        | Rvalue::SimdFromLanes { lanes: args } => {
            for a in args {
                collect_operand(a, out);
            }
        }
        Rvalue::SimdDot { a, b, acc } | Rvalue::SimdDotI8 { a, b, acc } => {
            collect_operand(a, out);
            collect_operand(b, out);
            collect_operand(acc, out);
        }
        Rvalue::AtomicLoad { ptr, .. } => collect_operand(ptr, out),
        Rvalue::AtomicStore { ptr, value, .. } | Rvalue::AtomicRmw { ptr, value, .. } => {
            collect_operand(ptr, out);
            collect_operand(value, out);
        }
        Rvalue::Ref { place, .. } => collect_place(place, out),
        _ => {}
    }
}

fn collect_term(term: &Terminator, out: &mut BTreeSet<String>) {
    if let Terminator::Branch { cond, .. } = term {
        collect_operand(cond, out);
    }
}

fn collect_place(place: &Place, out: &mut BTreeSet<String>) {
    if let Place::Index { indices, .. } = place {
        for i in indices {
            collect_operand(i, out);
        }
    }
}

fn collect_operand(op: &Operand, out: &mut BTreeSet<String>) {
    match op {
        Operand::ConstStr(s) => {
            out.insert(s.clone());
        }
        Operand::Copy(place) => collect_place(place, out),
        _ => {}
    }
}

fn emit_one_string(s: &str) -> String {
    let mut bytes = Vec::with_capacity(8 + s.len() + 1);
    bytes.extend_from_slice(&(s.len() as u64).to_le_bytes());
    bytes.extend_from_slice(s.as_bytes());
    bytes.push(0);
    format!(
        "@{} = private constant [{} x i8] c\"{}\"\n",
        str_sym(s),
        bytes.len(),
        llvm_escape(&bytes)
    )
}

fn llvm_escape(bytes: &[u8]) -> String {
    let mut o = String::new();
    for b in bytes {
        match b {
            b'\\' => o.push_str("\\5C"),
            b'"' => o.push_str("\\22"),
            0x20..=0x7e => o.push(*b as char),
            _ => o.push_str(&format!("\\{b:02X}")),
        }
    }
    o
}

pub fn operand_is_str(ty: &Type) -> bool {
    matches!(ty, Type::Str)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn packed_string_constant_has_le_len_and_nul() {
        let ir = emit_one_string("krait");
        assert!(ir.contains("[14 x i8]"), "{ir}");
        assert!(ir.contains("\\05\\00\\00\\00\\00\\00\\00\\00krait\\00"), "{ir}");
    }

    #[test]
    fn runtime_names_cover_selfhost_builtins() {
        assert_eq!(runtime_name("str_len"), Some("krait_str_len"));
        assert_eq!(runtime_ret("print_i32"), Some("void"));
        assert_eq!(runtime_ret("read_file"), Some("ptr"));
        assert_eq!(runtime_name("buf_new"), Some("krait_buf_new"));
        assert_eq!(runtime_ret("buf_len"), Some("i64"));
        assert_eq!(runtime_ret("buf_push"), Some("void"));
        assert_eq!(runtime_name("buf_str"), Some("krait_buf_str"));
        assert_eq!(runtime_ret("buf_str"), Some("ptr"));
        assert_eq!(runtime_name("arg_count"), Some("krait_arg_count"));
        assert_eq!(runtime_ret("arg"), Some("ptr"));
        assert_eq!(runtime_name("exec"), Some("krait_exec"));
        assert_eq!(runtime_ret("exec"), Some("i32"));
        assert_eq!(runtime_name("eprint_str"), Some("krait_eprint_str"));
        assert_eq!(runtime_ret("eprint_str"), Some("void"));
        assert_eq!(runtime_name("file_ok"), Some("krait_file_ok"));
        assert_eq!(runtime_ret("file_ok"), Some("i32"));
        assert_eq!(fn_sym("main", "bin"), "krait_user_main");
        assert!(emit_c_main().contains("krait_args_init"));
    }
}
