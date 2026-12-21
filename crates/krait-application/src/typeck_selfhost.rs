use crate::typeck::Typeck;
use krait_domain::ast::*;
use krait_domain::hir::*;
use krait_domain::types::{IntTy, Type};
use std::collections::HashMap;

pub fn collect_enums(program: &Program) -> HashMap<String, Vec<String>> {
    let mut enums = HashMap::new();
    for item in &program.items {
        if let Item::Enum(e) = item {
            enums.insert(e.name.clone(), e.variants.clone());
        }
    }
    enums
}

pub fn builtin_sig(name: &str) -> Option<(Vec<Type>, Type)> {
    match name {
        "str_len" => Some((vec![Type::Str], Type::Int(IntTy::Usize))),
        "str_byte" => Some((
            vec![Type::Str, Type::Int(IntTy::Usize)],
            Type::Int(IntTy::U8),
        )),
        "read_file" => Some((vec![Type::Str], Type::Str)),
        "write_file" => Some((vec![Type::Str, Type::Str], Type::Int(IntTy::I32))),
        "print_i32" => Some((vec![Type::Int(IntTy::I32)], Type::Unit)),
        "print_str" | "eprint_str" => Some((vec![Type::Str], Type::Unit)),
        "file_ok" => Some((vec![Type::Str], Type::Int(IntTy::I32))),
        "buf_new" => Some((vec![], Type::Buf)),
        "buf_push" => Some((
            vec![
                Type::Ref {
                    mutable: true,
                    inner: Box::new(Type::Buf),
                },
                Type::Int(IntTy::U8),
            ],
            Type::Unit,
        )),
        "buf_len" => Some((
            vec![Type::Ref {
                mutable: false,
                inner: Box::new(Type::Buf),
            }],
            Type::Int(IntTy::Usize),
        )),
        "buf_byte" => Some((
            vec![
                Type::Ref {
                    mutable: false,
                    inner: Box::new(Type::Buf),
                },
                Type::Int(IntTy::Usize),
            ],
            Type::Int(IntTy::U8),
        )),
        "buf_str" => Some((
            vec![Type::Ref {
                mutable: false,
                inner: Box::new(Type::Buf),
            }],
            Type::Str,
        )),
        "arg_count" => Some((vec![], Type::Int(IntTy::Usize))),
        "arg" => Some((vec![Type::Int(IntTy::Usize)], Type::Str)),
        "exec" => Some((
            vec![
                Type::Str,
                Type::Ref {
                    mutable: false,
                    inner: Box::new(Type::Buf),
                },
            ],
            Type::Int(IntTy::I32),
        )),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use krait_domain::types::IntTy;

    #[test]
    fn buf_builtins_take_refs_and_return_bytes() {
        let (params, ret) = builtin_sig("buf_new").unwrap();
        assert!(params.is_empty());
        assert_eq!(ret, Type::Buf);
        let (params, ret) = builtin_sig("buf_push").unwrap();
        assert_eq!(params[1], Type::Int(IntTy::U8));
        assert_eq!(ret, Type::Unit);
        assert_eq!(builtin_sig("buf_len").unwrap().1, Type::Int(IntTy::Usize));
        assert_eq!(builtin_sig("buf_byte").unwrap().1, Type::Int(IntTy::U8));
        assert_eq!(builtin_sig("buf_str").unwrap().1, Type::Str);
        assert_eq!(builtin_sig("arg_count").unwrap().1, Type::Int(IntTy::Usize));
        assert_eq!(builtin_sig("arg").unwrap().1, Type::Str);
        let (params, ret) = builtin_sig("exec").unwrap();
        assert_eq!(params[0], Type::Str);
        assert!(matches!(params[1], Type::Ref { mutable: false, .. }));
        assert_eq!(ret, Type::Int(IntTy::I32));
        assert_eq!(builtin_sig("eprint_str").unwrap().1, Type::Unit);
        assert_eq!(builtin_sig("file_ok").unwrap().1, Type::Int(IntTy::I32));
    }
}

pub fn check_unary(
    ck: &mut Typeck<'_>,
    op: krait_domain::ast::UnOp,
    expr: &krait_domain::ast::Expr,
    expected: Option<&Type>,
    span: krait_domain::Span,
) -> HirExpr {
    let e = ck.check_expr_pub(expr, expected);
    if op == krait_domain::ast::UnOp::Not && e.ty != Type::Bool && e.ty != Type::Error {
        ck.err(&span, "unary `!` requires a bool");
    }
    let ty = if op == krait_domain::ast::UnOp::Not {
        Type::Bool
    } else {
        e.ty.clone()
    };
    HirExpr {
        kind: HirExprKind::Unary {
            op,
            expr: Box::new(e),
        },
        ty,
        span,
    }
}

pub fn check_enum_lit(
    tag: Option<i32>,
    name: &str,
    variant: &str,
    span: krait_domain::Span,
) -> HirExpr {
    HirExpr {
        kind: HirExprKind::EnumLit {
            name: name.to_string(),
            variant: variant.to_string(),
            tag: tag.unwrap_or(0),
        },
        ty: Type::Enum(name.to_string()),
        span,
    }
}

pub fn check_match(
    ck: &mut Typeck<'_>,
    scrutinee: &Expr,
    arms: &[MatchArm],
    expected: Option<&Type>,
    span: krait_domain::Span,
) -> HirExpr {
    let scrut = ck.check_expr_pub(scrutinee, None);
    let mut harams = Vec::new();
    let mut ty = expected.cloned().unwrap_or(Type::Error);
    for arm in arms {
        let tag = if arm.wildcard {
            None
        } else {
            let en = arm.enum_name.clone().unwrap_or_default();
            let vn = arm.variant.clone().unwrap_or_default();
            ck.enum_tag(&en, &vn, &arm.span)
        };
        let body = ck.check_expr_pub(&arm.body, expected.or(Some(&ty)));
        if ty == Type::Error {
            ty = body.ty.clone();
        }
        harams.push(HirMatchArm { tag, body });
    }
    HirExpr {
        kind: HirExprKind::Match {
            scrutinee: Box::new(scrut),
            arms: harams,
        },
        ty,
        span,
    }
}
