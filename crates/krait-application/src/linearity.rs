use krait_domain::hir::*;
use krait_domain::types::Linearity;
use krait_domain::Diagnostic;
use std::collections::HashMap;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum UseState {
    Live,
    Moved,
}

/// Linearity: linear values must be consumed exactly once; affine (`Drop`) may
/// be dropped; `Copy` values may be duplicated. Phase 1 treats tensors as linear
/// and scalars/shared refs as Copy.
pub fn linearity_program(hir: &HirProgram) -> Vec<Diagnostic> {
    let mut diags = Vec::new();
    for f in &hir.functions {
        diags.extend(linearity_fn(f));
    }
    diags
}

fn linearity_fn(f: &HirFn) -> Vec<Diagnostic> {
    let mut ck = LinCk {
        fname: f.name.clone(),
        tys: HashMap::new(),
        state: HashMap::new(),
        used: HashMap::new(),
        diags: Vec::new(),
    };
    for p in &f.params {
        ck.tys.insert(p.name.clone(), p.ty.linearity());
        ck.state.insert(p.name.clone(), UseState::Live);
    }
    let _ = ck.walk_block(&f.body);
    ck.finish_scope(&f.span);
    ck.diags
}

struct LinCk {
    fname: String,
    tys: HashMap<String, Linearity>,
    state: HashMap<String, UseState>,
    used: HashMap<String, bool>,
    diags: Vec<Diagnostic>,
}

impl LinCk {
    fn walk_block(&mut self, block: &HirBlock) -> bool {
        for s in &block.stmts {
            if self.walk_stmt(s) {
                return true;
            }
        }
        if let Some(t) = &block.tail {
            return self.consume_expr_returns(t);
        }
        false
    }

    fn walk_stmt(&mut self, stmt: &HirStmt) -> bool {
        match stmt {
            HirStmt::Let {
                name,
                init,
                ty,
                span,
                ..
            } => {
                self.consume_expr(init);
                self.tys.insert(name.clone(), ty.linearity());
                self.state.insert(name.clone(), UseState::Live);
                let _ = span;
                false
            }
            HirStmt::Assign { target, value, .. } => {
                self.consume_expr(value);
                self.use_place(target);
                false
            }
            HirStmt::Expr(e) => self.consume_expr_returns(e),
            HirStmt::While { cond, body, .. } => {
                self.use_expr(cond);
                self.walk_block(body);
                false
            }
            HirStmt::For {
                start,
                end,
                body,
                var,
                ..
            } => {
                self.use_expr(start);
                self.use_expr(end);
                self.tys.insert(var.clone(), Linearity::Copy);
                self.state.insert(var.clone(), UseState::Live);
                self.walk_block(body);
                false
            }
            HirStmt::Return { value, .. } => {
                if let Some(v) = value {
                    self.consume_expr(v);
                }
                true
            }
        }
    }

    fn consume_expr_returns(&mut self, expr: &HirExpr) -> bool {
        match &expr.kind {
            HirExprKind::If {
                then_b,
                else_b,
                cond,
            } => {
                self.use_expr(cond);
                let saved = self.state.clone();
                let then_ret = self.walk_block(then_b);
                let then_state = self.state.clone();
                self.state = saved.clone();
                let else_ret = else_b
                    .as_ref()
                    .map(|e| self.walk_block(e))
                    .unwrap_or(false);
                if then_ret && else_ret {
                    return true;
                }
                if then_ret {
                    // Fallthrough keeps the else/pre-if state.
                } else if else_ret {
                    self.state = then_state;
                } else {
                    self.state = saved;
                    for (k, v) in then_state {
                        if v == UseState::Moved {
                            self.state.insert(k, UseState::Moved);
                        }
                    }
                }
                false
            }
            HirExprKind::Block(b) => self.walk_block(b),
            _ => {
                self.consume_expr(expr);
                false
            }
        }
    }

    fn consume_expr(&mut self, expr: &HirExpr) {
        match &expr.kind {
            HirExprKind::Local(n) => self.consume_local(n, &expr.span),
            HirExprKind::Unary { expr, .. }
            | HirExprKind::Convert { expr, .. }
            | HirExprKind::SimdCast { expr, .. }
            | HirExprKind::Ref { expr, .. } => self.use_expr(expr),
            HirExprKind::Binary { lhs, rhs, .. } => {
                self.use_expr(lhs);
                self.use_expr(rhs);
            }
            HirExprKind::Call { args, .. } | HirExprKind::Array(args) => {
                for a in args {
                    self.consume_expr(a);
                }
            }
            HirExprKind::Index { base, indices } => {
                self.use_expr(base);
                for i in indices {
                    self.use_expr(i);
                }
            }
            HirExprKind::If {
                cond,
                then_b,
                else_b,
            } => {
                self.use_expr(cond);
                self.walk_block(then_b);
                if let Some(e) = else_b {
                    self.walk_block(e);
                }
            }
            HirExprKind::Block(b) => {
                self.walk_block(b);
            }
            HirExprKind::Match { scrutinee, arms } => {
                self.use_expr(scrutinee);
                for arm in arms {
                    self.consume_expr(&arm.body);
                }
            }
            _ => self.use_expr(expr),
        }
    }

    fn use_expr(&mut self, expr: &HirExpr) {
        match &expr.kind {
            HirExprKind::Local(n) => self.use_local(n, &expr.span),
            HirExprKind::Unary { expr, .. }
            | HirExprKind::Convert { expr, .. }
            | HirExprKind::Ref { expr, .. } => self.use_expr(expr),
            HirExprKind::Binary { lhs, rhs, .. } => {
                self.use_expr(lhs);
                self.use_expr(rhs);
            }
            HirExprKind::Call { args, .. } | HirExprKind::Array(args) => {
                for a in args {
                    self.use_expr(a);
                }
            }
            HirExprKind::StructLit { fields, .. } => {
                for (_, e) in fields {
                    self.use_expr(e);
                }
            }
            HirExprKind::Field { base, .. } => self.use_expr(base),
            HirExprKind::Index { base, indices } => {
                self.use_expr(base);
                for i in indices {
                    self.use_expr(i);
                }
            }
            HirExprKind::Match { scrutinee, arms } => {
                self.use_expr(scrutinee);
                for arm in arms {
                    self.use_expr(&arm.body);
                }
            }
            _ => {}
        }
    }

    fn use_place(&mut self, expr: &HirExpr) {
        self.use_expr(expr);
    }

    fn use_local(&mut self, name: &str, span: &krait_domain::Span) {
        self.used.insert(name.to_string(), true);
        let lin = self.tys.get(name).copied().unwrap_or(Linearity::Copy);
        match self.state.get(name).copied() {
            Some(UseState::Moved) => {
                self.diags.push(Diagnostic::error(
                    "K0501",
                    &self.fname,
                    span,
                    format!("use of moved linear value `{name}`"),
                ));
            }
            Some(UseState::Live) if lin == Linearity::Copy || lin == Linearity::Affine => {}
            Some(UseState::Live) if lin == Linearity::Linear => {
                // shared use of linear is allowed through borrows; by-value use consumes
            }
            _ => {}
        }
    }

    fn consume_local(&mut self, name: &str, span: &krait_domain::Span) {
        self.used.insert(name.to_string(), true);
        let lin = self.tys.get(name).copied().unwrap_or(Linearity::Copy);
        if lin != Linearity::Linear {
            self.use_local(name, span);
            return;
        }
        match self.state.get(name).copied() {
            Some(UseState::Moved) => {
                self.diags.push(Diagnostic::error(
                    "K0501",
                    &self.fname,
                    span,
                    format!("linear value `{name}` used more than once"),
                ));
            }
            Some(UseState::Live) => {
                self.state.insert(name.to_string(), UseState::Moved);
            }
            None => {}
        }
    }

    fn finish_scope(&mut self, span: &krait_domain::Span) {
        for (name, lin) in &self.tys {
            let never_used = !self.used.get(name).copied().unwrap_or(false);
            if *lin == Linearity::Linear && never_used {
                self.diags.push(Diagnostic::error(
                    "K0502",
                    &self.fname,
                    span,
                    format!("linear value `{name}` was not consumed"),
                ));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parser::parse_source;
    use crate::typeck::typeck_program;

    #[test]
    fn unused_tensor_is_linearity_error() {
        let src = r#"
            fn f(t: Tensor<f32, [2, 2]>) -> i32 { 0 }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        let hir = typeck_program(&p).unwrap();
        let d = linearity_program(&hir);
        assert!(d.iter().any(|x| x.code == "K0502"), "{d:?}");
    }

    #[test]
    fn return_inside_loop_does_not_double_consume() {
        let src = r#"
            fn take(n: i32) -> Buf {
                let b: Buf = buf_new();
                let mut i: i32 = 0;
                while i < n {
                    if i >= n {
                        return b;
                    }
                    i = i + 1;
                }
                b
            }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        let hir = typeck_program(&p).unwrap();
        let d = linearity_program(&hir);
        assert!(d.is_empty(), "{d:?}");
    }

    #[test]
    fn mut_ref_param_may_be_used_more_than_once() {
        let src = r#"
            fn push2(b: &mut Buf) {
                buf_push(b, 1);
                buf_push(b, 2);
            }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        let hir = typeck_program(&p).unwrap();
        let d = linearity_program(&hir);
        assert!(d.is_empty(), "{d:?}");
    }

    #[test]
    fn copy_scalar_may_be_unused() {
        let src = "fn f(x: i32) -> i32 { 0 }";
        let p = parse_source("t.kr", src).unwrap();
        let hir = typeck_program(&p).unwrap();
        let d = linearity_program(&hir);
        assert!(d.is_empty(), "{d:?}");
    }
}
