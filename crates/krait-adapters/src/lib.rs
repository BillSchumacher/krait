//! Adapters for solvers, LLVM, filesystem, and the Tier 2 proof checker.

pub mod cache;
pub mod fake;
pub mod fs;
pub mod llvm;
pub mod llvm_driver;
pub mod llvm_link;
pub mod llvm_fp8;
pub mod llvm_phase2;
pub mod llvm_phase3;
pub mod llvm_selfhost;
pub mod llvm_struct;
pub mod llvm_types;
pub mod smt;
pub mod tier2;

pub use cache::ObjectCache;
pub use fake::{FakeBackend, FakeSolver};
pub use fs::OsFileSystem;
pub use llvm::LlvmBackend;
pub use llvm_link::find_runtime_lib;
pub use smt::{Cvc5Solver, Z3Solver};
pub use tier2::{Tier2Checker, Tier2Stub};
