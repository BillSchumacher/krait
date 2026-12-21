use crate::span::Span;
use crate::types::{ConstExpr, Type};

#[derive(Clone, Debug)]
pub struct Program {
    pub items: Vec<Item>,
    pub file: String,
}

#[derive(Clone, Debug)]
pub enum Item {
    Fn(FnItem),
    Struct(StructItem),
    Enum(EnumItem),
    Extern(ExternBlock),
    Mod(ModItem),
    Use(UseItem),
}

#[derive(Clone, Debug)]
pub struct ModItem {
    pub name: String,
    pub body: Option<Vec<Item>>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct UseItem {
    pub module: String,
    pub item: String,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct EnumItem {
    pub name: String,
    pub variants: Vec<String>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct ExternBlock {
    pub abi: String,
    pub functions: Vec<ExternFn>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct ExternFn {
    pub name: String,
    pub params: Vec<Param>,
    pub ret: Option<AstType>,
    pub requires: Vec<Expr>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct FnItem {
    pub public: bool,
    pub name: String,
    pub generics: Vec<GenericParam>,
    pub params: Vec<Param>,
    pub ret: Option<AstType>,
    pub requires: Vec<Expr>,
    pub ensures: Vec<Expr>,
    pub attrs: FnAttrs,
    pub body: Block,
    pub span: Span,
}

#[derive(Clone, Debug, Default)]
pub struct FnAttrs {
    pub forbid_nan: bool,
    pub total: bool,
    pub runtime_check: bool,
    pub specialize: bool,
    pub float_mode: Option<String>,
    pub export_name: Option<String>,
    pub extern_c: bool,
    pub callback: bool,
    pub gpu_kernel: bool,
    pub grad: bool,
}

#[derive(Clone, Debug)]
pub enum GenericParam {
    Type {
        name: String,
        span: Span,
    },
    Const {
        name: String,
        ty: AstType,
        span: Span,
    },
}

#[derive(Clone, Debug)]
pub struct Param {
    pub name: String,
    pub ty: AstType,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct StructItem {
    pub name: String,
    pub fields: Vec<Param>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum AstType {
    Named {
        name: String,
        args: Vec<TypeArg>,
        span: Span,
    },
    Ref {
        mutable: bool,
        inner: Box<AstType>,
        span: Span,
    },
    Array {
        elem: Box<AstType>,
        len: ConstExpr,
        span: Span,
    },
    Slice {
        elem: Box<AstType>,
        span: Span,
    },
    Ptr {
        mutable: bool,
        inner: Box<AstType>,
        span: Span,
    },
    Unit {
        span: Span,
    },
}

#[derive(Clone, Debug)]
pub enum TypeArg {
    Type(AstType),
    Const(ConstExpr),
    Shape(Vec<ConstExpr>),
}

#[derive(Clone, Debug)]
pub struct Block {
    pub stmts: Vec<Stmt>,
    pub tail: Option<Box<Expr>>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum Stmt {
    Let {
        mutable: bool,
        name: String,
        ty: Option<AstType>,
        init: Expr,
        span: Span,
    },
    Assign {
        target: Expr,
        value: Expr,
        span: Span,
    },
    Expr(Expr),
    While {
        cond: Expr,
        body: Block,
        span: Span,
    },
    For {
        var: String,
        start: Expr,
        end: Expr,
        body: Block,
        span: Span,
    },
    Return {
        value: Option<Expr>,
        span: Span,
    },
}

#[derive(Clone, Debug)]
pub struct Expr {
    pub kind: ExprKind,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum ExprKind {
    Int(i128),
    Float(String),
    Bool(bool),
    Str(String),
    Ident(String),
    Unary {
        op: UnOp,
        expr: Box<Expr>,
    },
    Binary {
        op: BinOp,
        lhs: Box<Expr>,
        rhs: Box<Expr>,
    },
    Call {
        callee: Box<Expr>,
        args: Vec<Expr>,
    },
    Method {
        recv: Box<Expr>,
        name: String,
        type_args: Vec<AstType>,
        args: Vec<Expr>,
    },
    Index {
        base: Box<Expr>,
        indices: Vec<Expr>,
    },
    Field {
        base: Box<Expr>,
        name: String,
    },
    Cast {
        expr: Box<Expr>,
        ty: AstType,
    },
    Ref {
        mutable: bool,
        expr: Box<Expr>,
    },
    Array(Vec<Expr>),
    If {
        cond: Box<Expr>,
        then_b: Block,
        else_b: Option<Block>,
    },
    Block(Block),
    Forall {
        vars: Vec<(String, Expr, Expr)>,
        body: Box<Expr>,
    },
    EnumLit {
        name: String,
        variant: String,
    },
    StructLit {
        name: String,
        fields: Vec<(String, Expr)>,
    },
    Match {
        scrutinee: Box<Expr>,
        arms: Vec<MatchArm>,
    },
}

#[derive(Clone, Debug)]
pub struct MatchArm {
    pub enum_name: Option<String>,
    pub variant: Option<String>,
    pub wildcard: bool,
    pub body: Expr,
    pub span: Span,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum UnOp {
    Neg,
    Not,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BinOp {
    Add,
    Sub,
    Mul,
    Div,
    Rem,
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    And,
    Or,
}

impl AstType {
    pub fn span(&self) -> &Span {
        match self {
            AstType::Named { span, .. }
            | AstType::Ref { span, .. }
            | AstType::Array { span, .. }
            | AstType::Slice { span, .. }
            | AstType::Ptr { span, .. }
            | AstType::Unit { span } => span,
        }
    }
}

impl Expr {
    pub fn ident(name: impl Into<String>, span: Span) -> Self {
        Self {
            kind: ExprKind::Ident(name.into()),
            span,
        }
    }
}

/// Lower a parsed type name into a domain `Type` when it is a primitive.
pub fn primitive_type(name: &str) -> Option<Type> {
    if name == "bool" {
        return Some(Type::Bool);
    }
    if name == "str" {
        return Some(Type::Str);
    }
    if let Some(i) = crate::types::IntTy::parse(name) {
        return Some(Type::Int(i));
    }
    if let Some(f) = crate::types::FloatTy::parse(name) {
        return Some(Type::Float(f));
    }
    None
}
