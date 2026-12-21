use krait_domain::shape::{dim_to_poly, expr_to_poly, shapes_equal, Poly};
use krait_domain::types::{ConstExpr, Dim, Shape};
use std::collections::BTreeMap;

/// Evaluate a const expression given concrete const-generic values.
pub fn eval_const(expr: &ConstExpr, env: &BTreeMap<String, i128>) -> Option<i128> {
    match expr {
        ConstExpr::Lit(n) => Some(*n),
        ConstExpr::Param(p) => env.get(p).copied(),
        ConstExpr::Binary { op, lhs, rhs } => {
            let l = eval_const(lhs, env)?;
            let r = eval_const(rhs, env)?;
            Some(match op {
                krait_domain::types::ConstOp::Add => l + r,
                krait_domain::types::ConstOp::Sub => l - r,
                krait_domain::types::ConstOp::Mul => l * r,
                krait_domain::types::ConstOp::Div if r != 0 => l / r,
                krait_domain::types::ConstOp::Rem if r != 0 => l % r,
                _ => return None,
            })
        }
        ConstExpr::Min(a, b) => Some(eval_const(a, env)?.min(eval_const(b, env)?)),
        ConstExpr::Max(a, b) => Some(eval_const(a, env)?.max(eval_const(b, env)?)),
        ConstExpr::CeilDiv(a, b) => {
            let d = eval_const(b, env)?;
            if d == 0 {
                None
            } else {
                let n = eval_const(a, env)?;
                Some((n + d - 1) / d)
            }
        }
    }
}

/// Decide a linear equality `lhs == rhs` over const generics.
pub fn decide_eq(lhs: &ConstExpr, rhs: &ConstExpr) -> Option<bool> {
    let a = expr_to_poly(lhs)?;
    let b = expr_to_poly(rhs)?;
    Some(a == b)
}

/// Decide `lhs <= rhs` when both sides are constants.
pub fn decide_le_const(lhs: &ConstExpr, rhs: &ConstExpr) -> Option<bool> {
    let a = expr_to_poly(lhs)?;
    let b = expr_to_poly(rhs)?;
    if a.is_constant() && b.is_constant() {
        Some(a.constant <= b.constant)
    } else {
        None
    }
}

pub fn shape_from_dims(dims: &[ConstExpr]) -> Shape {
    Shape {
        dims: dims
            .iter()
            .map(|e| match e {
                ConstExpr::Lit(n) => Dim::Const(*n),
                other => Dim::Expr(other.clone()),
            })
            .collect(),
    }
}

pub fn shapes_match(a: &Shape, b: &Shape) -> bool {
    shapes_equal(a, b).unwrap_or(false)
}

pub fn dim_len(dim: &Dim, env: &BTreeMap<String, i128>) -> Option<i128> {
    match dim {
        Dim::Const(n) => Some(*n),
        Dim::Expr(e) => eval_const(e, env),
        Dim::Symbol(_) => None,
    }
}

pub fn poly_of_dim(dim: &Dim) -> Option<Poly> {
    dim_to_poly(dim)
}

#[cfg(test)]
mod tests {
    use super::*;
    use krait_domain::types::ConstOp;

    #[test]
    fn decides_m_plus_n_equality() {
        let lhs = ConstExpr::Binary {
            op: ConstOp::Add,
            lhs: Box::new(ConstExpr::Param("M".into())),
            rhs: Box::new(ConstExpr::Param("N".into())),
        };
        let rhs = ConstExpr::Binary {
            op: ConstOp::Add,
            lhs: Box::new(ConstExpr::Param("N".into())),
            rhs: Box::new(ConstExpr::Param("M".into())),
        };
        assert_eq!(decide_eq(&lhs, &rhs), Some(true));
    }

    #[test]
    fn eval_b_times_m() {
        let e = ConstExpr::Binary {
            op: ConstOp::Mul,
            lhs: Box::new(ConstExpr::Param("B".into())),
            rhs: Box::new(ConstExpr::Param("M".into())),
        };
        let mut env = BTreeMap::new();
        env.insert("B".into(), 2);
        env.insert("M".into(), 4);
        assert_eq!(eval_const(&e, &env), Some(8));
    }
}
