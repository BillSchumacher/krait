use krait_ports::{SmtQuery, SolverPort, SolverResult, SolverStatus};
use std::collections::BTreeMap;
use std::io::Write;
use std::process::{Command, Stdio};

pub struct Z3Solver;
pub struct Cvc5Solver;

impl SolverPort for Z3Solver {
    fn name(&self) -> &str {
        "z3"
    }
    fn solve(&self, query: &SmtQuery) -> SolverResult {
        run_solver("z3", &["-in", "-smt2"], query)
    }
}

impl SolverPort for Cvc5Solver {
    fn name(&self) -> &str {
        "cvc5"
    }
    fn solve(&self, query: &SmtQuery) -> SolverResult {
        run_solver("cvc5", &["--lang=smt2", "--produce-models"], query)
    }
}

fn run_solver(bin: &str, args: &[&str], query: &SmtQuery) -> SolverResult {
    let script = to_smt2(query);
    let mut child = match Command::new(bin)
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
    {
        Ok(c) => c,
        Err(e) => {
            return SolverResult {
                status: SolverStatus::Unknown,
                model: BTreeMap::new(),
                reason: Some(format!("{bin} unavailable: {e}")),
            }
        }
    };
    if let Some(stdin) = child.stdin.as_mut() {
        let _ = stdin.write_all(script.as_bytes());
    }
    let output = match child.wait_with_output() {
        Ok(o) => o,
        Err(e) => {
            return SolverResult {
                status: SolverStatus::Unknown,
                model: BTreeMap::new(),
                reason: Some(e.to_string()),
            }
        }
    };
    parse_solver_output(&String::from_utf8_lossy(&output.stdout), query)
}

pub fn to_smt2(query: &SmtQuery) -> String {
    let mut s = String::new();
    s.push_str(&format!("(set-logic {})\n", query.logic));
    s.push_str("(set-option :produce-models true)\n");
    for d in &query.declarations {
        s.push_str(d);
        s.push('\n');
    }
    for a in &query.assumptions {
        s.push_str(a);
        s.push('\n');
    }
    s.push_str(&query.obligation);
    s.push('\n');
    s.push_str("(check-sat)\n");
    if !query.model_vars.is_empty() {
        s.push_str("(get-value (");
        s.push_str(&query.model_vars.join(" "));
        s.push_str("))\n");
    }
    s
}

fn parse_solver_output(out: &str, query: &SmtQuery) -> SolverResult {
    let status = if out.lines().any(|l| l.trim() == "unsat") {
        SolverStatus::Unsat
    } else if out.lines().any(|l| l.trim() == "sat") {
        SolverStatus::Sat
    } else {
        SolverStatus::Unknown
    };
    let mut model = BTreeMap::new();
    if status == SolverStatus::Sat {
        for var in &query.model_vars {
            if let Some(v) = extract_value(out, var) {
                model.insert(var.clone(), v);
            }
        }
        if model.is_empty() {
            model.insert("raw".into(), out.trim().chars().take(200).collect());
        }
    }
    SolverResult {
        status,
        model,
        reason: if out.contains("unknown") {
            Some(out.trim().into())
        } else {
            None
        },
    }
}

fn extract_value(out: &str, var: &str) -> Option<String> {
    let key = format!("({var} ");
    let idx = out.find(&key)?;
    let rest = &out[idx + key.len()..];
    let mut depth = 0i32;
    for (i, c) in rest.char_indices() {
        match c {
            '(' => depth += 1,
            ')' if depth == 0 => return Some(rest[..i].trim().to_string()),
            ')' => depth -= 1,
            _ => {}
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn z3_proves_simple_bound() {
        let q = SmtQuery {
            logic: "QF_LIA".into(),
            declarations: vec![
                "(declare-const i Int)".into(),
                "(declare-const n Int)".into(),
            ],
            assumptions: vec![
                "(assert (= n 4))".into(),
                "(assert (and (<= 0 i) (< i n)))".into(),
            ],
            obligation: "(assert (not (< i n)))".into(),
            model_vars: vec!["i".into(), "n".into()],
        };
        let r = Z3Solver.solve(&q);
        assert_eq!(r.status, SolverStatus::Unsat, "{r:?}");
    }

    #[test]
    fn z3_counterexample_when_unconstrained() {
        let q = SmtQuery {
            logic: "QF_LIA".into(),
            declarations: vec![
                "(declare-const i Int)".into(),
                "(declare-const n Int)".into(),
            ],
            assumptions: vec!["(assert (= n 4))".into(), "(assert (>= i 0))".into()],
            obligation: "(assert (not (< i n)))".into(),
            model_vars: vec!["i".into(), "n".into()],
        };
        let r = Z3Solver.solve(&q);
        assert_eq!(r.status, SolverStatus::Sat, "{r:?}");
        assert!(r.model.contains_key("i"));
    }
}
