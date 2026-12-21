use crate::typeck::{lower_type_simple, Typeck};
use krait_domain::ast::*;
use krait_domain::hir::*;
use krait_domain::types::Type;
use std::collections::HashMap;

pub fn collect_structs(program: &Program) -> HashMap<String, Vec<(String, Type)>> {
    let mut structs = HashMap::new();
    for item in &program.items {
        if let Item::Struct(s) = item {
            structs.insert(s.name.clone(), Vec::new());
        }
    }
    for _ in 0..8 {
        for item in &program.items {
            if let Item::Struct(s) = item {
                let fields = s
                    .fields
                    .iter()
                    .map(|f| {
                        let ty = rewrite_named(lower_type_simple(&f.ty, &HashMap::new()), &structs);
                        (f.name.clone(), ty)
                    })
                    .collect();
                structs.insert(s.name.clone(), fields);
            }
        }
    }
    structs
}

pub fn rewrite_named(ty: Type, structs: &HashMap<String, Vec<(String, Type)>>) -> Type {
    match ty {
        Type::Enum(name) if name == "Buf" => Type::Buf,
        Type::Enum(name) => rewrite_named_struct(name, structs, false),
        Type::Param(name) => rewrite_named_struct(name, structs, true),
        Type::Ref { mutable, inner } => Type::Ref {
            mutable,
            inner: Box::new(rewrite_named(*inner, structs)),
        },
        Type::Array(elem, n) => Type::Array(Box::new(rewrite_named(*elem, structs)), n),
        Type::Slice(elem) => Type::Slice(Box::new(rewrite_named(*elem, structs))),
        Type::Ptr { mutable, inner } => Type::Ptr {
            mutable,
            inner: Box::new(rewrite_named(*inner, structs)),
        },
        Type::Fn { params, ret } => Type::Fn {
            params: params
                .into_iter()
                .map(|p| rewrite_named(p, structs))
                .collect(),
            ret: Box::new(rewrite_named(*ret, structs)),
        },
        other => other,
    }
}

fn rewrite_named_struct(
    name: String,
    structs: &HashMap<String, Vec<(String, Type)>>,
    param: bool,
) -> Type {
    if let Some(fields) = structs.get(&name) {
        Type::Struct {
            name,
            fields: fields.clone(),
        }
    } else if param {
        Type::Param(name)
    } else {
        Type::Enum(name)
    }
}

pub fn check_struct_lit(
    ck: &mut Typeck<'_>,
    name: &str,
    fields: &[(String, Expr)],
    span: krait_domain::Span,
) -> HirExpr {
    let Some(decl) = ck.structs.get(name).cloned() else {
        ck.err(&span, format!("unknown struct `{name}`"));
        return HirExpr {
            kind: HirExprKind::Bool(false),
            ty: Type::Error,
            span,
        };
    };
    let mut ordered = Vec::new();
    for (fname, fty) in &decl {
        let Some((_, expr)) = fields.iter().find(|(n, _)| n == fname) else {
            ck.err(&span, format!("missing field `{fname}` on `{name}`"));
            continue;
        };
        let h = ck.check_expr_pub(expr, Some(fty));
        ordered.push((fname.clone(), h));
    }
    for (fname, _) in fields {
        if !decl.iter().any(|(n, _)| n == fname) {
            ck.err(&span, format!("unknown field `{fname}` on `{name}`"));
        }
    }
    HirExpr {
        kind: HirExprKind::StructLit {
            name: name.to_string(),
            fields: ordered,
        },
        ty: Type::Struct {
            name: name.to_string(),
            fields: decl,
        },
        span,
    }
}

pub fn check_field(
    ck: &mut Typeck<'_>,
    base: &Expr,
    name: &str,
    span: krait_domain::Span,
) -> HirExpr {
    let b = ck.check_expr_pub(base, None);
    if let Some((_, ty)) = b.ty.field_ty(name) {
        return HirExpr {
            kind: HirExprKind::Field {
                base: Box::new(b),
                name: name.to_string(),
            },
            ty,
            span,
        };
    }
    let ty = if name == "len" {
        Type::Int(krait_domain::types::IntTy::Usize)
    } else {
        ck.err(&span, format!("unknown field `{name}`"));
        b.ty.clone()
    };
    HirExpr {
        kind: HirExprKind::Field {
            base: Box::new(b),
            name: name.to_string(),
        },
        ty,
        span,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parser::parse_source;
    use crate::typeck::typeck_program;
    use krait_domain::types::IntTy;

    #[test]
    fn module_prefixed_struct_keeps_fields() {
        let src = r#"
            mod toks {
                struct Tokens { n: i32 }
                fn make() -> Tokens { Tokens { n: 3 } }
            }
            use toks::Tokens;
            use toks::make;
            fn main() -> i32 {
                let t: Tokens = make();
                t.n
            }
        "#;
        let parsed = parse_source("t.kr", src).unwrap();
        let expanded = crate::modules::expand_modules("t.kr", parsed).unwrap();
        let hir = typeck_program(&expanded).expect("typeck");
        let main = hir.functions.iter().find(|f| f.name == "main").unwrap();
        match &main.body.tail.as_ref().unwrap().ty {
            Type::Int(IntTy::I32) => {}
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn nested_struct_field_assign_typecks() {
        let src = r#"
            struct Inner { err: i32 }
            struct Outer { tab: Inner }
            fn main() -> i32 {
                let mut o: Outer = Outer { tab: Inner { err: 0 } };
                o.tab.err = 1;
                o.tab.err
            }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        let hir = typeck_program(&p).expect("typeck");
        assert_eq!(hir.functions[0].ret, Type::Int(IntTy::I32));
    }

    #[test]
    fn collect_and_typeck_point_fields() {
        let src = r#"
            struct Point { x: i32, y: i32 }
            fn sum(p: Point) -> i32 { p.x + p.y }
            fn main() -> i32 {
                let p: Point = Point { x: 2, y: 3 };
                sum(p)
            }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        let structs = collect_structs(&p);
        assert_eq!(structs["Point"].len(), 2);
        let hir = typeck_program(&p).expect("typeck");
        assert_eq!(
            hir.functions[0].params[0].ty,
            Type::Struct {
                name: "Point".into(),
                fields: vec![
                    ("x".into(), Type::Int(IntTy::I32)),
                    ("y".into(), Type::Int(IntTy::I32)),
                ],
            }
        );
    }

    #[test]
    fn for_range_uppercase_bound_is_not_a_struct_literal() {
        let src = r#"
            fn f<const M: usize>() -> i32 {
                for i in 0..M { }
                0
            }
        "#;
        parse_source("t.kr", src).expect("for range");
    }

    #[test]
    fn typeck_rejects_missing_struct_field() {
        let src = r#"
            struct Point { x: i32, y: i32 }
            fn main() -> i32 {
                let p: Point = Point { x: 2 };
                0
            }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        assert!(typeck_program(&p).is_err());
    }
}
