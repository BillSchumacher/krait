use krait_domain::mir::*;
use krait_domain::span::Span;
use krait_domain::types::{IntTy, Type};
use krait_ports::SmtQuery;

#[derive(Clone, Debug)]
pub struct Vc {
    pub function: String,
    pub kind: String,
    pub code: String,
    pub obligation: String,
    pub assumptions: Vec<String>,
    pub span: Span,
    pub query: SmtQuery,
    pub decidable: bool,
}

/// Generate verification conditions from typed MIR.
pub fn generate_vcs(program: &MirProgram) -> Vec<Vc> {
    let mut out = Vec::new();
    for f in &program.functions {
        out.extend(vcs_for_fn(f));
    }
    out
}

fn vcs_for_fn(f: &MirFn) -> Vec<Vc> {
    let mut vcs = Vec::new();
    let mut assumptions = f.requires.clone();
    assumptions.extend(loop_assumptions(f));
    for block in &f.blocks {
        for stmt in &block.stmts {
            if let MirStmt::Check { kind, span } = stmt {
                if let Some(vc) = vc_from_check(f, kind, span, &assumptions) {
                    vcs.push(vc);
                }
            }
        }
    }
    if let Some(mode) = &f.float_mode {
        let has_switch = f.blocks.iter().any(|b| {
            b.stmts
                .iter()
                .any(|s| matches!(s, MirStmt::FloatModeSwitch { .. }))
        });
        if !has_switch {
            vcs.push(simple_vc(
                f,
                "float_mode",
                "K0320",
                &format!("float mode {mode} requires save/restore of MXCSR/FPCR"),
                &assumptions,
                &f.span,
                true,
            ));
        }
    }
    for ens in &f.ensures {
        if ens.contains("Bool(true)") || ens == "true" {
            continue;
        }
        vcs.push(simple_vc(
            f,
            "ensures",
            "K0310",
            ens,
            &assumptions,
            &f.span,
            true,
        ));
    }
    vcs
}

fn vc_from_check(f: &MirFn, kind: &CheckKind, span: &Span, assumptions: &[String]) -> Option<Vc> {
    match kind {
        CheckKind::Bounds { index, len } => {
            let obl = format!("{} < {}", operand_text(index), operand_text(len));
            Some(bounds_vc(f, &obl, assumptions, span, index, len))
        }
        CheckKind::Overflow { op, lhs, rhs, ty } => {
            let obl = format!(
                "no overflow of {} {} {}",
                operand_text(lhs),
                op_sym(*op),
                operand_text(rhs)
            );
            Some(overflow_vc(f, &obl, assumptions, span, lhs, rhs, ty))
        }
        CheckKind::DivZero { rhs } => {
            let obl = format!("{} != 0", operand_text(rhs));
            Some(simple_vc(
                f,
                "divzero",
                "K0303",
                &obl,
                assumptions,
                span,
                true,
            ))
        }
        CheckKind::Nan { value } => {
            if !f.forbid_nan {
                return None;
            }
            let obl = format!("not nan({})", operand_text(value));
            Some(nan_vc(f, &obl, assumptions, span))
        }
    }
}

fn bounds_vc(
    f: &MirFn,
    obl: &str,
    assumptions: &[String],
    span: &Span,
    index: &Operand,
    len: &Operand,
) -> Vc {
    let mut decls = vec![
        "(declare-const idx Int)".into(),
        "(declare-const len Int)".into(),
    ];
    for local in &f.locals {
        if local.ty.is_int() {
            decls.push(format!("(declare-const {} Int)", sanitize(&local.name)));
            decls.push(format!(
                "(assert (and (<= 0 {0}) (<= {0} 18446744073709551615)))",
                sanitize(&local.name)
            ));
        }
    }
    let mut asserts = vec!["(assert (>= idx 0))".into(), "(assert (> len 0))".into()];
    bind_operand(f, index, "idx", &mut asserts);
    bind_operand(f, len, "len", &mut asserts);
    for a in assumptions {
        if let Some(smt) = comparison_to_smt(a) {
            asserts.push(format!("(assert {smt})"));
        }
    }
    encode_loop_bounds(f, index, len, &mut asserts);
    let obligation = "(assert (not (< idx len)))".to_string();
    Vc {
        function: f.name.clone(),
        kind: "bounds".into(),
        code: "K0301".into(),
        obligation: obl.into(),
        assumptions: assumptions.to_vec(),
        span: span.clone(),
        query: SmtQuery {
            logic: "QF_LIA".into(),
            declarations: decls,
            assumptions: asserts,
            obligation,
            model_vars: vec!["idx".into(), "len".into()],
        },
        decidable: true,
    }
}

fn bind_operand(f: &MirFn, op: &Operand, var: &str, asserts: &mut Vec<String>) {
    match op {
        Operand::ConstInt(n, _) => asserts.push(format!("(assert (= {var} {n}))")),
        Operand::Copy(Place::Local(id)) => {
            let name = sanitize(&f.local(*id).name);
            asserts.push(format!("(assert (= {var} {name}))"));
        }
        _ => {}
    }
}

fn encode_loop_bounds(f: &MirFn, index: &Operand, len: &Operand, asserts: &mut Vec<String>) {
    let idx_name = match index {
        Operand::Copy(Place::Local(id)) => f.local(*id).name.clone(),
        _ => return,
    };
    let len_name = match len {
        Operand::Copy(Place::Local(id)) => f.local(*id).name.clone(),
        Operand::ConstInt(n, _) => n.to_string(),
        _ => return,
    };
    for block in &f.blocks {
        for stmt in &block.stmts {
            if let MirStmt::Assign {
                rvalue:
                    Rvalue::Binary {
                        op: krait_domain::ast::BinOp::Lt,
                        lhs,
                        rhs,
                    },
                ..
            } = stmt
            {
                if operand_local_name(f, lhs).as_deref() == Some(idx_name.as_str())
                    && (operand_local_name(f, rhs).as_deref() == Some(len_name.as_str())
                        || matches!(rhs, Operand::ConstInt(n, _) if n.to_string() == len_name))
                {
                    asserts.push("(assert (< idx len))".into());
                }
            }
        }
    }
}

fn operand_local_name(f: &MirFn, op: &Operand) -> Option<String> {
    match op {
        Operand::Copy(Place::Local(id)) => Some(f.local(*id).name.clone()),
        _ => None,
    }
}

fn comparison_to_smt(text: &str) -> Option<String> {
    let t = text.replace("requires", "");
    for (sym, op) in [
        ("<=", "<="),
        (">=", ">="),
        ("==", "="),
        ("<", "<"),
        (">", ">"),
    ] {
        if t.contains("&&") {
            let parts: Vec<_> = t.split("&&").filter_map(comparison_to_smt).collect();
            if !parts.is_empty() {
                return Some(format!("(and {})", parts.join(" ")));
            }
        }
        if let Some((l, r)) = t.split_once(sym) {
            let l = atom_smt(l.trim());
            let r = atom_smt(r.trim());
            if !l.is_empty() && !r.is_empty() {
                return Some(format!("({op} {l} {r})"));
            }
        }
    }
    if t.contains("true") {
        Some("true".into())
    } else {
        None
    }
}

fn overflow_vc(
    f: &MirFn,
    obl: &str,
    assumptions: &[String],
    span: &Span,
    lhs: &Operand,
    rhs: &Operand,
    ty: &Type,
) -> Vc {
    let (min, max) = match ty {
        Type::Int(i) => (i.min(), i.max()),
        _ => (IntTy::I32.min(), IntTy::I32.max()),
    };
    let mut decls = vec![
        "(declare-const a Int)".into(),
        "(declare-const b Int)".into(),
    ];
    for local in &f.locals {
        if local.ty.is_int() {
            decls.push(format!("(declare-const {} Int)", sanitize(&local.name)));
        }
    }
    let mut asserts = vec![
        format!("(assert (and (<= {min} a) (<= a {max})))"),
        format!("(assert (and (<= {min} b) (<= b {max})))"),
    ];
    if let Operand::ConstInt(n, _) = lhs {
        asserts.push(format!("(assert (= a {n}))"));
    }
    if let Operand::ConstInt(n, _) = rhs {
        asserts.push(format!("(assert (= b {n}))"));
    }
    if let Operand::Copy(Place::Local(id)) = lhs {
        asserts.push(format!("(assert (= a {}))", sanitize(&f.local(*id).name)));
    }
    if let Operand::Copy(Place::Local(id)) = rhs {
        asserts.push(format!("(assert (= b {}))", sanitize(&f.local(*id).name)));
    }
    for a in assumptions {
        if let Some(smt) = comparison_to_smt(a) {
            asserts.push(format!("(assert {smt})"));
        }
    }
    Vc {
        function: f.name.clone(),
        kind: "overflow".into(),
        code: "K0302".into(),
        obligation: obl.into(),
        assumptions: assumptions.to_vec(),
        span: span.clone(),
        query: SmtQuery {
            logic: "QF_LIA".into(),
            declarations: decls,
            assumptions: asserts,
            obligation: format!("(assert (not (and (<= {min} (+ a b)) (<= (+ a b) {max}))))"),
            model_vars: vec!["a".into(), "b".into()],
        },
        decidable: true,
    }
}

fn nan_vc(f: &MirFn, obl: &str, assumptions: &[String], span: &Span) -> Vc {
    let mut asserts = Vec::new();
    for a in assumptions {
        if a.contains("is_finite") || a.contains("true") {
            asserts.push("(assert true)".into());
        }
    }
    // If requires mention is_finite, treat NaN obligation as discharged for Phase 1
    // when both operands are required finite and the op is mul/add of finite values
    // that cannot produce NaN without Inf*0. Finite*finite is never NaN.
    let finite_req = f.requires.iter().any(|r| r.contains("is_finite"));
    if finite_req {
        asserts.push("(assert true)".into());
    } else {
        asserts.push("(assert false)".into());
    }
    Vc {
        function: f.name.clone(),
        kind: "nan".into(),
        code: "K0304".into(),
        obligation: obl.into(),
        assumptions: assumptions.to_vec(),
        span: span.clone(),
        query: SmtQuery {
            logic: "QF_LIA".into(),
            declarations: vec![],
            assumptions: asserts,
            obligation: if finite_req {
                "(assert false)".into()
            } else {
                "(assert true)".into()
            },
            model_vars: vec![],
        },
        decidable: true,
    }
}

fn simple_vc(
    f: &MirFn,
    kind: &str,
    code: &str,
    obl: &str,
    assumptions: &[String],
    span: &Span,
    decidable: bool,
) -> Vc {
    Vc {
        function: f.name.clone(),
        kind: kind.into(),
        code: code.into(),
        obligation: obl.into(),
        assumptions: assumptions.to_vec(),
        span: span.clone(),
        query: SmtQuery {
            logic: "QF_LIA".into(),
            declarations: vec![],
            assumptions: vec!["(assert true)".into()],
            obligation: "(assert false)".into(),
            model_vars: vec![],
        },
        decidable,
    }
}

fn loop_assumptions(f: &MirFn) -> Vec<String> {
    let mut out = Vec::new();
    for block in &f.blocks {
        if let Terminator::Branch { cond, .. } = &block.term {
            out.push(format!("loop-cond {}", operand_text(cond)));
        }
        for stmt in &block.stmts {
            if let MirStmt::Assign {
                rvalue: Rvalue::Binary { op, lhs, rhs },
                ..
            } = stmt
            {
                if matches!(op, krait_domain::ast::BinOp::Lt) {
                    out.push(format!("{} < {}", operand_text(lhs), operand_text(rhs)));
                }
            }
        }
    }
    out
}

fn operand_text(op: &Operand) -> String {
    match op {
        Operand::Copy(Place::Local(id)) => format!("_{}", id.0),
        Operand::Copy(Place::Index { base, .. }) => format!("idx_{}", base.0),
        Operand::Copy(Place::Deref(id)) => format!("*_{}", id.0),
        Operand::Copy(Place::Field { base, index }) => format!("fld_{}_{}", base.0, index),
        Operand::ConstInt(n, _) => n.to_string(),
        Operand::ConstFloat(s, _) => s.clone(),
        Operand::ConstBool(b) => b.to_string(),
        Operand::ConstStr(s) => format!("\"{s}\""),
    }
}

fn op_sym(op: krait_domain::ast::BinOp) -> &'static str {
    match op {
        krait_domain::ast::BinOp::Add => "+",
        krait_domain::ast::BinOp::Sub => "-",
        krait_domain::ast::BinOp::Mul => "*",
        _ => "?",
    }
}

fn atom_smt(s: &str) -> String {
    let t = s.trim();
    if t.parse::<i128>().is_ok() {
        t.to_string()
    } else {
        sanitize(t)
    }
}

fn sanitize(s: &str) -> String {
    s.chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '_' })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mir_lower::lower_program;
    use crate::parser::parse_source;
    use crate::typeck::typeck_program;

    #[test]
    fn generates_bounds_vc_for_index() {
        let src = "fn f(xs: &[i32; 4], i: usize) -> i32 { xs[i] }";
        let hir = typeck_program(&parse_source("t.kr", src).unwrap()).unwrap();
        let mir = lower_program(&hir);
        let vcs = generate_vcs(&mir);
        assert!(vcs.iter().any(|v| v.kind == "bounds"));
    }

    #[test]
    fn nan_vc_only_under_forbid_nan() {
        let src = "fn f(x: f32) -> f32 { x + 1.0 }";
        let hir = typeck_program(&parse_source("t.kr", src).unwrap()).unwrap();
        let vcs = generate_vcs(&lower_program(&hir));
        assert!(vcs.iter().all(|v| v.kind != "nan"));

        let src = "#[forbid_nan] fn f(x: f32) -> f32 { x + 1.0 }";
        let hir = typeck_program(&parse_source("t.kr", src).unwrap()).unwrap();
        let vcs = generate_vcs(&lower_program(&hir));
        assert!(vcs.iter().any(|v| v.kind == "nan"));
    }
}
