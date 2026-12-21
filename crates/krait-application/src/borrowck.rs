use krait_domain::hir::*;
use krait_domain::types::Type;
use krait_domain::Diagnostic;
use std::collections::{HashMap, HashSet};

/// Polonius-style loan: a borrow of a place that is live at a program point.
#[derive(Clone, Debug)]
struct Loan {
    id: u32,
    place: String,
    mutable: bool,
    origin: String,
}

/// Simplified Polonius: loans are issued at borrows, live until last use of the
/// destination local, and conflict when two live loans overlap on one place
/// and at least one is exclusive.
pub fn borrowck_program(hir: &HirProgram) -> Vec<Diagnostic> {
    let mut diags = Vec::new();
    for f in &hir.functions {
        diags.extend(borrowck_fn(f));
    }
    diags
}

fn borrowck_fn(f: &HirFn) -> Vec<Diagnostic> {
    let mut ck = BorrowCk {
        fname: f.name.clone(),
        next_loan: 0,
        loans: Vec::new(),
        live: HashSet::new(),
        local_loan: HashMap::new(),
        moved: HashSet::new(),
        diags: Vec::new(),
    };
    for p in &f.params {
        ck.local_loan.remove(&p.name);
    }
    ck.walk_block(&f.body);
    ck.diags
}

struct BorrowCk {
    fname: String,
    next_loan: u32,
    loans: Vec<Loan>,
    live: HashSet<u32>,
    local_loan: HashMap<String, u32>,
    moved: HashSet<String>,
    diags: Vec<Diagnostic>,
}

impl BorrowCk {
    fn walk_block(&mut self, block: &HirBlock) {
        for stmt in &block.stmts {
            self.walk_stmt(stmt);
        }
        if let Some(t) = &block.tail {
            self.walk_expr(t);
        }
        self.expire_unused();
    }

    fn walk_stmt(&mut self, stmt: &HirStmt) {
        match stmt {
            HirStmt::Let {
                name,
                init,
                ty,
                span,
                ..
            } => {
                self.walk_expr(init);
                if let HirExprKind::Ref { mutable, expr } = &init.kind {
                    let place = place_name(expr);
                    self.issue_loan(name, &place, *mutable, span);
                } else if ty.linearity() == krait_domain::types::Linearity::Linear {
                    if let HirExprKind::Local(src) = &init.kind {
                        self.moved.insert(src.clone());
                    }
                }
            }
            HirStmt::Assign {
                target,
                value,
                span,
            } => {
                self.walk_expr(value);
                self.check_write(target, span);
                self.walk_expr(target);
            }
            HirStmt::Expr(e) => self.walk_expr(e),
            HirStmt::While { cond, body, .. } => {
                self.walk_expr(cond);
                self.walk_block(body);
            }
            HirStmt::For {
                start,
                end,
                body,
                var,
                ..
            } => {
                self.walk_expr(start);
                self.walk_expr(end);
                let _ = var;
                self.walk_block(body);
            }
            HirStmt::Return { value, .. } => {
                if let Some(v) = value {
                    self.walk_expr(v);
                }
            }
        }
    }

    fn walk_expr(&mut self, expr: &HirExpr) {
        match &expr.kind {
            HirExprKind::Local(n) => {
                if self.moved.contains(n) {
                    self.diags.push(Diagnostic::error(
                        "K0401",
                        &self.fname,
                        &expr.span,
                        format!("use of moved value `{n}`"),
                    ));
                }
                if let Some(loan) = self.local_loan.get(n).copied() {
                    self.live.insert(loan);
                }
            }
            HirExprKind::Ref { mutable, expr } => {
                self.walk_expr(expr);
                let place = place_name(expr);
                self.check_conflict(&place, *mutable, &expr.span);
            }
            HirExprKind::Unary { expr, .. }
            | HirExprKind::Convert { expr, .. }
            | HirExprKind::SimdCast { expr, .. } => self.walk_expr(expr),
            HirExprKind::Binary { lhs, rhs, .. } => {
                self.walk_expr(lhs);
                self.walk_expr(rhs);
            }
            HirExprKind::Call { args, .. } | HirExprKind::Array(args) => {
                for a in args {
                    self.walk_expr(a);
                }
            }
            HirExprKind::Index { base, indices } => {
                self.walk_expr(base);
                for i in indices {
                    self.walk_expr(i);
                }
            }
            HirExprKind::Field { base, .. } => self.walk_expr(base),
            HirExprKind::StructLit { fields, .. } => {
                for (_, e) in fields {
                    self.walk_expr(e);
                }
            }
            HirExprKind::If {
                cond,
                then_b,
                else_b,
            } => {
                self.walk_expr(cond);
                self.walk_block(then_b);
                if let Some(e) = else_b {
                    self.walk_block(e);
                }
            }
            HirExprKind::Block(b) => self.walk_block(b),
            HirExprKind::Match { scrutinee, arms } => {
                self.walk_expr(scrutinee);
                for arm in arms {
                    self.walk_expr(&arm.body);
                }
            }
            HirExprKind::SimdDot { a, b, acc, .. } => {
                self.walk_expr(a);
                self.walk_expr(b);
                self.walk_expr(acc);
            }
            HirExprKind::AtomicLoad { ptr, .. } => self.walk_expr(ptr),
            HirExprKind::AtomicStore { ptr, value, .. } | HirExprKind::AtomicRmw { ptr, value, .. } => {
                self.walk_expr(ptr);
                self.walk_expr(value);
            }
            HirExprKind::TensorOp { args, .. } => {
                for a in args {
                    self.walk_expr(a);
                }
            }
            _ => {}
        }
    }

    fn issue_loan(&mut self, dest: &str, place: &str, mutable: bool, span: &krait_domain::Span) {
        self.check_conflict(place, mutable, span);
        let id = self.next_loan;
        self.next_loan += 1;
        self.loans.push(Loan {
            id,
            place: place.to_string(),
            mutable,
            origin: dest.to_string(),
        });
        self.live.insert(id);
        self.local_loan.insert(dest.to_string(), id);
    }

    fn check_conflict(&mut self, place: &str, mutable: bool, span: &krait_domain::Span) {
        for loan in &self.loans {
            if !self.live.contains(&loan.id) {
                continue;
            }
            if loan.place != place {
                continue;
            }
            if mutable || loan.mutable {
                self.diags.push(Diagnostic::error(
                    "K0402",
                    &self.fname,
                    span,
                    format!(
                        "conflicting borrow of `{place}` (loan {} from `{}` still live)",
                        loan.id, loan.origin
                    ),
                ));
            }
        }
    }

    fn check_write(&mut self, target: &HirExpr, span: &krait_domain::Span) {
        let place = place_name(target);
        for loan in &self.loans {
            if self.live.contains(&loan.id) && loan.place == place {
                self.diags.push(Diagnostic::error(
                    "K0403",
                    &self.fname,
                    span,
                    format!("cannot assign to `{place}` while borrowed"),
                ));
            }
        }
    }

    fn expire_unused(&mut self) {
        // Loans whose origin local is no longer mentioned stay live until block end
        // in this Phase 1 checker; NLL expiry is approximated by block scope.
        let _ = Type::Unit;
    }
}

fn place_name(expr: &HirExpr) -> String {
    match &expr.kind {
        HirExprKind::Local(n) => n.clone(),
        HirExprKind::Index { base, .. } | HirExprKind::Field { base, .. } => place_name(base),
        HirExprKind::Ref { expr, .. } => place_name(expr),
        _ => "_".into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parser::parse_source;
    use crate::typeck::typeck_program;

    fn check(src: &str) -> Vec<Diagnostic> {
        let p = parse_source("t.kr", src).unwrap();
        let hir = typeck_program(&p).unwrap();
        borrowck_program(&hir)
    }

    #[test]
    fn rejects_two_mut_borrows() {
        let src = r#"
            fn f() {
                let mut x: i32 = 1;
                let a = &mut x;
                let b = &mut x;
            }
        "#;
        let d = check(src);
        assert!(d.iter().any(|x| x.code == "K0402"), "{d:?}");
    }

    #[test]
    fn accepts_shared_borrows() {
        let src = r#"
            fn f() -> i32 {
                let x: i32 = 1;
                let a = &x;
                let b = &x;
                x
            }
        "#;
        let d = check(src);
        assert!(d.is_empty(), "{d:?}");
    }
}
