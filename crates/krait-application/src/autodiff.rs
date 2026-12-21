use crate::pipeline::compile_to_mir;
use krait_domain::ast::BinOp;
use krait_domain::hir::*;
use krait_domain::mir::*;
use krait_domain::shape::matmul_out_shape;
use krait_domain::types::{Dim, Type};
use krait_domain::Diagnostic;
use std::collections::HashMap;

#[derive(Clone, Debug)]
pub struct Tape {
    pub ops: Vec<TapeOp>,
}

#[derive(Clone, Debug)]
pub enum TapeOp {
    Param { name: String },
    Const(f32),
    Add { lhs: usize, rhs: usize },
    Mul { lhs: usize, rhs: usize },
    Sub { lhs: usize, rhs: usize },
}

#[derive(Clone, Debug)]
pub struct GradFn {
    tape: Tape,
    wrt: String,
    params: Vec<String>,
}

impl GradFn {
    pub fn eval2(&self, x: f32, y: f32) -> f32 {
        let mut env = HashMap::new();
        if let Some(a) = self.params.first() {
            env.insert(a.clone(), x);
        }
        if let Some(b) = self.params.get(1) {
            env.insert(b.clone(), y);
        }
        reverse_grad(&self.tape, &env, &self.wrt)
    }
}

pub struct ShapeReport {
    pub ok: bool,
    pub diagnostics: Vec<Diagnostic>,
}

pub fn gradient_wrt(src: &str, fname: &str, wrt: &str) -> Result<GradFn, String> {
    let fe = compile_to_mir("grad.kr", src).map_err(|d| format!("{d:?}"))?;
    let hir = fe
        .hir
        .functions
        .iter()
        .find(|f| f.name == fname)
        .ok_or_else(|| format!("missing function {fname}"))?;
    let mir = fe
        .mir
        .functions
        .iter()
        .find(|f| f.name == fname)
        .ok_or_else(|| format!("missing MIR function {fname}"))?;
    let tape = tape_from_mir(mir).or_else(|_| tape_from_hir(hir))?;
    Ok(GradFn {
        tape,
        wrt: wrt.into(),
        params: hir.params.iter().map(|p| p.name.clone()).collect(),
    })
}

pub fn check_backward_shapes(src: &str, fname: &str) -> Result<ShapeReport, String> {
    let fe = compile_to_mir("shapes.kr", src).map_err(|d| format!("{d:?}"))?;
    let f = fe
        .hir
        .functions
        .iter()
        .find(|f| f.name == fname)
        .ok_or_else(|| format!("missing function {fname}"))?;
    let mut diagnostics = Vec::new();
    if f.params.len() >= 2 {
        if let (Some(a), Some(b)) = (tensor_shape(&f.params[0].ty), tensor_shape(&f.params[1].ty)) {
            match matmul_out_shape(a, b) {
                Some(out) => {
                    if let Type::Tensor { shape, .. } = &f.ret {
                        if shape.dims != out.dims {
                            diagnostics.push(Diagnostic::error(
                                "K0330",
                                fname,
                                &f.span,
                                "matmul backward shape does not match forward output",
                            ));
                        }
                    }
                    // dA has A's shape and dB has B's shape by the matmul VJP.
                    if a.dims.len() < 2 || b.dims.len() < 2 {
                        diagnostics.push(Diagnostic::error(
                            "K0331",
                            fname,
                            &f.span,
                            "matmul operands must be rank 2 or higher",
                        ));
                    }
                }
                None => diagnostics.push(Diagnostic::error(
                    "K0332",
                    fname,
                    &f.span,
                    "matmul inner dimensions disagree",
                )),
            }
        }
    }
    Ok(ShapeReport {
        ok: diagnostics.is_empty(),
        diagnostics,
    })
}

fn tensor_shape(ty: &Type) -> Option<&krait_domain::types::Shape> {
    match ty {
        Type::Tensor { shape, .. } | Type::DeviceTensor { shape, .. } => Some(shape),
        Type::Ref { inner, .. } => tensor_shape(inner),
        _ => None,
    }
}

fn tape_from_hir(f: &HirFn) -> Result<Tape, String> {
    let mut tape = Tape { ops: Vec::new() };
    let mut env = HashMap::new();
    for p in &f.params {
        let id = tape.ops.len();
        tape.ops.push(TapeOp::Param {
            name: p.name.clone(),
        });
        env.insert(p.name.clone(), id);
    }
    let tail = f
        .body
        .tail
        .as_ref()
        .ok_or_else(|| "grad requires a tail expression".to_string())?;
    lower_hir_expr(tail, &mut tape, &env)?;
    Ok(tape)
}

fn lower_hir_expr(
    expr: &HirExpr,
    tape: &mut Tape,
    env: &HashMap<String, usize>,
) -> Result<usize, String> {
    match &expr.kind {
        HirExprKind::Local(n) => env
            .get(n)
            .copied()
            .ok_or_else(|| format!("unknown local {n}")),
        HirExprKind::Float(s) => {
            let id = tape.ops.len();
            tape.ops.push(TapeOp::Const(s.parse().unwrap_or(0.0)));
            Ok(id)
        }
        HirExprKind::Int(n) => {
            let id = tape.ops.len();
            tape.ops.push(TapeOp::Const(*n as f32));
            Ok(id)
        }
        HirExprKind::Binary { op, lhs, rhs } => {
            let l = lower_hir_expr(lhs, tape, env)?;
            let r = lower_hir_expr(rhs, tape, env)?;
            let id = tape.ops.len();
            let node = match op {
                BinOp::Add => TapeOp::Add { lhs: l, rhs: r },
                BinOp::Mul => TapeOp::Mul { lhs: l, rhs: r },
                BinOp::Sub => TapeOp::Sub { lhs: l, rhs: r },
                _ => return Err("grad supports +, -, *".into()),
            };
            tape.ops.push(node);
            Ok(id)
        }
        _ => Err("grad supports straight-line scalar expressions".into()),
    }
}

fn tape_from_mir(f: &MirFn) -> Result<Tape, String> {
    let mut tape = Tape { ops: Vec::new() };
    let mut locals: HashMap<u32, usize> = HashMap::new();
    for p in &f.params {
        let id = tape.ops.len();
        tape.ops.push(TapeOp::Param {
            name: f.local(*p).name.clone(),
        });
        locals.insert(p.0, id);
    }
    for block in &f.blocks {
        for stmt in &block.stmts {
            let MirStmt::Assign { dest, rvalue, .. } = stmt else {
                continue;
            };
            let Place::Local(dest_id) = dest else {
                continue;
            };
            match rvalue {
                Rvalue::Use(op) => {
                    let src = operand_id(op, &mut tape, &locals)?;
                    locals.insert(dest_id.0, src);
                }
                Rvalue::Binary { op, lhs, rhs } => {
                    let l = operand_id(lhs, &mut tape, &locals)?;
                    let r = operand_id(rhs, &mut tape, &locals)?;
                    let id = tape.ops.len();
                    let node = match op {
                        BinOp::Add => TapeOp::Add { lhs: l, rhs: r },
                        BinOp::Mul => TapeOp::Mul { lhs: l, rhs: r },
                        BinOp::Sub => TapeOp::Sub { lhs: l, rhs: r },
                        _ => return Err("grad supports +, -, *".into()),
                    };
                    tape.ops.push(node);
                    locals.insert(dest_id.0, id);
                }
                _ => {}
            }
        }
    }
    if tape.ops.len() <= f.params.len() {
        return Err("MIR tape has no arithmetic".into());
    }
    Ok(tape)
}

fn operand_id(
    op: &Operand,
    tape: &mut Tape,
    locals: &HashMap<u32, usize>,
) -> Result<usize, String> {
    match op {
        Operand::Copy(Place::Local(id)) => locals
            .get(&id.0)
            .copied()
            .ok_or_else(|| format!("uninitialized local {}", id.0)),
        Operand::ConstFloat(s, _) => {
            let id = tape.ops.len();
            tape.ops.push(TapeOp::Const(s.parse().unwrap_or(0.0)));
            Ok(id)
        }
        Operand::ConstInt(n, _) => {
            let id = tape.ops.len();
            tape.ops.push(TapeOp::Const(*n as f32));
            Ok(id)
        }
        _ => Err("grad supports scalar MIR operands".into()),
    }
}

fn reverse_grad(tape: &Tape, env: &HashMap<String, f32>, wrt: &str) -> f32 {
    let mut val = vec![0.0f32; tape.ops.len()];
    for (i, op) in tape.ops.iter().enumerate() {
        val[i] = match op {
            TapeOp::Param { name } => *env.get(name).unwrap_or(&0.0),
            TapeOp::Const(c) => *c,
            TapeOp::Add { lhs, rhs } => val[*lhs] + val[*rhs],
            TapeOp::Mul { lhs, rhs } => val[*lhs] * val[*rhs],
            TapeOp::Sub { lhs, rhs } => val[*lhs] - val[*rhs],
        };
    }
    let mut adj = vec![0.0f32; tape.ops.len()];
    if let Some(last) = adj.last_mut() {
        *last = 1.0;
    }
    for i in (0..tape.ops.len()).rev() {
        match tape.ops[i] {
            TapeOp::Add { lhs, rhs } => {
                adj[lhs] += adj[i];
                adj[rhs] += adj[i];
            }
            TapeOp::Sub { lhs, rhs } => {
                adj[lhs] += adj[i];
                adj[rhs] -= adj[i];
            }
            TapeOp::Mul { lhs, rhs } => {
                adj[lhs] += adj[i] * val[rhs];
                adj[rhs] += adj[i] * val[lhs];
            }
            _ => {}
        }
    }
    tape.ops
        .iter()
        .enumerate()
        .find_map(|(i, op)| match op {
            TapeOp::Param { name } if name == wrt => Some(adj[i]),
            _ => None,
        })
        .unwrap_or(0.0)
}

#[allow(dead_code)]
fn _dim_ok(d: &Dim) -> bool {
    matches!(d, Dim::Const(_))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tape_mul_add_grad() {
        let src = "#[grad]\nfn f(x: f32, y: f32) -> f32 { x * y + x }\n";
        let g = gradient_wrt(src, "f", "x").unwrap();
        assert!((g.eval2(1.5, 2.0) - 3.0).abs() < 1e-5);
    }
}
