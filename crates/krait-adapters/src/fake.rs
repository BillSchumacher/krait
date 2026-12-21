use krait_domain::MirProgram;
use krait_ports::{
    BackendError, BackendPort, CodegenOptions, CompileArtifact, SmtQuery, SolverPort, SolverResult,
    SolverStatus,
};
use std::collections::BTreeMap;
use std::sync::Mutex;

/// In-memory solver fake for unit tests.
pub struct FakeSolver {
    pub status: SolverStatus,
    pub model: BTreeMap<String, String>,
}

impl FakeSolver {
    pub fn unsat() -> Self {
        Self {
            status: SolverStatus::Unsat,
            model: BTreeMap::new(),
        }
    }

    pub fn sat_with(model: BTreeMap<String, String>) -> Self {
        Self {
            status: SolverStatus::Sat,
            model,
        }
    }
}

impl SolverPort for FakeSolver {
    fn name(&self) -> &str {
        "fake"
    }
    fn solve(&self, _query: &SmtQuery) -> SolverResult {
        SolverResult {
            status: self.status.clone(),
            model: self.model.clone(),
            reason: None,
        }
    }
}

/// In-memory backend fake that records proved vs unproved IR markers.
pub struct FakeBackend {
    pub last_ir: Mutex<String>,
}

impl FakeBackend {
    pub fn new() -> Self {
        Self {
            last_ir: Mutex::new(String::new()),
        }
    }
}

impl Default for FakeBackend {
    fn default() -> Self {
        Self::new()
    }
}

impl BackendPort for FakeBackend {
    fn emit_ir(&self, program: &MirProgram, opts: &CodegenOptions) -> Result<String, BackendError> {
        let mut ir = format!("; fake llvm for {}\n", opts.target);
        ir.push_str(&format!("target triple = \"{}\"\n", opts.target.as_str()));
        for f in &program.functions {
            ir.push_str(&format!("define i32 @{}() {{\n", f.name));
            if opts.proved {
                ir.push_str("  ; proved: bounds/overflow checks elided\n");
            } else {
                ir.push_str("  call void @krait_panic_bounds()\n");
                ir.push_str("  call void @krait_panic_overflow()\n");
            }
            ir.push_str("  ret i32 0\n}\n");
        }
        *self.last_ir.lock().unwrap() = ir.clone();
        Ok(ir)
    }

    fn compile(
        &self,
        program: &MirProgram,
        opts: &CodegenOptions,
    ) -> Result<CompileArtifact, BackendError> {
        let llvm_ir = self.emit_ir(program, opts)?;
        Ok(CompileArtifact {
            llvm_ir,
            assembly: None,
            object_path: None,
            binary_path: Some(opts.output.clone()),
            cache_hits: 0,
            cache_misses: program.functions.len(),
        })
    }
}
