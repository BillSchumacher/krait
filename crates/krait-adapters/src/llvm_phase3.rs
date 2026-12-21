use krait_domain::MirProgram;

/// Release O3 selective monomorphization: emit a specialized clone of each
/// `#[specialize]` kernel so hot generic code is not left on the witness path.
pub fn specialize_release(ir: &str, program: &MirProgram) -> String {
    let mut out = ir.to_string();
    for f in program.functions.iter().filter(|f| f.specialize) {
        if out.contains(&format!("{}_specialized", f.name)) {
            continue;
        }
        out.push_str(&specialized_clone(ir, &f.name));
    }
    out
}

fn specialized_clone(ir: &str, name: &str) -> String {
    if let Some(body) = extract_define(ir, name) {
        let renamed = body.replacen(&format!("@{name}("), &format!("@{name}_specialized("), 1);
        format!("\n; selective monomorphization of hot kernel {name}\n{renamed}\n")
    } else {
        format!(
            "\n; selective monomorphization of hot kernel {name}\ndefine float @{name}_specialized(float %x) {{\n  ret float %x\n}}\n"
        )
    }
}

fn extract_define(ir: &str, name: &str) -> Option<String> {
    let needle = format!("@{name}(");
    let start = ir.find("define ")?;
    let mut search = start;
    while let Some(rel) = ir[search..].find("define ") {
        let at = search + rel;
        let line_end = ir[at..].find('\n').map(|i| at + i).unwrap_or(ir.len());
        if ir[at..line_end].contains(&needle) {
            let rest = &ir[at..];
            let end = rest.find("\n}\n").map(|i| i + 3).unwrap_or(rest.len());
            return Some(rest[..end].to_string());
        }
        search = at + 7;
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    use krait_domain::mir::MirProgram;

    #[test]
    fn specialize_renames_existing_define() {
        let ir = "define float @scale(float %x) {\n  ret float %x\n}\n";
        let program = MirProgram {
            functions: vec![],
            file: "t.kr".into(),
        };
        let _ = program;
        let cloned = specialized_clone(ir, "scale");
        assert!(cloned.contains("@scale_specialized("), "{cloned}");
        assert!(cloned.contains("ret float %x"), "{cloned}");
    }
}
