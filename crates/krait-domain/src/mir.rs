use crate::ast::BinOp;
use crate::span::Span;
use crate::types::Type;
use serde::{Deserialize, Serialize};

/// Typed MIR program.
#[derive(Clone, Debug)]
pub struct MirProgram {
    pub functions: Vec<MirFn>,
    pub file: String,
}

#[derive(Clone, Debug)]
pub struct MirFn {
    pub name: String,
    pub params: Vec<LocalId>,
    pub locals: Vec<MirLocal>,
    pub ret: Type,
    pub blocks: Vec<BasicBlock>,
    pub requires: Vec<String>,
    pub ensures: Vec<String>,
    pub forbid_nan: bool,
    pub generic: bool,
    pub float_mode: Option<String>,
    pub export_name: Option<String>,
    pub extern_c: bool,
    pub callback: bool,
    pub gpu_kernel: bool,
    pub specialize: bool,
    pub grad: bool,
    pub span: Span,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct LocalId(pub u32);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct BlockId(pub u32);

#[derive(Clone, Debug)]
pub struct MirLocal {
    pub id: LocalId,
    pub name: String,
    pub ty: Type,
    pub mutable: bool,
}

#[derive(Clone, Debug)]
pub struct BasicBlock {
    pub id: BlockId,
    pub stmts: Vec<MirStmt>,
    pub term: Terminator,
}

#[derive(Clone, Debug)]
pub enum MirStmt {
    Assign {
        dest: Place,
        rvalue: Rvalue,
        span: Span,
    },
    Check {
        kind: CheckKind,
        span: Span,
    },
    FloatModeSwitch {
        save: bool,
    },
    FaultScopeBegin,
    FaultScopeEnd,
    Nop,
}

#[derive(Clone, Debug)]
pub enum CheckKind {
    Bounds {
        index: Operand,
        len: Operand,
    },
    Overflow {
        op: BinOp,
        lhs: Operand,
        rhs: Operand,
        ty: Type,
    },
    DivZero {
        rhs: Operand,
    },
    Nan {
        value: Operand,
    },
}

#[derive(Clone, Debug)]
pub enum Terminator {
    Goto(BlockId),
    Branch {
        cond: Operand,
        then_b: BlockId,
        else_b: BlockId,
    },
    Return,
    Unreachable,
}

#[derive(Clone, Debug)]
pub enum Place {
    Local(LocalId),
    Index {
        base: LocalId,
        indices: Vec<Operand>,
    },
    Deref(LocalId),
    Field {
        base: LocalId,
        index: u32,
    },
}

#[derive(Clone, Debug)]
pub enum Operand {
    Copy(Place),
    ConstInt(i128, Type),
    ConstFloat(String, Type),
    ConstBool(bool),
    ConstStr(String),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AtomicOrdering {
    Relaxed,
    Acquire,
    Release,
    AcqRel,
    SeqCst,
}

/// Native MIR operations, including ML ops required by Phase 1.
#[derive(Clone, Debug)]
pub enum Rvalue {
    Use(Operand),
    Binary {
        op: BinOp,
        lhs: Operand,
        rhs: Operand,
    },
    UnaryNeg(Operand),
    UnaryNot(Operand),
    Cast {
        src: Operand,
        to: Type,
    },
    SimdCast {
        src: Operand,
        to: Type,
        lanes: u32,
    },
    SimdDot {
        a: Operand,
        b: Operand,
        acc: Operand,
    },
    SimdDotI8 {
        a: Operand,
        b: Operand,
        acc: Operand,
    },
    SimdFromLanes {
        lanes: Vec<Operand>,
    },
    TensorMatmul {
        a: Operand,
        b: Operand,
    },
    TensorLoad {
        tensor: Operand,
        indices: Vec<Operand>,
    },
    TensorStore {
        tensor: Operand,
        indices: Vec<Operand>,
        value: Operand,
    },
    FloatModeSwitch {
        mode: String,
    },
    FaultScope {
        begin: bool,
    },
    AtomicLoad {
        ptr: Operand,
        ordering: AtomicOrdering,
    },
    AtomicStore {
        ptr: Operand,
        value: Operand,
        ordering: AtomicOrdering,
    },
    AtomicRmw {
        ptr: Operand,
        value: Operand,
        ordering: AtomicOrdering,
    },
    Ref {
        mutable: bool,
        place: Place,
    },
    Call {
        name: String,
        args: Vec<Operand>,
    },
    Array(Vec<Operand>),
    Struct(Vec<Operand>),
    Len(Operand),
}

impl AtomicOrdering {
    pub fn llvm_name(self) -> &'static str {
        match self {
            AtomicOrdering::Relaxed => "monotonic",
            AtomicOrdering::Acquire => "acquire",
            AtomicOrdering::Release => "release",
            AtomicOrdering::AcqRel => "acq_rel",
            AtomicOrdering::SeqCst => "seq_cst",
        }
    }
}

impl MirFn {
    pub fn local(&self, id: LocalId) -> &MirLocal {
        &self.locals[id.0 as usize]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mir_lists_native_ml_ops() {
        let ops = [
            stringify_rv(&Rvalue::SimdCast {
                src: Operand::ConstBool(false),
                to: Type::Unit,
                lanes: 4,
            }),
            stringify_rv(&Rvalue::SimdDot {
                a: Operand::ConstBool(false),
                b: Operand::ConstBool(false),
                acc: Operand::ConstBool(false),
            }),
            stringify_rv(&Rvalue::TensorMatmul {
                a: Operand::ConstBool(false),
                b: Operand::ConstBool(false),
            }),
            stringify_rv(&Rvalue::FloatModeSwitch { mode: "ftz".into() }),
            stringify_rv(&Rvalue::FaultScope { begin: true }),
            stringify_rv(&Rvalue::AtomicLoad {
                ptr: Operand::ConstBool(false),
                ordering: AtomicOrdering::Relaxed,
            }),
        ];
        assert!(ops.iter().any(|s| s.contains("SimdCast")));
        assert!(ops.iter().any(|s| s.contains("Relaxed")));
    }

    fn stringify_rv(rv: &Rvalue) -> String {
        format!("{rv:?}")
    }
}
