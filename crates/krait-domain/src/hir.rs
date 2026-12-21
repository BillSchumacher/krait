use crate::ast::{BinOp, FnAttrs, UnOp};
use crate::span::Span;
use crate::types::{ConstExpr, Type};

#[derive(Clone, Debug)]
pub struct HirProgram {
    pub functions: Vec<HirFn>,
    pub file: String,
}

#[derive(Clone, Debug)]
pub struct HirFn {
    pub name: String,
    pub generics: Vec<HirGeneric>,
    pub params: Vec<HirParam>,
    pub ret: Type,
    pub requires: Vec<HirExpr>,
    pub ensures: Vec<HirExpr>,
    pub attrs: FnAttrs,
    pub body: HirBlock,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum HirGeneric {
    Type(String),
    Const { name: String, ty: Type },
}

#[derive(Clone, Debug)]
pub struct HirParam {
    pub name: String,
    pub ty: Type,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct HirBlock {
    pub stmts: Vec<HirStmt>,
    pub tail: Option<Box<HirExpr>>,
    pub ty: Type,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum HirStmt {
    Let {
        mutable: bool,
        name: String,
        ty: Type,
        init: HirExpr,
        span: Span,
    },
    Assign {
        target: HirExpr,
        value: HirExpr,
        span: Span,
    },
    Expr(HirExpr),
    While {
        cond: HirExpr,
        body: HirBlock,
        span: Span,
    },
    For {
        var: String,
        start: HirExpr,
        end: HirExpr,
        body: HirBlock,
        span: Span,
    },
    Return {
        value: Option<HirExpr>,
        span: Span,
    },
}

#[derive(Clone, Debug)]
pub struct HirExpr {
    pub kind: HirExprKind,
    pub ty: Type,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum HirExprKind {
    Int(i128),
    Float(String),
    Bool(bool),
    Str(String),
    EnumLit {
        name: String,
        variant: String,
        tag: i32,
    },
    StructLit {
        name: String,
        fields: Vec<(String, HirExpr)>,
    },
    Field {
        base: Box<HirExpr>,
        name: String,
    },
    Match {
        scrutinee: Box<HirExpr>,
        arms: Vec<HirMatchArm>,
    },
    Local(String),
    Unary {
        op: UnOp,
        expr: Box<HirExpr>,
    },
    Binary {
        op: BinOp,
        lhs: Box<HirExpr>,
        rhs: Box<HirExpr>,
    },
    Call {
        name: String,
        args: Vec<HirExpr>,
    },
    Convert {
        expr: Box<HirExpr>,
        to: Type,
    },
    Index {
        base: Box<HirExpr>,
        indices: Vec<HirExpr>,
    },
    Ref {
        mutable: bool,
        expr: Box<HirExpr>,
    },
    Array(Vec<HirExpr>),
    If {
        cond: Box<HirExpr>,
        then_b: HirBlock,
        else_b: Option<HirBlock>,
    },
    Block(HirBlock),
    Const(ConstExpr),
    SimdCast {
        expr: Box<HirExpr>,
        to: Type,
    },
    SimdDot {
        a: Box<HirExpr>,
        b: Box<HirExpr>,
        acc: Box<HirExpr>,
        i8_dot: bool,
    },
    SimdFromArray {
        elems: Vec<HirExpr>,
    },
    AtomicLoad {
        ptr: Box<HirExpr>,
        ordering: crate::mir::AtomicOrdering,
    },
    AtomicStore {
        ptr: Box<HirExpr>,
        value: Box<HirExpr>,
        ordering: crate::mir::AtomicOrdering,
    },
    AtomicRmw {
        ptr: Box<HirExpr>,
        value: Box<HirExpr>,
        ordering: crate::mir::AtomicOrdering,
    },
    TensorOp {
        op: TensorOp,
        args: Vec<HirExpr>,
    },
}

#[derive(Clone, Debug)]
pub struct HirMatchArm {
    pub tag: Option<i32>,
    pub body: HirExpr,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TensorOp {
    Matmul,
    Load,
    Store,
}
