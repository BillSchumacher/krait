use serde::{Deserialize, Serialize};

/// Integer, float, and composite types in Krait.
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum Type {
    Bool,
    Int(IntTy),
    Float(FloatTy),
    Array(Box<Type>, ConstExpr),
    Slice(Box<Type>),
    Ref { mutable: bool, inner: Box<Type> },
    Tensor { elem: Box<Type>, shape: Shape },
    DeviceTensor {
        elem: Box<Type>,
        shape: Shape,
        device: String,
    },
    Simd { elem: Box<Type>, lanes: u32 },
    Ptr { mutable: bool, inner: Box<Type> },
    Str,
    Enum(String),
    Struct {
        name: String,
        fields: Vec<(String, Type)>,
    },
    Buf,
    Param(String),
    ConstParam(String),
    Unit,
    Never,
    Fn { params: Vec<Type>, ret: Box<Type> },
    Error,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum IntTy {
    I8,
    I16,
    I32,
    I64,
    Isize,
    U8,
    U16,
    U32,
    U64,
    Usize,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum FloatTy {
    F16,
    Bf16,
    Fp8E4M3,
    Fp8E5M2,
    F32,
    F64,
}

/// A dimension in a tensor shape: constant, const-generic expression, or symbolic.
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum Dim {
    Const(i128),
    Expr(ConstExpr),
    Symbol(String),
}

#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct Shape {
    pub dims: Vec<Dim>,
}

/// Compile-time integer expression over const generics.
#[derive(Clone, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum ConstExpr {
    Lit(i128),
    Param(String),
    Binary {
        op: ConstOp,
        lhs: Box<ConstExpr>,
        rhs: Box<ConstExpr>,
    },
    Min(Box<ConstExpr>, Box<ConstExpr>),
    Max(Box<ConstExpr>, Box<ConstExpr>),
    CeilDiv(Box<ConstExpr>, Box<ConstExpr>),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum ConstOp {
    Add,
    Sub,
    Mul,
    Div,
    Rem,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Linearity {
    Linear,
    Affine,
    Copy,
}

impl IntTy {
    pub fn parse(name: &str) -> Option<Self> {
        Some(match name {
            "i8" => Self::I8,
            "i16" => Self::I16,
            "i32" => Self::I32,
            "i64" => Self::I64,
            "isize" => Self::Isize,
            "u8" => Self::U8,
            "u16" => Self::U16,
            "u32" => Self::U32,
            "u64" => Self::U64,
            "usize" => Self::Usize,
            _ => return None,
        })
    }

    pub fn bits(self) -> u32 {
        match self {
            Self::I8 | Self::U8 => 8,
            Self::I16 | Self::U16 => 16,
            Self::I32 | Self::U32 => 32,
            Self::I64 | Self::U64 | Self::Isize | Self::Usize => 64,
        }
    }

    pub fn signed(self) -> bool {
        matches!(
            self,
            Self::I8 | Self::I16 | Self::I32 | Self::I64 | Self::Isize
        )
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::I8 => "i8",
            Self::I16 => "i16",
            Self::I32 => "i32",
            Self::I64 => "i64",
            Self::Isize => "isize",
            Self::U8 => "u8",
            Self::U16 => "u16",
            Self::U32 => "u32",
            Self::U64 => "u64",
            Self::Usize => "usize",
        }
    }

    pub fn min(self) -> i128 {
        if self.signed() {
            -(1i128 << (self.bits() - 1))
        } else {
            0
        }
    }

    pub fn max(self) -> i128 {
        if self.signed() {
            (1i128 << (self.bits() - 1)) - 1
        } else {
            (1i128 << self.bits()) - 1
        }
    }
}

impl FloatTy {
    pub fn parse(name: &str) -> Option<Self> {
        Some(match name {
            "f16" => Self::F16,
            "bf16" => Self::Bf16,
            "fp8_e4m3" => Self::Fp8E4M3,
            "fp8_e5m2" => Self::Fp8E5M2,
            "f32" => Self::F32,
            "f64" => Self::F64,
            _ => return None,
        })
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::F16 => "f16",
            Self::Bf16 => "bf16",
            Self::Fp8E4M3 => "fp8_e4m3",
            Self::Fp8E5M2 => "fp8_e5m2",
            Self::F32 => "f32",
            Self::F64 => "f64",
        }
    }

    pub fn bits(self) -> u32 {
        match self {
            Self::Fp8E4M3 | Self::Fp8E5M2 => 8,
            Self::F16 | Self::Bf16 => 16,
            Self::F32 => 32,
            Self::F64 => 64,
        }
    }

    /// True when conversion to `dst` is a widening (exact) conversion.
    pub fn widens_to(self, dst: FloatTy) -> bool {
        self.precision_rank() < dst.precision_rank()
            || (self == FloatTy::Bf16 && dst == FloatTy::F32)
    }

    fn precision_rank(self) -> u8 {
        match self {
            Self::Fp8E4M3 | Self::Fp8E5M2 => 1,
            Self::F16 | Self::Bf16 => 2,
            Self::F32 => 3,
            Self::F64 => 4,
        }
    }
}

impl Type {
    pub fn linearity(&self) -> Linearity {
        match self {
            Type::Bool | Type::Int(_) | Type::Float(_) | Type::Unit | Type::Never => {
                Linearity::Copy
            }
            Type::Str | Type::Enum(_) => Linearity::Copy,
            Type::Struct { fields, .. } => {
                if fields.iter().any(|(_, t)| t.linearity() == Linearity::Linear) {
                    Linearity::Linear
                } else {
                    Linearity::Copy
                }
            }
            Type::Buf => Linearity::Linear,
            Type::Ptr { .. } => Linearity::Copy,
            Type::Ref { mutable: false, .. } => Linearity::Copy,
            // Mutable references are exclusive, but they may be used more than
            // once in sequence. The borrow checker rejects overlapping loans.
            Type::Ref { mutable: true, .. } => Linearity::Affine,
            Type::Array(inner, _) | Type::Simd { elem: inner, .. } => inner.linearity(),
            Type::Slice(_) => Linearity::Copy,
            Type::Tensor { .. } | Type::DeviceTensor { .. } => Linearity::Linear,
            Type::Param(_) | Type::ConstParam(_) | Type::Fn { .. } | Type::Error => Linearity::Copy,
        }
    }

    pub fn is_float(&self) -> bool {
        matches!(self, Type::Float(_))
    }

    pub fn is_int(&self) -> bool {
        matches!(self, Type::Int(_))
    }

    pub fn is_numeric(&self) -> bool {
        self.is_float() || self.is_int()
    }

    pub fn display(&self) -> String {
        match self {
            Type::Bool => "bool".into(),
            Type::Int(t) => t.name().into(),
            Type::Float(t) => t.name().into(),
            Type::Array(t, n) => format!("[{}; {}]", t.display(), n.display()),
            Type::Slice(t) => format!("[{}]", t.display()),
            Type::Ref { mutable, inner } => {
                if *mutable {
                    format!("&mut {}", inner.display())
                } else {
                    format!("&{}", inner.display())
                }
            }
            Type::Tensor { elem, shape } => {
                format!("Tensor<{}, {}>", elem.display(), shape.display())
            }
            Type::DeviceTensor {
                elem,
                shape,
                device,
            } => format!(
                "DeviceTensor<{}, {}, {}>",
                elem.display(),
                shape.display(),
                device
            ),
            Type::Simd { elem, lanes } => format!("Simd<{}, {}>", elem.display(), lanes),
            Type::Ptr { mutable, inner } => {
                if *mutable {
                    format!("*mut {}", inner.display())
                } else {
                    format!("*const {}", inner.display())
                }
            }
            Type::Str => "str".into(),
            Type::Enum(n) => n.clone(),
            Type::Struct { name, .. } => name.clone(),
            Type::Buf => "Buf".into(),
            Type::Param(n) | Type::ConstParam(n) => n.clone(),
            Type::Unit => "()".into(),
            Type::Never => "!".into(),
            Type::Fn { params, ret } => {
                let ps: Vec<_> = params.iter().map(Type::display).collect();
                format!("fn({}) -> {}", ps.join(", "), ret.display())
            }
            Type::Error => "<error>".into(),
        }
    }

    pub fn struct_fields(&self) -> Option<&[(String, Type)]> {
        match self {
            Type::Struct { fields, .. } => Some(fields),
            Type::Ref { inner, .. } => inner.struct_fields(),
            _ => None,
        }
    }

    pub fn field_ty(&self, name: &str) -> Option<(u32, Type)> {
        let fields = self.struct_fields()?;
        fields
            .iter()
            .enumerate()
            .find(|(_, (n, _))| n == name)
            .map(|(i, (_, t))| (i as u32, t.clone()))
    }
}

impl ConstExpr {
    pub fn display(&self) -> String {
        match self {
            ConstExpr::Lit(n) => n.to_string(),
            ConstExpr::Param(p) => p.clone(),
            ConstExpr::Binary { op, lhs, rhs } => {
                format!("({} {} {})", lhs.display(), op.symbol(), rhs.display())
            }
            ConstExpr::Min(a, b) => format!("min({}, {})", a.display(), b.display()),
            ConstExpr::Max(a, b) => format!("max({}, {})", a.display(), b.display()),
            ConstExpr::CeilDiv(a, b) => format!("ceil_div({}, {})", a.display(), b.display()),
        }
    }
}

impl ConstOp {
    pub fn symbol(self) -> &'static str {
        match self {
            ConstOp::Add => "+",
            ConstOp::Sub => "-",
            ConstOp::Mul => "*",
            ConstOp::Div => "/",
            ConstOp::Rem => "%",
        }
    }
}

impl Shape {
    pub fn display(&self) -> String {
        let ds: Vec<_> = self.dims.iter().map(Dim::display).collect();
        format!("[{}]", ds.join(", "))
    }
}

impl Dim {
    pub fn display(&self) -> String {
        match self {
            Dim::Const(n) => n.to_string(),
            Dim::Expr(e) => e.display(),
            Dim::Symbol(s) => s.clone(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn phase1_float_types_parse() {
        for name in ["f16", "bf16", "fp8_e4m3", "fp8_e5m2", "f32", "f64"] {
            assert!(FloatTy::parse(name).is_some(), "{name}");
        }
    }

    #[test]
    fn bf16_widens_to_f32() {
        assert!(FloatTy::Bf16.widens_to(FloatTy::F32));
        assert!(!FloatTy::F32.widens_to(FloatTy::Bf16));
    }

    #[test]
    fn scalars_are_copy_tensors_are_linear() {
        assert_eq!(Type::Float(FloatTy::Bf16).linearity(), Linearity::Copy);
        let t = Type::Tensor {
            elem: Box::new(Type::Float(FloatTy::F32)),
            shape: Shape {
                dims: vec![Dim::Const(2), Dim::Const(2)],
            },
        };
        assert_eq!(t.linearity(), Linearity::Linear);
    }

    #[test]
    fn struct_of_copy_fields_is_copy_buf_is_linear() {
        let p = Type::Struct {
            name: "Point".into(),
            fields: vec![
                ("x".into(), Type::Int(IntTy::I32)),
                ("y".into(), Type::Int(IntTy::I32)),
            ],
        };
        assert_eq!(p.linearity(), Linearity::Copy);
        assert_eq!(p.field_ty("y"), Some((1, Type::Int(IntTy::I32))));
        assert_eq!(Type::Buf.linearity(), Linearity::Linear);
        assert_eq!(Type::Buf.display(), "Buf");
        let mut_ref = Type::Ref {
            mutable: true,
            inner: Box::new(Type::Buf),
        };
        assert_eq!(mut_ref.linearity(), Linearity::Affine);
    }
}
