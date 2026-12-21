use crate::vcgen::{generate_vcs, Vc};
use krait_domain::{DiagStatus, Diagnostic, MirProgram};
use krait_ports::{SolverPort, SolverStatus};
use std::collections::BTreeMap;

pub fn verify_program(program: &MirProgram, solver: &dyn SolverPort) -> Vec<Diagnostic> {
    let mut diags = Vec::new();
    for vc in generate_vcs(program) {
        if let Some(d) = discharge(&vc, solver) {
            diags.push(d);
        }
    }
    diags
}

fn discharge(vc: &Vc, solver: &dyn SolverPort) -> Option<Diagnostic> {
    if vc.decidable {
        if let Some(true) = try_decide(vc) {
            return None;
        }
        if let Some(false) = try_decide(vc) {
            return Some(failed(vc, counterexample_from_decide(vc)));
        }
    }
    let result = solver.solve(&vc.query);
    match result.status {
        SolverStatus::Unsat => None,
        SolverStatus::Sat => {
            let mut cex = BTreeMap::new();
            for (k, v) in result.model {
                cex.insert(k, serde_json::Value::String(v));
            }
            Some(failed(vc, cex))
        }
        SolverStatus::Unknown => Some(Diagnostic::obligation(
            &vc.code,
            &vc.kind,
            DiagStatus::Unknown,
            &vc.function,
            &vc.span,
            &vc.obligation,
            vc.assumptions.clone(),
            BTreeMap::new(),
            vec![result
                .reason
                .unwrap_or_else(|| "solver returned unknown".into())],
        )),
    }
}

fn try_decide(vc: &Vc) -> Option<bool> {
    // Constant bounds: `k < n`
    let parts: Vec<_> = vc.obligation.split('<').map(str::trim).collect();
    if parts.len() == 2 {
        if let (Ok(i), Ok(n)) = (parts[0].parse::<i128>(), parts[1].parse::<i128>()) {
            return Some(i < n);
        }
    }
    if vc.obligation.contains("true") {
        return Some(true);
    }
    None
}

fn counterexample_from_decide(vc: &Vc) -> BTreeMap<String, serde_json::Value> {
    let mut m = BTreeMap::new();
    m.insert(
        "note".into(),
        serde_json::Value::String(format!("obligation `{}` is false", vc.obligation)),
    );
    m
}

fn failed(vc: &Vc, cex: BTreeMap<String, serde_json::Value>) -> Diagnostic {
    Diagnostic::obligation(
        &vc.code,
        &vc.kind,
        DiagStatus::False,
        &vc.function,
        &vc.span,
        &vc.obligation,
        vc.assumptions.clone(),
        cex,
        suggested_fixes(vc),
    )
}

fn suggested_fixes(vc: &Vc) -> Vec<String> {
    match vc.kind.as_str() {
        "bounds" => vec![
            "add requires { i < N } so the caller proves the index".into(),
            "iterate with for i in 0..N so the loop bound discharges the check".into(),
        ],
        "overflow" => vec!["use wrapping_add or prove the operands are in range".into()],
        "nan" => vec!["add requires that operands are finite, or drop #[forbid_nan]".into()],
        _ => vec![],
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mir_lower::lower_program;
    use crate::parser::parse_source;
    use crate::typeck::typeck_program;
    use krait_ports::{SmtQuery, SolverResult};
    use std::collections::BTreeMap;

    struct FakeSolver {
        status: SolverStatus,
    }
    impl SolverPort for FakeSolver {
        fn name(&self) -> &str {
            "fake"
        }
        fn solve(&self, _query: &SmtQuery) -> SolverResult {
            SolverResult {
                status: self.status.clone(),
                model: {
                    let mut m = BTreeMap::new();
                    m.insert("idx".into(), "4".into());
                    m.insert("len".into(), "4".into());
                    m
                },
                reason: None,
            }
        }
    }

    #[test]
    fn fake_sat_yields_counterexample_json() {
        let src = "fn f(xs: &[i32; 4], i: usize) -> i32 { xs[i] }";
        let hir = typeck_program(&parse_source("t.kr", src).unwrap()).unwrap();
        let mir = lower_program(&hir);
        let diags = verify_program(
            &mir,
            &FakeSolver {
                status: SolverStatus::Sat,
            },
        );
        assert!(diags.iter().any(|d| d.status == DiagStatus::False));
        let json = serde_json::to_string(&diags[0]).unwrap();
        assert!(json.contains("counterexample"));
        assert!(json.contains("K0301"));
    }

    #[test]
    fn fake_unsat_discharges() {
        let src = "fn f(xs: &[i32; 4], i: usize) -> i32 requires { i < 4 } { xs[i] }";
        let hir = typeck_program(&parse_source("t.kr", src).unwrap()).unwrap();
        let mir = lower_program(&hir);
        let diags = verify_program(
            &mir,
            &FakeSolver {
                status: SolverStatus::Unsat,
            },
        );
        assert!(diags.is_empty(), "{diags:?}");
    }
}
