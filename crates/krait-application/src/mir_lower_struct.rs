use crate::mir_lower::{lower_expr, Builder};
use krait_domain::hir::*;
use krait_domain::mir::*;
use krait_domain::types::Type;

pub(crate) fn lower_struct_lit(b: &mut Builder, expr: &HirExpr) -> Operand {
    let HirExprKind::StructLit { fields, .. } = &expr.kind else {
        return Operand::ConstBool(false);
    };
    let ops = fields.iter().map(|(_, e)| lower_expr(b, e)).collect();
    let t = b.temp(expr.ty.clone());
    b.emit(MirStmt::Assign {
        dest: Place::Local(t),
        rvalue: Rvalue::Struct(ops),
        span: expr.span.clone(),
    });
    Operand::Copy(Place::Local(t))
}

pub(crate) fn lower_field_place(b: &mut Builder, expr: &HirExpr) -> Place {
    let HirExprKind::Field { base, name } = &expr.kind else {
        return Place::Local(LocalId(0));
    };
    let base_id = place_base(b, base);
    let index = base.ty.field_ty(name).map(|(i, _)| i).unwrap_or(0);
    Place::Field {
        base: base_id,
        index,
    }
}

fn place_base(b: &mut Builder, base: &HirExpr) -> LocalId {
    match &base.kind {
        HirExprKind::Local(n) => *b.names.get(n).unwrap_or(&LocalId(0)),
        HirExprKind::Field { .. } => {
            let place = lower_field_place(b, base);
            let t = b.temp(Type::Ref {
                mutable: true,
                inner: Box::new(base.ty.clone()),
            });
            b.emit(MirStmt::Assign {
                dest: Place::Local(t),
                rvalue: Rvalue::Ref {
                    mutable: true,
                    place,
                },
                span: base.span.clone(),
            });
            t
        }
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
    }
}

pub(crate) fn lower_field_expr(b: &mut Builder, expr: &HirExpr) -> Operand {
    Operand::Copy(lower_field_place(b, expr))
}
