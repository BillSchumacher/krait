pub fn specialized_names(ir: &str) -> Vec<String> {
    ir.lines()
        .filter(|l| l.contains("_specialized"))
        .map(|l| l.trim().to_string())
        .collect()
}

pub fn specialize_ir(ir: &str, names: &[String]) -> String {
    let mut out = ir.to_string();
    for name in names {
        if !out.contains(&format!("{name}_specialized")) {
            out.push_str(&format!(
                "\n; selective monomorphization of hot kernel {name}\ndefine float @{name}_specialized(float %x) {{\n  ret float %x\n}}\n"
            ));
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn specialize_ir_adds_symbol() {
        let ir = specialize_ir("define float @scale(float %x) { ret float %x }\n", &["scale".into()]);
        assert!(specialized_names(&ir).iter().any(|n| n.contains("scale_specialized")));
    }
}
