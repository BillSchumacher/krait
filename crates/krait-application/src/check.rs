use crate::axioms::emit_manifest;
use crate::pipeline::compile_to_mir;
use crate::verify::verify_program;
use krait_domain::{AxiomManifest, Diagnostic};
use krait_ports::SolverPort;
use serde::Serialize;

#[derive(Clone, Debug, Serialize)]
pub struct CheckReport {
    pub ok: bool,
    pub diagnostics: Vec<Diagnostic>,
    pub axioms: AxiomManifest,
}

pub fn check_source(file: &str, src: &str, solver: &dyn SolverPort) -> CheckReport {
    match compile_to_mir(file, src) {
        Err(diagnostics) => CheckReport {
            ok: false,
            diagnostics,
            axioms: AxiomManifest {
                artifact: file.into(),
                axioms: vec![],
            },
        },
        Ok(fe) => {
            let mut diagnostics = verify_program(&fe.mir, solver);
            let axioms = emit_manifest(&fe.mir, file);
            let ok = diagnostics.is_empty();
            if ok {
                diagnostics.clear();
            }
            CheckReport {
                ok,
                diagnostics,
                axioms,
            }
        }
    }
}
