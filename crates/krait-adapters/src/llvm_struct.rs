use crate::llvm::emit_operand;
use crate::llvm_types::{fresh, llvm_ty, sanitize};
use krait_domain::mir::*;
use krait_domain::types::Type;

pub fn field_ptr(
    s: &mut String,
    f: &MirFn,
    base: LocalId,
    index: u32,
    tmp: &mut u32,
) -> String {
    let l = f.local(base);
    let slot = if f.params.contains(&base) {
        format!("%slot_{}", sanitize(&l.name))
    } else {
        format!("%{}", sanitize(&l.name))
    };
    let (base_ptr, sty) = if let Type::Ref { inner, .. } = &l.ty {
        let t = fresh(tmp);
        s.push_str(&format!("  %{t} = load ptr, ptr {slot}\n"));
        (format!("%{t}"), llvm_ty(inner))
    } else {
        (slot, llvm_ty(&l.ty))
    };
    let p = fresh(tmp);
    s.push_str(&format!(
        "  %{p} = getelementptr {sty}, ptr {base_ptr}, i32 0, i32 {index}\n"
    ));
    format!("%{p}")
}

pub fn field_ty(f: &MirFn, base: LocalId, index: u32) -> Type {
    f.local(base)
        .ty
        .struct_fields()
        .and_then(|fs| fs.get(index as usize).map(|(_, t)| t.clone()))
        .unwrap_or_else(|| f.local(base).ty.clone())
}

pub fn emit_array(
    s: &mut String,
    f: &MirFn,
    elems: &[Operand],
    tmp: &mut u32,
) -> (String, String) {
    let t = fresh(tmp);
    let n = elems.len();
    let ety = elems
        .first()
        .map(|e| emit_operand(s, f, e, tmp).1)
        .unwrap_or_else(|| "i32".into());
    s.push_str(&format!("  %{t} = alloca [{n} x {ety}]\n"));
    for (i, e) in elems.iter().enumerate() {
        let (v, ty) = emit_operand(s, f, e, tmp);
        let p = fresh(tmp);
        s.push_str(&format!(
            "  %{p} = getelementptr [{n} x {ety}], ptr %{t}, i64 0, i64 {i}\n"
        ));
        s.push_str(&format!("  store {ty} {v}, ptr %{p}\n"));
    }
    (format!("%{t}"), "ptr".into())
}

pub fn emit_struct(
    s: &mut String,
    f: &MirFn,
    elems: &[Operand],
    tmp: &mut u32,
) -> (String, String) {
    let mut parts = Vec::new();
    for e in elems {
        parts.push(emit_operand(s, f, e, tmp));
    }
    let sty = parts
        .iter()
        .map(|(_, t)| t.as_str())
        .collect::<Vec<_>>()
        .join(", ");
    emit_struct_value(s, &parts, &format!("{{ {sty} }}"), tmp)
}

pub fn emit_struct_value(
    s: &mut String,
    elems: &[(String, String)],
    sty: &str,
    tmp: &mut u32,
) -> (String, String) {
    let slot = fresh(tmp);
    s.push_str(&format!("  %{slot} = alloca {sty}\n"));
    for (i, (v, ty)) in elems.iter().enumerate() {
        let p = fresh(tmp);
        s.push_str(&format!(
            "  %{p} = getelementptr {sty}, ptr %{slot}, i32 0, i32 {i}\n"
        ));
        s.push_str(&format!("  store {ty} {v}, ptr %{p}\n"));
    }
    let loaded = fresh(tmp);
    s.push_str(&format!("  %{loaded} = load {sty}, ptr %{slot}\n"));
    (format!("%{loaded}"), sty.to_string())
}

pub fn store_struct_fields(
    s: &mut String,
    dest_ptr: &str,
    sty: &str,
    elems: &[(String, String)],
    tmp: &mut u32,
) {
    for (i, (v, ty)) in elems.iter().enumerate() {
        let p = fresh(tmp);
        s.push_str(&format!(
            "  %{p} = getelementptr {sty}, ptr {dest_ptr}, i32 0, i32 {i}\n"
        ));
        s.push_str(&format!("  store {ty} {v}, ptr %{p}\n"));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use krait_domain::types::IntTy;

    #[test]
    fn llvm_struct_type_lists_fields() {
        let ty = Type::Struct {
            name: "Point".into(),
            fields: vec![
                ("x".into(), Type::Int(IntTy::I32)),
                ("y".into(), Type::Int(IntTy::I32)),
            ],
        };
        assert_eq!(llvm_ty(&ty), "{ i32, i32 }");
        assert_eq!(llvm_ty(&Type::Buf), "ptr");
    }
}
