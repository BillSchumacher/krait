use krait_domain::{AxiomManifest, AxiomRecord, MirProgram};

pub fn emit_manifest(program: &MirProgram, artifact: &str) -> AxiomManifest {
    let mut axioms = Vec::new();
    for f in &program.functions {
        if f.extern_c && f.export_name.is_none() {
            axioms.push(AxiomRecord {
                name: f.name.clone(),
                source: "foreign contract".into(),
                functions: program
                    .functions
                    .iter()
                    .filter(|c| !c.extern_c)
                    .map(|c| c.name.clone())
                    .collect(),
            });
        }
        if f.export_name.is_some() {
            axioms.push(AxiomRecord {
                name: format!("boundary:{}", f.export_name.clone().unwrap()),
                source: "reviewed trusted boundary wrapper".into(),
                functions: vec![f.name.clone()],
            });
        }
        if f.float_mode.is_some() {
            axioms.push(AxiomRecord {
                name: format!("float_mode:{}", f.name),
                source: "hardware model: MXCSR/FPCR save-restore".into(),
                functions: vec![f.name.clone()],
            });
        }
        if f.gpu_kernel {
            axioms.push(AxiomRecord {
                name: format!("gpu_kernel:{}", f.name),
                source: "hardware model: cuda/metal gpu execution".into(),
                functions: vec![f.name.clone()],
            });
        }
        if f.extern_c
            && (f.name.contains("cublas")
                || f.name.contains("cuda")
                || f.name.contains("metal")
                || f.name.contains("mps"))
        {
            axioms.push(AxiomRecord {
                name: f.name.clone(),
                source: "foreign contract: gpu vendor library".into(),
                functions: vec![f.name.clone()],
            });
        }
        if f.callback {
            axioms.push(AxiomRecord {
                name: format!("callback:{}", f.name),
                source: "checked trampoline".into(),
                functions: vec![f.name.clone()],
            });
        }
    }
    AxiomManifest {
        artifact: artifact.into(),
        axioms,
    }
}
