use crate::check::check_source;
use crate::pipeline::compile_to_mir;
use krait_domain::{Diagnostic, LinkMode, TargetTriple};
use krait_ports::{BackendPort, CodegenOptions, CompileArtifact, OptLevel, SolverPort};
use std::path::PathBuf;

#[derive(Clone, Debug)]
pub struct BuildOptions {
    pub target: TargetTriple,
    pub proved: bool,
    pub release: bool,
    pub emit_llvm: bool,
    pub incremental: bool,
    pub output: PathBuf,
    pub cache_dir: PathBuf,
    pub crate_type: String,
    pub link: LinkMode,
}

impl Default for BuildOptions {
    fn default() -> Self {
        Self {
            target: TargetTriple::host(),
            proved: true,
            release: false,
            emit_llvm: false,
            incremental: true,
            output: PathBuf::from("a.out"),
            cache_dir: PathBuf::from(".krait-cache"),
            crate_type: "bin".into(),
            link: LinkMode::Default,
        }
    }
}

#[derive(Debug)]
pub struct BuildReport {
    pub ok: bool,
    pub diagnostics: Vec<Diagnostic>,
    pub artifact: Option<CompileArtifact>,
}

pub fn build_source(
    file: &str,
    src: &str,
    solver: &dyn SolverPort,
    backend: &dyn BackendPort,
    opts: &BuildOptions,
) -> BuildReport {
    if opts.proved {
        let check = check_source(file, src, solver);
        if !check.ok {
            return BuildReport {
                ok: false,
                diagnostics: check.diagnostics,
                artifact: None,
            };
        }
    }
    let fe = match compile_to_mir(file, src) {
        Ok(fe) => fe,
        Err(diagnostics) => {
            return BuildReport {
                ok: false,
                diagnostics,
                artifact: None,
            }
        }
    };
    let cg = CodegenOptions {
        target: opts.target,
        opt: if opts.release {
            OptLevel::O3
        } else {
            OptLevel::O0
        },
        proved: opts.proved,
        emit_llvm: opts.emit_llvm,
        incremental: opts.incremental,
        cache_dir: opts.cache_dir.clone(),
        output: opts.output.clone(),
        crate_type: if opts.crate_type.is_empty() {
            "bin".into()
        } else {
            opts.crate_type.clone()
        },
        link: opts.link,
    };
    match backend.compile(&fe.mir, &cg) {
        Ok(artifact) => {
            let manifest = crate::axioms::emit_manifest(&fe.mir, &opts.output.display().to_string());
            let json = serde_json::to_string_pretty(&manifest).unwrap_or_else(|_| "{}".into());
            let axiom_path = opts.output.with_extension("axioms.json");
            let _ = std::fs::write(&axiom_path, &json);
            let sidecar = PathBuf::from(format!("{}.axioms.json", opts.output.display()));
            let _ = std::fs::write(sidecar, json);
            BuildReport {
                ok: true,
                diagnostics: vec![],
                artifact: Some(artifact),
            }
        }
        Err(e) => BuildReport {
            ok: false,
            diagnostics: vec![Diagnostic::error(
                "K0901",
                "",
                &krait_domain::Span::dummy(),
                e.message,
            )],
            artifact: None,
        },
    }
}
