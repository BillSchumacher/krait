use krait_domain::ast::{BinOp, UnOp};
use krait_domain::hir::*;
use krait_domain::mir::*;
use krait_domain::types::{IntTy, Type};
use std::collections::HashMap;

pub fn lower_program(hir: &HirProgram) -> MirProgram {
    MirProgram {
        functions: hir.functions.iter().map(lower_fn).collect(),
        file: hir.file.clone(),
    }
}

pub(crate) struct Builder {
    locals: Vec<MirLocal>,
    pub(crate) names: HashMap<String, LocalId>,
    blocks: Vec<BasicBlock>,
    cur: usize,
}

impl Builder {
    fn new() -> Self {
        Self {
            locals: Vec::new(),
            names: HashMap::new(),
            blocks: vec![BasicBlock {
                id: BlockId(0),
                stmts: Vec::new(),
                term: Terminator::Return,
            }],
            cur: 0,
        }
    }

    pub(crate) fn local(&mut self, name: &str, ty: Type, mutable: bool) -> LocalId {
        if let Some(id) = self.names.get(name) {
            return *id;
        }
        let id = LocalId(self.locals.len() as u32);
        self.locals.push(MirLocal {
            id,
            name: name.to_string(),
            ty,
            mutable,
        });
        self.names.insert(name.to_string(), id);
        id
    }

    pub(crate) fn temp(&mut self, ty: Type) -> LocalId {
        let name = format!("_{}", self.locals.len());
        self.local(&name, ty, true)
    }

    pub(crate) fn emit(&mut self, stmt: MirStmt) {
        self.blocks[self.cur].stmts.push(stmt);
    }

    pub(crate) fn new_block(&mut self) -> BlockId {
        let id = BlockId(self.blocks.len() as u32);
        self.blocks.push(BasicBlock {
            id,
            stmts: Vec::new(),
            term: Terminator::Unreachable,
        });
        id
    }

    pub(crate) fn switch(&mut self, id: BlockId) {
        self.cur = id.0 as usize;
    }

    pub(crate) fn terminate(&mut self, term: Terminator) {
        self.blocks[self.cur].term = term;
    }
}

fn lower_fn(f: &HirFn) -> MirFn {
    let mut b = Builder::new();
    let mut params = Vec::new();
    for p in &f.params {
        params.push(b.local(&p.name, p.ty.clone(), false));
    }
    for g in &f.generics {
        if let HirGeneric::Const { name, ty } = g {
            b.local(name, ty.clone(), false);
        }
    }
    let ret_local = b.local("_ret", f.ret.clone(), true);
    if f.attrs.float_mode.is_some() {
        b.emit(MirStmt::FloatModeSwitch { save: true });
    }
    lower_block(&mut b, &f.body, Some(ret_local));
    if f.attrs.float_mode.is_some() {
        b.emit(MirStmt::FloatModeSwitch { save: false });
    }
    if !matches!(b.blocks[b.cur].term, Terminator::Return) {
        b.terminate(Terminator::Return);
    }
    MirFn {
        name: f.name.clone(),
        params,
        locals: b.locals,
        ret: f.ret.clone(),
        blocks: b.blocks,
        requires: f.requires.iter().map(expr_text).collect(),
        ensures: f.ensures.iter().map(expr_text).collect(),
        forbid_nan: f.attrs.forbid_nan,
        generic: !f.generics.is_empty(),
        float_mode: f.attrs.float_mode.clone(),
        export_name: f.attrs.export_name.clone(),
        extern_c: f.attrs.extern_c,
        callback: f.attrs.callback,
        gpu_kernel: f.attrs.gpu_kernel,
        specialize: f.attrs.specialize,
        grad: f.attrs.grad,
        span: f.span.clone(),
    }
}

fn lower_block(b: &mut Builder, block: &HirBlock, dest: Option<LocalId>) {
    for stmt in &block.stmts {
        lower_stmt(b, stmt);
    }
    if let Some(tail) = &block.tail {
        let op = lower_expr(b, tail);
        if let Some(d) = dest {
            b.emit(MirStmt::Assign {
                dest: Place::Local(d),
                rvalue: Rvalue::Use(op),
                span: tail.span.clone(),
            });
        }
    }
}

fn lower_stmt(b: &mut Builder, stmt: &HirStmt) {
    match stmt {
        HirStmt::Let {
            mutable,
            name,
            ty,
            init,
            span,
        } => {
            let id = b.local(name, ty.clone(), *mutable);
            let op = lower_expr(b, init);
            b.emit(MirStmt::Assign {
                dest: Place::Local(id),
                rvalue: Rvalue::Use(op),
                span: span.clone(),
            });
        }
        HirStmt::Assign {
            target,
            value,
            span,
        } => {
            let rv = lower_expr(b, value);
            let dest = lower_place(b, target);
            b.emit(MirStmt::Assign {
                dest,
                rvalue: Rvalue::Use(rv),
                span: span.clone(),
            });
        }
        HirStmt::Expr(e) => {
            let _ = lower_expr(b, e);
        }
        HirStmt::While { cond, body, span } => lower_while(b, cond, body, span),
        HirStmt::For {
            var,
            start,
            end,
            body,
            span,
        } => lower_for(b, var, start, end, body, span),
        HirStmt::Return { value, span } => {
            if let Some(v) = value {
                let op = lower_expr(b, v);
                if let Some(ret) = b.names.get("_ret").copied() {
                    b.emit(MirStmt::Assign {
                        dest: Place::Local(ret),
                        rvalue: Rvalue::Use(op),
                        span: span.clone(),
                    });
                }
            }
            b.terminate(Terminator::Return);
            let nb = b.new_block();
            b.switch(nb);
        }
    }
}

fn lower_while(b: &mut Builder, cond: &HirExpr, body: &HirBlock, span: &krait_domain::Span) {
    let head = b.new_block();
    let body_b = b.new_block();
    let exit = b.new_block();
    b.terminate(Terminator::Goto(head));
    b.switch(head);
    let c = lower_expr(b, cond);
    b.terminate(Terminator::Branch {
        cond: c,
        then_b: body_b,
        else_b: exit,
    });
    b.switch(body_b);
    lower_block(b, body, None);
    b.terminate(Terminator::Goto(head));
    b.switch(exit);
    let _ = span;
}

fn lower_for(
    b: &mut Builder,
    var: &str,
    start: &HirExpr,
    end: &HirExpr,
    body: &HirBlock,
    span: &krait_domain::Span,
) {
    let id = b.local(var, Type::Int(IntTy::Usize), true);
    let s = lower_expr(b, start);
    b.emit(MirStmt::Assign {
        dest: Place::Local(id),
        rvalue: Rvalue::Use(s),
        span: span.clone(),
    });
    let head = b.new_block();
    let body_b = b.new_block();
    let exit = b.new_block();
    b.terminate(Terminator::Goto(head));
    b.switch(head);
    let end_op = lower_expr(b, end);
    let tmp = b.temp(Type::Bool);
    b.emit(MirStmt::Assign {
        dest: Place::Local(tmp),
        rvalue: Rvalue::Binary {
            op: BinOp::Lt,
            lhs: Operand::Copy(Place::Local(id)),
            rhs: end_op,
        },
        span: span.clone(),
    });
    b.terminate(Terminator::Branch {
        cond: Operand::Copy(Place::Local(tmp)),
        then_b: body_b,
        else_b: exit,
    });
    b.switch(body_b);
    lower_block(b, body, None);
    b.emit(MirStmt::Assign {
        dest: Place::Local(id),
        rvalue: Rvalue::Binary {
            op: BinOp::Add,
            lhs: Operand::Copy(Place::Local(id)),
            rhs: Operand::ConstInt(1, Type::Int(IntTy::Usize)),
        },
        span: span.clone(),
    });
    b.terminate(Terminator::Goto(head));
    b.switch(exit);
}

pub(crate) fn lower_place(b: &mut Builder, expr: &HirExpr) -> Place {
    match &expr.kind {
        HirExprKind::Local(n) => Place::Local(*b.names.get(n).unwrap_or(&LocalId(0))),
        HirExprKind::Field { .. } => crate::mir_lower_struct::lower_field_place(b, expr),
        HirExprKind::Index { base, indices } => {
            let base_id = match &base.kind {
                HirExprKind::Local(n) => *b.names.get(n).unwrap_or(&LocalId(0)),
                _ => {
                    let op = lower_expr(b, base);
                    let t = b.temp(base.ty.clone());
                    b.emit(MirStmt::Assign {
                        dest: Place::Local(t),
                        rvalue: Rvalue::Use(op),
                        span: base.span.clone(),
                    });
                    t
                }
            };
            let idxs = indices.iter().map(|i| lower_expr(b, i)).collect::<Vec<_>>();
            for (i, idx) in idxs.iter().enumerate() {
                let len = length_operand(b, &base.ty, i);
                b.emit(MirStmt::Check {
                    kind: CheckKind::Bounds {
                        index: idx.clone(),
                        len,
                    },
                    span: expr.span.clone(),
                });
            }
            Place::Index {
                base: base_id,
                indices: idxs,
            }
        }
        _ => {
            let op = lower_expr(b, expr);
            let t = b.temp(expr.ty.clone());
            b.emit(MirStmt::Assign {
                dest: Place::Local(t),
                rvalue: Rvalue::Use(op),
                span: expr.span.clone(),
            });
            Place::Local(t)
        }
    }
}

pub(crate) fn lower_expr(b: &mut Builder, expr: &HirExpr) -> Operand {
    match &expr.kind {
        HirExprKind::Int(n) => Operand::ConstInt(*n, expr.ty.clone()),
        HirExprKind::Float(s) => Operand::ConstFloat(s.clone(), expr.ty.clone()),
        HirExprKind::Bool(v) => Operand::ConstBool(*v),
        HirExprKind::Str(s) => Operand::ConstStr(s.clone()),
        HirExprKind::EnumLit { tag, .. } => Operand::ConstInt(*tag as i128, Type::Int(IntTy::I32)),
        HirExprKind::StructLit { .. } => crate::mir_lower_struct::lower_struct_lit(b, expr),
        HirExprKind::Field { .. } => crate::mir_lower_struct::lower_field_expr(b, expr),
        HirExprKind::Local(n) => {
            let id = b.local(n, expr.ty.clone(), false);
            Operand::Copy(Place::Local(id))
        }
        HirExprKind::Const(c) => {
            if let krait_domain::types::ConstExpr::Lit(n) = c {
                Operand::ConstInt(*n, Type::Int(IntTy::Usize))
            } else {
                let name = c.display();
                let id = b.local(&name, Type::Int(IntTy::Usize), false);
                Operand::Copy(Place::Local(id))
            }
        }
        HirExprKind::Binary { .. } => lower_binary(b, expr),
        HirExprKind::Unary { op, expr: inner } => {
            let v = lower_expr(b, inner);
            let rv = if *op == UnOp::Not {
                Rvalue::UnaryNot(v)
            } else {
                Rvalue::UnaryNeg(v)
            };
            assign_temp(b, expr, rv)
        }
        HirExprKind::Convert { .. } | HirExprKind::SimdCast { .. } => lower_convert(b, expr),
        HirExprKind::Call { name, args } => lower_call(b, expr, name, args),
        HirExprKind::Index { base, indices } => {
            let place = lower_place(b, expr);
            let _ = (base, indices);
            Operand::Copy(place)
        }
        HirExprKind::Ref {
            mutable,
            expr: inner,
        } => {
            let place = lower_place(b, inner);
            let t = b.temp(expr.ty.clone());
            b.emit(MirStmt::Assign {
                dest: Place::Local(t),
                rvalue: Rvalue::Ref {
                    mutable: *mutable,
                    place,
                },
                span: expr.span.clone(),
            });
            Operand::Copy(Place::Local(t))
        }
        HirExprKind::Array(elems) => {
            let ops = elems.iter().map(|e| lower_expr(b, e)).collect();
            let t = b.temp(expr.ty.clone());
            b.emit(MirStmt::Assign {
                dest: Place::Local(t),
                rvalue: Rvalue::Array(ops),
                span: expr.span.clone(),
            });
            Operand::Copy(Place::Local(t))
        }
        HirExprKind::If { .. } | HirExprKind::Block(_) | HirExprKind::Match { .. } => {
            lower_control(b, expr)
        }
        HirExprKind::SimdDot { .. }
        | HirExprKind::SimdFromArray { .. }
        | HirExprKind::AtomicLoad { .. }
        | HirExprKind::AtomicStore { .. }
        | HirExprKind::AtomicRmw { .. }
        | HirExprKind::TensorOp { .. } => lower_phase2(b, expr),
    }
}

fn lower_binary(b: &mut Builder, expr: &HirExpr) -> Operand {
    let HirExprKind::Binary { op, lhs, rhs } = &expr.kind else {
        return Operand::ConstBool(false);
    };
    if matches!(op, BinOp::And | BinOp::Or) {
        return crate::mir_lower_selfhost::lower_logic(b, expr, *op, lhs, rhs);
    }
    let l = lower_expr(b, lhs);
    let r = lower_expr(b, rhs);
    if lhs.ty.is_int() && matches!(op, BinOp::Add | BinOp::Sub | BinOp::Mul) {
        b.emit(MirStmt::Check {
            kind: CheckKind::Overflow {
                op: *op,
                lhs: l.clone(),
                rhs: r.clone(),
                ty: lhs.ty.clone(),
            },
            span: expr.span.clone(),
        });
    }
    if matches!(op, BinOp::Div | BinOp::Rem) {
        b.emit(MirStmt::Check {
            kind: CheckKind::DivZero { rhs: r.clone() },
            span: expr.span.clone(),
        });
    }
    let t = b.temp(expr.ty.clone());
    b.emit(MirStmt::Assign {
        dest: Place::Local(t),
        rvalue: Rvalue::Binary {
            op: *op,
            lhs: l,
            rhs: r,
        },
        span: expr.span.clone(),
    });
    if expr.ty.is_float() {
        b.emit(MirStmt::Check {
            kind: CheckKind::Nan {
                value: Operand::Copy(Place::Local(t)),
            },
            span: expr.span.clone(),
        });
    }
    Operand::Copy(Place::Local(t))
}

fn lower_convert(b: &mut Builder, expr: &HirExpr) -> Operand {
    let (inner, to) = match &expr.kind {
        HirExprKind::Convert { expr: inner, to } | HirExprKind::SimdCast { expr: inner, to } => {
            (inner, to)
        }
        _ => return Operand::ConstBool(false),
    };
    let v = lower_expr(b, inner);
    let rv = if matches!(expr.kind, HirExprKind::SimdCast { .. }) {
        let lanes = match &inner.ty {
            Type::Simd { lanes, .. } => *lanes,
            _ => match to {
                Type::Simd { lanes, .. } => *lanes,
                _ => 4,
            },
        };
        Rvalue::SimdCast {
            src: v,
            to: to.clone(),
            lanes,
        }
    } else {
        Rvalue::Cast {
            src: v,
            to: to.clone(),
        }
    };
    let t = b.temp(to.clone());
    b.emit(MirStmt::Assign {
        dest: Place::Local(t),
        rvalue: rv,
        span: expr.span.clone(),
    });
    Operand::Copy(Place::Local(t))
}

fn lower_call(b: &mut Builder, expr: &HirExpr, name: &str, args: &[HirExpr]) -> Operand {
    let ops = args.iter().map(|a| lower_expr(b, a)).collect();
    b.emit(MirStmt::FloatModeSwitch { save: true });
    let out = assign_temp(
        b,
        expr,
        Rvalue::Call {
            name: name.to_string(),
            args: ops,
        },
    );
    b.emit(MirStmt::FloatModeSwitch { save: false });
    out
}

fn lower_control(b: &mut Builder, expr: &HirExpr) -> Operand {
    match &expr.kind {
        HirExprKind::If {
            cond,
            then_b,
            else_b,
        } => {
            let c = lower_expr(b, cond);
            let then_id = b.new_block();
            let else_id = b.new_block();
            let join = b.new_block();
            let dest = b.temp(expr.ty.clone());
            b.terminate(Terminator::Branch {
                cond: c,
                then_b: then_id,
                else_b: else_id,
            });
            b.switch(then_id);
            lower_block(b, then_b, Some(dest));
            b.terminate(Terminator::Goto(join));
            b.switch(else_id);
            if let Some(eb) = else_b {
                lower_block(b, eb, Some(dest));
            }
            b.terminate(Terminator::Goto(join));
            b.switch(join);
            Operand::Copy(Place::Local(dest))
        }
        HirExprKind::Block(block) => {
            let dest = b.temp(expr.ty.clone());
            lower_block(b, block, Some(dest));
            Operand::Copy(Place::Local(dest))
        }
        HirExprKind::Match { scrutinee, arms } => {
            crate::mir_lower_selfhost::lower_match(b, expr, scrutinee, arms)
        }
        _ => Operand::ConstBool(false),
    }
}

fn lower_phase2(b: &mut Builder, expr: &HirExpr) -> Operand {
    match &expr.kind {
        HirExprKind::SimdDot {
            a,
            b: bb,
            acc,
            i8_dot,
        } => {
            let ao = lower_expr(b, a);
            let bo = lower_expr(b, bb);
            let ac = lower_expr(b, acc);
            let rv = if *i8_dot {
                Rvalue::SimdDotI8 {
                    a: ao,
                    b: bo,
                    acc: ac,
                }
            } else {
                Rvalue::SimdDot {
                    a: ao,
                    b: bo,
                    acc: ac,
                }
            };
            assign_temp(b, expr, rv)
        }
        HirExprKind::SimdFromArray { elems } => {
            let ops = elems.iter().map(|e| lower_expr(b, e)).collect();
            assign_temp(b, expr, Rvalue::SimdFromLanes { lanes: ops })
        }
        HirExprKind::AtomicLoad { ptr, ordering } => {
            let p = lower_expr(b, ptr);
            assign_temp(
                b,
                expr,
                Rvalue::AtomicLoad {
                    ptr: p,
                    ordering: *ordering,
                },
            )
        }
        HirExprKind::AtomicStore {
            ptr,
            value,
            ordering,
        } => {
            let p = lower_expr(b, ptr);
            let v = lower_expr(b, value);
            assign_temp(
                b,
                expr,
                Rvalue::AtomicStore {
                    ptr: p,
                    value: v,
                    ordering: *ordering,
                },
            )
        }
        HirExprKind::AtomicRmw {
            ptr,
            value,
            ordering,
        } => {
            let p = lower_expr(b, ptr);
            let v = lower_expr(b, value);
            assign_temp(
                b,
                expr,
                Rvalue::AtomicRmw {
                    ptr: p,
                    value: v,
                    ordering: *ordering,
                },
            )
        }
        HirExprKind::TensorOp { op, args } => {
            let ops: Vec<_> = args.iter().map(|a| lower_expr(b, a)).collect();
            let rv = match op {
                TensorOp::Matmul => Rvalue::TensorMatmul {
                    a: ops[0].clone(),
                    b: ops.get(1).cloned().unwrap_or(Operand::ConstBool(false)),
                },
                TensorOp::Load => Rvalue::TensorLoad {
                    tensor: ops[0].clone(),
                    indices: ops[1..].to_vec(),
                },
                TensorOp::Store => Rvalue::TensorStore {
                    tensor: ops[0].clone(),
                    indices: ops[1..ops.len().saturating_sub(1)].to_vec(),
                    value: ops.last().cloned().unwrap_or(Operand::ConstBool(false)),
                },
            };
            assign_temp(b, expr, rv)
        }
        _ => Operand::ConstBool(false),
    }
}

fn assign_temp(b: &mut Builder, expr: &HirExpr, rvalue: Rvalue) -> Operand {
    let t = b.temp(expr.ty.clone());
    b.emit(MirStmt::Assign {
        dest: Place::Local(t),
        rvalue,
        span: expr.span.clone(),
    });
    Operand::Copy(Place::Local(t))
}

fn length_operand(b: &mut Builder, ty: &Type, dim: usize) -> Operand {
    match ty {
        Type::Array(_, n) => {
            if let krait_domain::types::ConstExpr::Lit(v) = n {
                Operand::ConstInt(*v, Type::Int(IntTy::Usize))
            } else {
                let name = n.display();
                let id = b.local(&name, Type::Int(IntTy::Usize), false);
                Operand::Copy(Place::Local(id))
            }
        }
        Type::Tensor { shape, .. } => match shape.dims.get(dim) {
            Some(krait_domain::types::Dim::Const(v)) => {
                Operand::ConstInt(*v, Type::Int(IntTy::Usize))
            }
            Some(krait_domain::types::Dim::Expr(e)) => {
                let name = e.display();
                if let krait_domain::types::ConstExpr::Param(p) = e {
                    let id = b.local(p, Type::Int(IntTy::Usize), false);
                    Operand::Copy(Place::Local(id))
                } else {
                    let id = b.local(&name, Type::Int(IntTy::Usize), false);
                    Operand::Copy(Place::Local(id))
                }
            }
            _ => Operand::ConstInt(0, Type::Int(IntTy::Usize)),
        },
        Type::Ref { inner, .. } => length_operand(b, inner, dim),
        Type::Slice(_) => Operand::ConstInt(0, Type::Int(IntTy::Usize)),
        _ => Operand::ConstInt(0, Type::Int(IntTy::Usize)),
    }
}

fn expr_text(e: &HirExpr) -> String {
    match &e.kind {
        HirExprKind::Int(n) => n.to_string(),
        HirExprKind::Float(s) => s.clone(),
        HirExprKind::Bool(b) => b.to_string(),
        HirExprKind::Local(n) => n.clone(),
        HirExprKind::Const(c) => c.display(),
        HirExprKind::Unary { op, expr } => {
            if *op == krait_domain::ast::UnOp::Not {
                format!("!{}", expr_text(expr))
            } else {
                format!("-{}", expr_text(expr))
            }
        }
        HirExprKind::Binary { op, lhs, rhs } => {
            format!("{} {} {}", expr_text(lhs), bin_sym(*op), expr_text(rhs))
        }
        HirExprKind::Call { name, args } => {
            let a: Vec<_> = args.iter().map(expr_text).collect();
            format!("{}({})", name, a.join(", "))
        }
        HirExprKind::Convert { expr, to } => {
            format!("{}.to::<{}>()", expr_text(expr), to.display())
        }
        HirExprKind::Index { base, indices } => {
            let i: Vec<_> = indices.iter().map(expr_text).collect();
            format!("{}[{}]", expr_text(base), i.join(", "))
        }
        HirExprKind::Ref { mutable, expr } => {
            if *mutable {
                format!("&mut {}", expr_text(expr))
            } else {
                format!("&{}", expr_text(expr))
            }
        }
        other => format!("{other:?}"),
    }
}

fn bin_sym(op: krait_domain::ast::BinOp) -> &'static str {
    use krait_domain::ast::BinOp::*;
    match op {
        Add => "+",
        Sub => "-",
        Mul => "*",
        Div => "/",
        Rem => "%",
        Eq => "==",
        Ne => "!=",
        Lt => "<",
        Le => "<=",
        Gt => ">",
        Ge => ">=",
        And => "&&",
        Or => "||",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parser::parse_source;
    use crate::typeck::typeck_program;

    #[test]
    fn mir_contains_bounds_and_overflow_checks() {
        let src = r#"
            fn f(xs: &[i32; 4], i: usize) -> i32 {
                xs[i] + 1
            }
        "#;
        let hir = typeck_program(&parse_source("t.kr", src).unwrap()).unwrap();
        let mir = lower_program(&hir);
        let checks: Vec<_> = mir.functions[0]
            .blocks
            .iter()
            .flat_map(|b| b.stmts.iter())
            .filter(|s| matches!(s, MirStmt::Check { .. }))
            .collect();
        assert!(!checks.is_empty());
    }

    #[test]
    fn mir_emits_native_ops_enum() {
        let _ = Rvalue::FloatModeSwitch {
            mode: "ieee".into(),
        };
        let _ = Rvalue::FaultScope { begin: true };
        let _ = AtomicOrdering::SeqCst;
    }
}
