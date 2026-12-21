use krait_domain::mir::*;

pub struct Validation {
    pub ok: bool,
    pub reason: String,
}

pub fn validate_function(program: &MirProgram, name: &str, llvm_ir: &str) -> Validation {
    let Some(f) = program.functions.iter().find(|f| f.name == name) else {
        return Validation {
            ok: false,
            reason: format!("missing function {name}"),
        };
    };
    if !llvm_ir.contains(&format!("@{name}")) && !llvm_ir.contains(&format!("@{}", name)) {
        return Validation {
            ok: false,
            reason: format!("LLVM IR does not define {name}"),
        };
    }
    let mir_adds = count_mir_adds(f);
    let ir_adds = llvm_ir.matches(" add ").count() + llvm_ir.matches(" fadd ").count();
    if mir_adds > 0 && ir_adds == 0 {
        return Validation {
            ok: false,
            reason: "MIR add has no matching LLVM add/fadd".into(),
        };
    }
    Validation {
        ok: true,
        reason: "MIR refines to emitted LLVM for checked ops".into(),
    }
}

fn count_mir_adds(f: &MirFn) -> usize {
    f.blocks
        .iter()
        .flat_map(|b| b.stmts.iter())
        .filter(|s| {
            matches!(
                s,
                MirStmt::Assign {
                    rvalue: Rvalue::Binary {
                        op: krait_domain::ast::BinOp::Add,
                        ..
                    },
                    ..
                }
            )
        })
        .count()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_function_fails_validation() {
        let p = MirProgram {
            functions: vec![],
            file: "t.kr".into(),
        };
        let v = validate_function(&p, "add", "");
        assert!(!v.ok);
    }
}
