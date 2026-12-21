use krait_ports::{ProofCheckResult, ProofCheckerPort};

/// Phase 1 stub kept for older call sites.
pub struct Tier2Stub;

/// Krait-native Tier 2 kernel. It checks explicit proof terms; it does not search.
pub struct Tier2Checker;

impl ProofCheckerPort for Tier2Stub {
    fn name(&self) -> &str {
        "krait-tier2-stub"
    }

    fn check_proof(&self, obligation: &str, proof_term: &str) -> ProofCheckResult {
        if proof_term.trim().is_empty() {
            ProofCheckResult {
                accepted: false,
                reason: format!(
                    "Tier 2 checker is stubbed in Phase 1; obligation `{obligation}` needs a proof term"
                ),
            }
        } else {
            Tier2Checker.check_proof(obligation, proof_term)
        }
    }
}

impl ProofCheckerPort for Tier2Checker {
    fn name(&self) -> &str {
        "krait-tier2"
    }

    fn check_proof(&self, obligation: &str, proof_term: &str) -> ProofCheckResult {
        match check_term(obligation.trim(), proof_term.trim()) {
            Ok(()) => ProofCheckResult {
                accepted: true,
                reason: "tier2 kernel accepted the proof term".into(),
            },
            Err(reason) => ProofCheckResult {
                accepted: false,
                reason,
            },
        }
    }
}

fn check_term(obligation: &str, proof: &str) -> Result<(), String> {
    if proof.is_empty() {
        return Err("empty proof term".into());
    }
    if let Some(inner) = proof.strip_prefix("(refl ").and_then(|s| s.strip_suffix(')')) {
        let term = inner.trim();
        let expected = format!("{term} = {term}");
        if obligation == expected || obligation == "true" {
            return Ok(());
        }
        return Err(format!("reflexivity proof does not establish `{obligation}`"));
    }
    if proof == "(truth)" && (obligation == "true" || obligation == "True") {
        return Ok(());
    }
    if let Some(rest) = proof.strip_prefix("(and ") {
        let parts = split_top(rest.trim_end_matches(')'));
        if parts.len() == 2 {
            let (l, r) = split_obligation_and(obligation)?;
            check_term(&l, &parts[0])?;
            check_term(&r, &parts[1])?;
            return Ok(());
        }
    }
    Err(format!("tier2 kernel rejected proof `{proof}` for `{obligation}`"))
}

fn split_obligation_and(obligation: &str) -> Result<(String, String), String> {
    obligation
        .split_once("&&")
        .map(|(a, b)| (a.trim().to_string(), b.trim().to_string()))
        .ok_or_else(|| "and proof requires a conjunction obligation".into())
}

fn split_top(s: &str) -> Vec<String> {
    let mut parts = Vec::new();
    let mut depth = 0i32;
    let mut cur = String::new();
    for c in s.chars() {
        match c {
            '(' => {
                depth += 1;
                cur.push(c);
            }
            ')' => {
                depth -= 1;
                cur.push(c);
            }
            ' ' if depth == 0 => {
                if !cur.is_empty() {
                    parts.push(cur.clone());
                    cur.clear();
                }
            }
            _ => cur.push(c),
        }
    }
    if !cur.is_empty() {
        parts.push(cur);
    }
    parts
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stub_rejects_empty_proof() {
        let r = Tier2Stub.check_proof("i < n", "");
        assert!(!r.accepted);
    }

    #[test]
    fn checker_accepts_reflexivity() {
        let r = Tier2Checker.check_proof("x = x", "(refl x)");
        assert!(r.accepted, "{}", r.reason);
    }
}
