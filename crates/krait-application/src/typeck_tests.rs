use super::*;
use crate::parser::parse_source;
use krait_domain::types::{FloatTy, IntTy, Type};

#[test]
fn typeck_accepts_bf16_and_fp8() {
    let src = r#"
        fn f(a: bf16, b: fp8_e4m3, c: fp8_e5m2, d: f16) -> f32 {
            a.to::<f32>()
        }
    "#;
    let p = parse_source("t.kr", src).unwrap();
    let hir = typeck_program(&p).expect("typeck");
    assert_eq!(hir.functions[0].params[0].ty, Type::Float(FloatTy::Bf16));
    assert_eq!(hir.functions[0].params[1].ty, Type::Float(FloatTy::Fp8E4M3));
}

#[test]
fn typeck_tensor_shape_normalized() {
    let src = r#"
        fn f<const B: usize, const M: usize, const K: usize>(
            a: &Tensor<f32, [B, M, K]>
        ) -> usize { B }
    "#;
    let p = parse_source("t.kr", src).unwrap();
    let hir = typeck_program(&p).unwrap();
    match &hir.functions[0].params[0].ty {
        Type::Ref { inner, .. } => match inner.as_ref() {
            Type::Tensor { shape, .. } => assert_eq!(shape.dims.len(), 3),
            other => panic!("{other:?}"),
        },
        other => panic!("{other:?}"),
    }
}

#[test]
fn typeck_unary_not_is_bool() {
    let src = r#"
        fn f(b: bool) -> bool { !b }
    "#;
    let p = parse_source("t.kr", src).unwrap();
    let hir = typeck_program(&p).expect("typeck");
    assert_eq!(hir.functions[0].ret, Type::Bool);
}

#[test]
fn typeck_str_and_enum_match() {
    let src = r#"
        enum Kind { Fn, Ident, Eof }
        fn tag(k: Kind) -> i32 {
            match k {
                Kind::Fn => 1,
                Kind::Ident => 2,
                Kind::Eof => 0,
            }
        }
        fn n() -> usize { str_len("abcd") }
    "#;
    let p = parse_source("t.kr", src).unwrap();
    let hir = typeck_program(&p).expect("typeck");
    assert_eq!(hir.functions[0].params[0].ty, Type::Enum("Kind".into()));
    assert_eq!(hir.functions[1].ret, Type::Int(IntTy::Usize));
}

#[test]
fn typeck_argv_builtins() {
    let src = r#"
        fn n() -> usize { arg_count() }
        fn a() -> str { arg(0) }
    "#;
    let p = parse_source("t.kr", src).unwrap();
    let hir = typeck_program(&p).expect("typeck");
    assert_eq!(hir.functions[0].ret, Type::Int(IntTy::Usize));
    assert_eq!(hir.functions[1].ret, Type::Str);
}

#[test]
fn typeck_rejects_unknown_type_usage() {
    let src = "fn f() -> i32 { true }";
    let p = parse_source("t.kr", src).unwrap();
    assert!(typeck_program(&p).is_err());
}

#[test]
fn typeck_rejects_unknown_enum_variant() {
    let src = r#"
        enum Kind { Fn }
        fn f() -> Kind { Kind::Nope }
    "#;
    let p = parse_source("t.kr", src).unwrap();
    assert!(typeck_program(&p).is_err());
}
