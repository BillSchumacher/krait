use krait_domain::ast::*;
use krait_domain::Diagnostic;
use std::collections::HashSet;

/// Collect function names and reject duplicates / unknown calls later in typeck.
pub fn resolve_program(program: &Program) -> Result<HashSet<String>, Vec<Diagnostic>> {
    let mut names = HashSet::new();
    let mut diags = Vec::new();
    for item in &program.items {
        match item {
            Item::Fn(f) => {
                if !names.insert(f.name.clone()) {
                    diags.push(Diagnostic::error(
                        "K0101",
                        &f.name,
                        &f.span,
                        format!("duplicate function `{}`", f.name),
                    ));
                }
            }
            Item::Extern(block) => {
                for f in &block.functions {
                    names.insert(f.name.clone());
                }
            }
            Item::Struct(_) | Item::Enum(_) | Item::Mod(_) | Item::Use(_) => {}
        }
    }
    for b in [
        "print_i32",
        "abort",
        "simd_dot",
        "simd_dot_i8",
        "atomic_load_relaxed",
        "atomic_load_acquire",
        "atomic_load_seqcst",
        "atomic_store_relaxed",
        "atomic_store_release",
        "atomic_store_seqcst",
        "atomic_fetch_add_relaxed",
        "atomic_fetch_add_acquire",
        "atomic_fetch_add_release",
        "atomic_fetch_add_acqrel",
        "atomic_fetch_add_seqcst",
        "fault_scope_begin",
        "fault_scope_end",
        "str_len",
        "str_byte",
        "read_file",
        "write_file",
        "print_i32",
        "print_str",
        "eprint_str",
        "file_ok",
        "buf_new",
        "buf_push",
        "buf_len",
        "buf_byte",
        "buf_str",
        "arg_count",
        "arg",
        "exec",
    ] {
        names.insert(b.into());
    }
    if diags.is_empty() {
        Ok(names)
    } else {
        Err(diags)
    }
}

pub fn resolve_block_names(
    block: &Block,
    locals: &mut HashSet<String>,
    fns: &HashSet<String>,
    diags: &mut Vec<Diagnostic>,
    fname: &str,
) {
    for stmt in &block.stmts {
        match stmt {
            Stmt::Let {
                name, init, span, ..
            } => {
                resolve_expr_names(init, locals, fns, diags, fname);
                locals.insert(name.clone());
                let _ = span;
            }
            Stmt::Assign { target, value, .. } => {
                resolve_expr_names(target, locals, fns, diags, fname);
                resolve_expr_names(value, locals, fns, diags, fname);
            }
            Stmt::Expr(e) => resolve_expr_names(e, locals, fns, diags, fname),
            Stmt::While { cond, body, .. } => {
                resolve_expr_names(cond, locals, fns, diags, fname);
                let mut inner = locals.clone();
                resolve_block_names(body, &mut inner, fns, diags, fname);
            }
            Stmt::For {
                var,
                start,
                end,
                body,
                ..
            } => {
                resolve_expr_names(start, locals, fns, diags, fname);
                resolve_expr_names(end, locals, fns, diags, fname);
                let mut inner = locals.clone();
                inner.insert(var.clone());
                resolve_block_names(body, &mut inner, fns, diags, fname);
            }
            Stmt::Return { value, .. } => {
                if let Some(v) = value {
                    resolve_expr_names(v, locals, fns, diags, fname);
                }
            }
        }
    }
    if let Some(t) = &block.tail {
        resolve_expr_names(t, locals, fns, diags, fname);
    }
}

fn resolve_expr_names(
    expr: &Expr,
    locals: &HashSet<String>,
    fns: &HashSet<String>,
    diags: &mut Vec<Diagnostic>,
    fname: &str,
) {
    match &expr.kind {
        ExprKind::Ident(n) => {
            if !locals.contains(n) && !fns.contains(n) && n != "result" {
                diags.push(Diagnostic::error(
                    "K0102",
                    fname,
                    &expr.span,
                    format!("unresolved name `{n}`"),
                ));
            }
        }
        ExprKind::Unary { expr, .. } | ExprKind::Cast { expr, .. } | ExprKind::Ref { expr, .. } => {
            resolve_expr_names(expr, locals, fns, diags, fname);
        }
        ExprKind::Binary { lhs, rhs, .. } => {
            resolve_expr_names(lhs, locals, fns, diags, fname);
            resolve_expr_names(rhs, locals, fns, diags, fname);
        }
        ExprKind::Call { callee, args } => {
            resolve_expr_names(callee, locals, fns, diags, fname);
            for a in args {
                resolve_expr_names(a, locals, fns, diags, fname);
            }
        }
        ExprKind::Method { recv, args, .. } => {
            resolve_expr_names(recv, locals, fns, diags, fname);
            for a in args {
                resolve_expr_names(a, locals, fns, diags, fname);
            }
        }
        ExprKind::Index { base, indices } => {
            resolve_expr_names(base, locals, fns, diags, fname);
            for i in indices {
                resolve_expr_names(i, locals, fns, diags, fname);
            }
        }
        ExprKind::Field { base, .. } => resolve_expr_names(base, locals, fns, diags, fname),
        ExprKind::Array(es) => {
            for e in es {
                resolve_expr_names(e, locals, fns, diags, fname);
            }
        }
        ExprKind::If {
            cond,
            then_b,
            else_b,
        } => {
            resolve_expr_names(cond, locals, fns, diags, fname);
            let mut t = locals.clone();
            resolve_block_names(then_b, &mut t, fns, diags, fname);
            if let Some(e) = else_b {
                let mut t = locals.clone();
                resolve_block_names(e, &mut t, fns, diags, fname);
            }
        }
        ExprKind::Block(b) => {
            let mut t = locals.clone();
            resolve_block_names(b, &mut t, fns, diags, fname);
        }
        ExprKind::EnumLit { .. } => {}
        ExprKind::StructLit { fields, .. } => {
            for (_, e) in fields {
                resolve_expr_names(e, locals, fns, diags, fname);
            }
        }
        ExprKind::Match { scrutinee, arms } => {
            resolve_expr_names(scrutinee, locals, fns, diags, fname);
            for arm in arms {
                resolve_expr_names(&arm.body, locals, fns, diags, fname);
            }
        }
        ExprKind::Forall { vars, body } => {
            let mut t = locals.clone();
            for (n, s, e) in vars {
                resolve_expr_names(s, locals, fns, diags, fname);
                resolve_expr_names(e, locals, fns, diags, fname);
                t.insert(n.clone());
            }
            resolve_expr_names(body, &t, fns, diags, fname);
        }
        ExprKind::Int(_) | ExprKind::Float(_) | ExprKind::Bool(_) | ExprKind::Str(_) => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parser::parse_source;

    #[test]
    fn unresolved_name_is_error() {
        let p = parse_source("t.kr", "fn f() -> i32 { x }").unwrap();
        let fns = resolve_program(&p).unwrap();
        let mut locals = HashSet::new();
        let mut diags = Vec::new();
        if let Item::Fn(f) = &p.items[0] {
            resolve_block_names(&f.body, &mut locals, &fns, &mut diags, &f.name);
        }
        assert!(!diags.is_empty());
    }
}
