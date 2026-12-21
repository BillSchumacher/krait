use crate::typeck::lower_type_simple;
use krait_domain::ast::{TypeArg};
use krait_domain::shape::normalize_shape;
use krait_domain::types::{FloatTy, Shape, Type};
use std::collections::HashMap;

pub fn lower_device_tensor(args: &[TypeArg], generics: &HashMap<String, Type>) -> Type {
    let elem = args
        .iter()
        .find_map(|a| match a {
            TypeArg::Type(t) => Some(lower_type_simple(t, generics)),
            _ => None,
        })
        .unwrap_or(Type::Float(FloatTy::F32));
    let shape = args
        .iter()
        .find_map(|a| match a {
            TypeArg::Shape(dims) => Some(normalize_shape(&crate::shape_solve::shape_from_dims(dims))),
            _ => None,
        })
        .unwrap_or(Shape { dims: vec![] });
    let device = args
        .iter()
        .rev()
        .find_map(device_name)
        .unwrap_or_else(|| "cuda".into());
    Type::DeviceTensor {
        elem: Box::new(elem),
        shape,
        device,
    }
}

fn device_name(arg: &TypeArg) -> Option<String> {
    let name = match arg {
        TypeArg::Type(krait_domain::ast::AstType::Named { name, .. }) => name.as_str(),
        TypeArg::Const(krait_domain::types::ConstExpr::Param(name)) => name.as_str(),
        _ => return None,
    };
    if name == "cuda" || name == "metal" || name == "cpu" {
        Some(name.to_string())
    } else {
        None
    }
}

pub fn lower_ml_named(
    name: &str,
    args: &[TypeArg],
    generics: &HashMap<String, Type>,
) -> Option<Type> {
    match name {
        "DeviceTensor" => Some(lower_device_tensor(args, generics)),
        "Tensor" => {
            let elem = args
                .iter()
                .find_map(|a| match a {
                    TypeArg::Type(t) => Some(lower_type_simple(t, generics)),
                    _ => None,
                })
                .unwrap_or(Type::Float(FloatTy::F32));
            let shape = args
                .iter()
                .find_map(|a| match a {
                    TypeArg::Shape(dims) => {
                        Some(normalize_shape(&crate::shape_solve::shape_from_dims(dims)))
                    }
                    _ => None,
                })
                .unwrap_or(Shape { dims: vec![] });
            Some(Type::Tensor {
                elem: Box::new(elem),
                shape,
            })
        }
        "Simd" => {
            let elem = args
                .first()
                .and_then(|a| match a {
                    TypeArg::Type(t) => Some(lower_type_simple(t, generics)),
                    _ => None,
                })
                .unwrap_or(Type::Float(FloatTy::F32));
            Some(Type::Simd {
                elem: Box::new(elem),
                lanes: crate::typeck_phase2::simd_lanes(args),
            })
        }
        _ => None,
    }
}

pub fn device_mismatch(got: &Type, expected: &Type) -> bool {
    match (got, expected) {
        (Type::DeviceTensor { device: a, .. }, Type::DeviceTensor { device: b, .. }) => a != b,
        (Type::DeviceTensor { .. }, Type::Tensor { .. })
        | (Type::Tensor { .. }, Type::DeviceTensor { .. }) => true,
        (Type::Ref { inner: a, .. }, Type::Ref { inner: b, .. }) => device_mismatch(a, b),
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use krait_domain::types::{Dim, Type};

    #[test]
    fn host_tensor_mismatches_device_tensor() {
        let host = Type::Tensor {
            elem: Box::new(Type::Float(FloatTy::F32)),
            shape: Shape {
                dims: vec![Dim::Const(4)],
            },
        };
        let dev = Type::DeviceTensor {
            elem: Box::new(Type::Float(FloatTy::F32)),
            shape: Shape {
                dims: vec![Dim::Const(4)],
            },
            device: "cuda".into(),
        };
        assert!(device_mismatch(&host, &dev));
        assert!(!device_mismatch(&dev, &dev));
    }
}
