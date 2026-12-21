use crate::mir_lower::{lower_expr, Builder};
use krait_domain::ast::BinOp;
use krait_domain::hir::{HirExpr, HirMatchArm};
use krait_domain::mir::*;
use krait_domain::types::{IntTy, Type};

pub(crate) fn lower_match(
    b: &mut Builder,
    expr: &HirExpr,
    scrutinee: &HirExpr,
    arms: &[HirMatchArm],
) -> Operand {
    let scrut = lower_expr(b, scrutinee);
    let dest = b.temp(expr.ty.clone());
    let join = b.new_block();
    for arm in arms {
        let body_id = b.new_block();
        let next_id = b.new_block();
        if let Some(tag) = arm.tag {
            let t = b.temp(Type::Bool);
            b.emit(MirStmt::Assign {
                dest: Place::Local(t),
                rvalue: Rvalue::Binary {
                    op: BinOp::Eq,
                    lhs: scrut.clone(),
                    rhs: Operand::ConstInt(tag as i128, Type::Int(IntTy::I32)),
                },
                span: expr.span.clone(),
            });
            b.terminate(Terminator::Branch {
                cond: Operand::Copy(Place::Local(t)),
                then_b: body_id,
                else_b: next_id,
            });
        } else {
            b.terminate(Terminator::Goto(body_id));
        }
        b.switch(body_id);
        let v = lower_expr(b, &arm.body);
        b.emit(MirStmt::Assign {
            dest: Place::Local(dest),
            rvalue: Rvalue::Use(v),
            span: expr.span.clone(),
        });
        b.terminate(Terminator::Goto(join));
        b.switch(next_id);
    }
    b.terminate(Terminator::Goto(join));
    b.switch(join);
    Operand::Copy(Place::Local(dest))
}

pub(crate) fn lower_logic(
    b: &mut Builder,
    expr: &HirExpr,
    op: BinOp,
    lhs: &HirExpr,
    rhs: &HirExpr,
) -> Operand {
    let dest = b.temp(Type::Bool);
    let rhs_id = b.new_block();
    let short_id = b.new_block();
    let join = b.new_block();
    let l = lower_expr(b, lhs);
    let (then_b, else_b) = if op == BinOp::And {
        (rhs_id, short_id)
    } else {
        (short_id, rhs_id)
    };
    b.terminate(Terminator::Branch {
        cond: l,
        then_b,
        else_b,
    });
    b.switch(rhs_id);
    let r = lower_expr(b, rhs);
    b.emit(MirStmt::Assign {
        dest: Place::Local(dest),
        rvalue: Rvalue::Use(r),
        span: expr.span.clone(),
    });
    b.terminate(Terminator::Goto(join));
    b.switch(short_id);
    b.emit(MirStmt::Assign {
        dest: Place::Local(dest),
        rvalue: Rvalue::Use(Operand::ConstBool(op == BinOp::Or)),
        span: expr.span.clone(),
    });
    b.terminate(Terminator::Goto(join));
    b.switch(join);
    Operand::Copy(Place::Local(dest))
}

#[cfg(test)]
mod tests {
    use crate::pipeline::compile_to_mir;
    use krait_domain::mir::{Operand, Rvalue, Terminator};

    #[test]
    fn and_short_circuits_in_mir() {
        let src = r#"
            fn f(n: usize) -> i32 {
                if n > 0 && n < 10 { 1 } else { 0 }
            }
        "#;
        let fe = compile_to_mir("t.kr", src).expect("compile");
        let f = &fe.mir.functions[0];
        let branches = f
            .blocks
            .iter()
            .filter(|b| matches!(b.term, Terminator::Branch { .. }))
            .count();
        assert!(branches >= 2, "&& should lower to more than one branch");
        let used_and = f.blocks.iter().any(|b| {
            b.stmts.iter().any(|s| {
                matches!(
                    s,
                    krait_domain::mir::MirStmt::Assign {
                        rvalue: Rvalue::Binary {
                            op: krait_domain::ast::BinOp::And,
                            ..
                        },
                        ..
                    }
                )
            })
        });
        assert!(!used_and, "&& must not lower to a bitwise/eager and");
        let _ = Operand::ConstBool(true);
    }

    #[test]
    fn match_lowers_to_tag_branches() {
        let src = r#"
            enum Kind { Fn, Ident }
            fn tag(k: Kind) -> i32 {
                match k {
                    Kind::Fn => 1,
                    Kind::Ident => 2,
                }
            }
        "#;
        let fe = compile_to_mir("t.kr", src).expect("compile");
        let f = fe.mir.functions.iter().find(|f| f.name == "tag").unwrap();
        let eqs = f.blocks.iter().any(|b| {
            b.stmts.iter().any(|s| {
                matches!(
                    s,
                    krait_domain::mir::MirStmt::Assign {
                        rvalue: Rvalue::Binary {
                            op: krait_domain::ast::BinOp::Eq,
                            ..
                        },
                        ..
                    }
                )
            })
        });
        assert!(eqs, "match should compare enum tags");
    }
}
