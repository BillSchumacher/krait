use crate::typeck::lower_type_simple;
use krait_domain::ast::*;
use krait_domain::hir::*;
use krait_domain::mir::AtomicOrdering;
use krait_domain::types::*;
use std::collections::HashMap;

pub fn simd_lanes(args: &[TypeArg]) -> u32 {
    args.iter()
        .find_map(|a| match a {
            TypeArg::Const(ConstExpr::Lit(n)) => Some(*n as u32),
            _ => None,
        })
        .unwrap_or(4)
}

pub fn lower_ptr(mutable: bool, inner: &AstType, generics: &HashMap<String, Type>) -> Type {
    Type::Ptr {
        mutable,
        inner: Box::new(lower_type_simple(inner, generics)),
    }
}

pub fn builtin_sig(name: &str) -> Option<(Vec<Type>, Type)> {
    match name {
        "simd_dot" => Some((
            vec![
                Type::Simd {
                    elem: Box::new(Type::Float(FloatTy::F32)),
                    lanes: 4,
                },
                Type::Simd {
                    elem: Box::new(Type::Float(FloatTy::F32)),
                    lanes: 4,
                },
                Type::Float(FloatTy::F32),
            ],
            Type::Float(FloatTy::F32),
        )),
        "simd_dot_i8" => Some((
            vec![
                Type::Simd {
                    elem: Box::new(Type::Int(IntTy::I8)),
                    lanes: 16,
                },
                Type::Simd {
                    elem: Box::new(Type::Int(IntTy::I8)),
                    lanes: 16,
                },
                Type::Int(IntTy::I32),
            ],
            Type::Int(IntTy::I32),
        )),
        "atomic_load_relaxed" | "atomic_load_acquire" | "atomic_load_seqcst" => Some((
            vec![Type::Ptr {
                mutable: true,
                inner: Box::new(Type::Int(IntTy::I64)),
            }],
            Type::Int(IntTy::I64),
        )),
        "atomic_store_relaxed" | "atomic_store_release" | "atomic_store_seqcst" => Some((
            vec![
                Type::Ptr {
                    mutable: true,
                    inner: Box::new(Type::Int(IntTy::I64)),
                },
                Type::Int(IntTy::I64),
            ],
            Type::Unit,
        )),
        "atomic_fetch_add_relaxed"
        | "atomic_fetch_add_acquire"
        | "atomic_fetch_add_release"
        | "atomic_fetch_add_acqrel"
        | "atomic_fetch_add_seqcst" => Some((
            vec![
                Type::Ptr {
                    mutable: true,
                    inner: Box::new(Type::Int(IntTy::I64)),
                },
                Type::Int(IntTy::I64),
            ],
            Type::Int(IntTy::I64),
        )),
        "fault_scope_begin" | "fault_scope_end" => Some((vec![], Type::Unit)),
        _ => None,
    }
}

pub fn builtin_call(name: &str, args: Vec<HirExpr>, span: krait_domain::Span) -> Option<HirExpr> {
    match name {
        "simd_dot" | "simd_dot_i8" => {
            let ty = if name == "simd_dot_i8" {
                Type::Int(IntTy::I32)
            } else {
                Type::Float(FloatTy::F32)
            };
            let a = args.first()?.clone();
            let b = args.get(1)?.clone();
            let acc = args.get(2).cloned().unwrap_or(HirExpr {
                kind: HirExprKind::Int(0),
                ty: ty.clone(),
                span: span.clone(),
            });
            Some(HirExpr {
                kind: HirExprKind::SimdDot {
                    a: Box::new(a),
                    b: Box::new(b),
                    acc: Box::new(acc),
                    i8_dot: name == "simd_dot_i8",
                },
                ty,
                span,
            })
        }
        "atomic_load_relaxed" | "atomic_load_acquire" | "atomic_load_seqcst" => {
            let ordering = match name {
                "atomic_load_acquire" => AtomicOrdering::Acquire,
                "atomic_load_seqcst" => AtomicOrdering::SeqCst,
                _ => AtomicOrdering::Relaxed,
            };
            Some(HirExpr {
                kind: HirExprKind::AtomicLoad {
                    ptr: Box::new(args.first()?.clone()),
                    ordering,
                },
                ty: Type::Int(IntTy::I64),
                span,
            })
        }
        "atomic_store_relaxed" | "atomic_store_release" | "atomic_store_seqcst" => {
            let ordering = match name {
                "atomic_store_release" => AtomicOrdering::Release,
                "atomic_store_seqcst" => AtomicOrdering::SeqCst,
                _ => AtomicOrdering::Relaxed,
            };
            Some(HirExpr {
                kind: HirExprKind::AtomicStore {
                    ptr: Box::new(args.first()?.clone()),
                    value: Box::new(args.get(1)?.clone()),
                    ordering,
                },
                ty: Type::Unit,
                span,
            })
        }
        "atomic_fetch_add_relaxed"
        | "atomic_fetch_add_acquire"
        | "atomic_fetch_add_release"
        | "atomic_fetch_add_acqrel"
        | "atomic_fetch_add_seqcst" => {
            let ordering = match name {
                "atomic_fetch_add_acquire" => AtomicOrdering::Acquire,
                "atomic_fetch_add_release" => AtomicOrdering::Release,
                "atomic_fetch_add_acqrel" => AtomicOrdering::AcqRel,
                "atomic_fetch_add_seqcst" => AtomicOrdering::SeqCst,
                _ => AtomicOrdering::Relaxed,
            };
            Some(HirExpr {
                kind: HirExprKind::AtomicRmw {
                    ptr: Box::new(args.first()?.clone()),
                    value: Box::new(args.get(1)?.clone()),
                    ordering,
                },
                ty: Type::Int(IntTy::I64),
                span,
            })
        }
        _ => None,
    }
}

pub fn simd_cast_ty(recv: &Type, to: Type) -> Type {
    match recv {
        Type::Simd { lanes, .. } => Type::Simd {
            elem: Box::new(match to {
                Type::Simd { elem, .. } => *elem,
                other => other,
            }),
            lanes: *lanes,
        },
        _ => to,
    }
}

pub fn array_as_simd(arr: HirExpr, expected: &Type) -> HirExpr {
    if let Type::Simd { .. } = expected {
        if let HirExprKind::Array(elems) = arr.kind {
            return HirExpr {
                kind: HirExprKind::SimdFromArray { elems },
                ty: expected.clone(),
                span: arr.span,
            };
        }
    }
    arr
}

pub fn extern_hir(f: &ExternFn) -> HirFn {
    let params = f
        .params
        .iter()
        .map(|p| HirParam {
            name: p.name.clone(),
            ty: lower_type_simple(&p.ty, &HashMap::new()),
            span: p.span.clone(),
        })
        .collect();
    let ret = f
        .ret
        .as_ref()
        .map(|t| lower_type_simple(t, &HashMap::new()))
        .unwrap_or(Type::Unit);
    HirFn {
        name: f.name.clone(),
        generics: vec![],
        params,
        ret,
        requires: vec![],
        ensures: vec![],
        attrs: FnAttrs {
            extern_c: true,
            ..FnAttrs::default()
        },
        body: HirBlock {
            stmts: vec![],
            tail: None,
            ty: Type::Unit,
            span: f.span.clone(),
        },
        span: f.span.clone(),
    }
}
