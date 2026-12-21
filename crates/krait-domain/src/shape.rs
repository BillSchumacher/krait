use crate::types::{ConstExpr, ConstOp, Dim, Shape};
use std::collections::BTreeMap;

/// A linear polynomial over const-generic parameters: constant + sum c_i * p_i.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Poly {
    pub constant: i128,
    pub terms: BTreeMap<String, i128>,
}

impl Poly {
    pub fn constant(n: i128) -> Self {
        Self {
            constant: n,
            terms: BTreeMap::new(),
        }
    }

    pub fn param(name: impl Into<String>) -> Self {
        let mut terms = BTreeMap::new();
        terms.insert(name.into(), 1);
        Self { constant: 0, terms }
    }

    pub fn add(&self, other: &Poly) -> Poly {
        let mut out = self.clone();
        out.constant += other.constant;
        for (k, v) in &other.terms {
            *out.terms.entry(k.clone()).or_insert(0) += v;
        }
        out.normalize();
        out
    }

    pub fn sub(&self, other: &Poly) -> Poly {
        self.add(&other.scale(-1))
    }

    pub fn scale(&self, k: i128) -> Poly {
        let mut out = Poly {
            constant: self.constant * k,
            terms: self.terms.iter().map(|(n, c)| (n.clone(), c * k)).collect(),
        };
        out.normalize();
        out
    }

    fn normalize(&mut self) {
        self.terms.retain(|_, c| *c != 0);
    }

    pub fn is_constant(&self) -> bool {
        self.terms.is_empty()
    }

    pub fn eval(&self, env: &BTreeMap<String, i128>) -> Option<i128> {
        let mut acc = self.constant;
        for (k, v) in &self.terms {
            acc += v * env.get(k)?;
        }
        Some(acc)
    }
}

/// Convert a const expression to a linear polynomial when possible.
pub fn expr_to_poly(expr: &ConstExpr) -> Option<Poly> {
    match expr {
        ConstExpr::Lit(n) => Some(Poly::constant(*n)),
        ConstExpr::Param(p) => Some(Poly::param(p)),
        ConstExpr::Binary { op, lhs, rhs } => {
            let l = expr_to_poly(lhs)?;
            let r = expr_to_poly(rhs)?;
            match op {
                ConstOp::Add => Some(l.add(&r)),
                ConstOp::Sub => Some(l.sub(&r)),
                ConstOp::Mul if l.is_constant() => Some(r.scale(l.constant)),
                ConstOp::Mul if r.is_constant() => Some(l.scale(r.constant)),
                ConstOp::Div if r.is_constant() && r.constant != 0 && l.is_constant() => {
                    Some(Poly::constant(l.constant / r.constant))
                }
                ConstOp::Rem if r.is_constant() && r.constant != 0 && l.is_constant() => {
                    Some(Poly::constant(l.constant % r.constant))
                }
                _ => None,
            }
        }
        ConstExpr::Min(_, _) | ConstExpr::Max(_, _) | ConstExpr::CeilDiv(_, _) => None,
    }
}

pub fn dim_to_poly(dim: &Dim) -> Option<Poly> {
    match dim {
        Dim::Const(n) => Some(Poly::constant(*n)),
        Dim::Expr(e) => expr_to_poly(e),
        Dim::Symbol(_) => None,
    }
}

/// Decide whether two shapes are identical after linear normalization.
pub fn shapes_equal(a: &Shape, b: &Shape) -> Option<bool> {
    if a.dims.len() != b.dims.len() {
        return Some(false);
    }
    for (da, db) in a.dims.iter().zip(b.dims.iter()) {
        let pa = dim_to_poly(da)?;
        let pb = dim_to_poly(db)?;
        if pa != pb {
            return Some(false);
        }
    }
    Some(true)
}

/// Matmul: `[B, M, K] x [B, K, N] -> [B, M, N]`. Also accepts rank-2 `[M,K] x [K,N]`.
pub fn matmul_out_shape(a: &Shape, b: &Shape) -> Option<Shape> {
    match (a.dims.as_slice(), b.dims.as_slice()) {
        ([m, k1], [k2, n]) if dim_to_poly(k1)? == dim_to_poly(k2)? => Some(Shape {
            dims: vec![m.clone(), n.clone()],
        }),
        ([b1, m, k1], [b2, k2, n])
            if dim_to_poly(k1)? == dim_to_poly(k2)? && dim_to_poly(b1)? == dim_to_poly(b2)? =>
        {
            Some(Shape {
                dims: vec![b1.clone(), m.clone(), n.clone()],
            })
        }
        _ => None,
    }
}

/// NumPy-style broadcast of two shapes.
pub fn broadcast_shapes(a: &Shape, b: &Shape) -> Option<Shape> {
    let mut da = a.dims.clone();
    let mut db = b.dims.clone();
    while da.len() < db.len() {
        da.insert(0, Dim::Const(1));
    }
    while db.len() < da.len() {
        db.insert(0, Dim::Const(1));
    }
    let mut out = Vec::new();
    for (x, y) in da.iter().zip(db.iter()) {
        let px = dim_to_poly(x)?;
        let py = dim_to_poly(y)?;
        if px == py {
            out.push(x.clone());
        } else if px == Poly::constant(1) {
            out.push(y.clone());
        } else if py == Poly::constant(1) {
            out.push(x.clone());
        } else {
            return None;
        }
    }
    Some(Shape { dims: out })
}

/// Normalize a shape by folding linear const-generic arithmetic.
pub fn normalize_shape(shape: &Shape) -> Shape {
    let dims = shape
        .dims
        .iter()
        .map(|d| match dim_to_poly(d) {
            Some(p) if p.is_constant() => Dim::Const(p.constant),
            Some(p) if p.terms.len() == 1 && p.constant == 0 => {
                let (name, coeff) = p.terms.iter().next().unwrap();
                if *coeff == 1 {
                    Dim::Expr(ConstExpr::Param(name.clone()))
                } else {
                    d.clone()
                }
            }
            _ => d.clone(),
        })
        .collect();
    Shape { dims }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn linear_shape_m_plus_n_normalizes() {
        let e = ConstExpr::Binary {
            op: ConstOp::Add,
            lhs: Box::new(ConstExpr::Param("M".into())),
            rhs: Box::new(ConstExpr::Param("N".into())),
        };
        let p = expr_to_poly(&e).unwrap();
        assert_eq!(p.terms.get("M"), Some(&1));
        assert_eq!(p.terms.get("N"), Some(&1));
    }

    #[test]
    fn matmul_rank3_shapes() {
        let a = Shape {
            dims: vec![
                Dim::Expr(ConstExpr::Param("B".into())),
                Dim::Expr(ConstExpr::Param("M".into())),
                Dim::Expr(ConstExpr::Param("K".into())),
            ],
        };
        let b = Shape {
            dims: vec![
                Dim::Expr(ConstExpr::Param("B".into())),
                Dim::Expr(ConstExpr::Param("K".into())),
                Dim::Expr(ConstExpr::Param("N".into())),
            ],
        };
        let out = matmul_out_shape(&a, &b).unwrap();
        assert_eq!(out.dims.len(), 3);
        assert_eq!(dim_to_poly(&out.dims[1]).unwrap(), Poly::param("M"));
    }

    #[test]
    fn broadcast_1_and_n() {
        let a = Shape {
            dims: vec![Dim::Const(1), Dim::Expr(ConstExpr::Param("N".into()))],
        };
        let b = Shape {
            dims: vec![
                Dim::Expr(ConstExpr::Param("M".into())),
                Dim::Expr(ConstExpr::Param("N".into())),
            ],
        };
        let out = broadcast_shapes(&a, &b).unwrap();
        assert_eq!(dim_to_poly(&out.dims[0]).unwrap(), Poly::param("M"));
    }
}
