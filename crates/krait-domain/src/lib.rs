//! Domain model for the Krait compiler: syntax, types, HIR, MIR, diagnostics.

pub mod ast;
pub mod diag;
pub mod hir;
pub mod mir;
pub mod shape;
pub mod span;
pub mod target;
pub mod types;

pub use ast::*;
pub use diag::*;
pub use hir::*;
pub use mir::*;
pub use shape::*;
pub use span::*;
pub use target::*;
pub use types::*;
