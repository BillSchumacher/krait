//! Replaceable ports: solver, backend, filesystem, Tier 2 proof checker.

use krait_domain::{AxiomManifest, Diagnostic, LinkMode, MirProgram, TargetTriple};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

/// SMT query in SMT-LIB2, produced by VC generation.
#[derive(Clone, Debug)]
pub struct SmtQuery {
    pub logic: String,
    pub declarations: Vec<String>,
    pub assumptions: Vec<String>,
    pub obligation: String,
    pub model_vars: Vec<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SolverStatus {
    Unsat,
    Sat,
    Unknown,
}

#[derive(Clone, Debug)]
pub struct SolverResult {
    pub status: SolverStatus,
    pub model: BTreeMap<String, String>,
    pub reason: Option<String>,
}

/// Single solver port for Z3 (default) and CVC5.
pub trait SolverPort: Send + Sync {
    fn name(&self) -> &str;
    fn solve(&self, query: &SmtQuery) -> SolverResult;
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum OptLevel {
    O0,
    O1,
    O3,
}

#[derive(Clone, Debug)]
pub struct CodegenOptions {
    pub target: TargetTriple,
    pub opt: OptLevel,
    pub proved: bool,
    pub emit_llvm: bool,
    pub incremental: bool,
    pub cache_dir: PathBuf,
    pub output: PathBuf,
    pub crate_type: String,
    pub link: LinkMode,
}

impl Default for CodegenOptions {
    fn default() -> Self {
        Self {
            target: TargetTriple::host(),
            opt: OptLevel::O0,
            proved: true,
            emit_llvm: false,
            incremental: true,
            cache_dir: PathBuf::from(".krait-cache"),
            output: PathBuf::from("a.out"),
            crate_type: "bin".into(),
            link: LinkMode::Default,
        }
    }
}

#[derive(Clone, Debug)]
pub struct CompileArtifact {
    pub llvm_ir: String,
    pub assembly: Option<String>,
    pub object_path: Option<PathBuf>,
    pub binary_path: Option<PathBuf>,
    pub cache_hits: usize,
    pub cache_misses: usize,
}

#[derive(Debug)]
pub struct BackendError {
    pub message: String,
}

impl std::fmt::Display for BackendError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for BackendError {}

/// LLVM (and later GPU) backend port.
pub trait BackendPort: Send + Sync {
    fn emit_ir(&self, program: &MirProgram, opts: &CodegenOptions) -> Result<String, BackendError>;
    fn compile(
        &self,
        program: &MirProgram,
        opts: &CodegenOptions,
    ) -> Result<CompileArtifact, BackendError>;
}

pub trait FileSystemPort: Send + Sync {
    fn read_to_string(&self, path: &Path) -> Result<String, String>;
    fn write_string(&self, path: &Path, contents: &str) -> Result<(), String>;
    fn exists(&self, path: &Path) -> bool;
}

/// Tier 2 Krait-native proof checker port (stubbed in Phase 1).
pub trait ProofCheckerPort: Send + Sync {
    fn name(&self) -> &str;
    fn check_proof(&self, obligation: &str, proof_term: &str) -> ProofCheckResult;
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ProofCheckResult {
    pub accepted: bool,
    pub reason: String,
}

#[derive(Clone, Debug)]
pub struct CheckOutput {
    pub ok: bool,
    pub diagnostics: Vec<Diagnostic>,
    pub axioms: AxiomManifest,
}
