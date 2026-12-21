use crate::span::Span;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

/// Structured verification / compiler diagnostic (schema v1).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Diagnostic {
    pub code: String,
    pub kind: String,
    pub status: DiagStatus,
    pub function: String,
    pub span: DiagSpan,
    pub obligation: String,
    pub assumptions: Vec<String>,
    pub counterexample: BTreeMap<String, serde_json::Value>,
    pub suggested_fixes: Vec<String>,
    pub trust: Vec<String>,
    pub message: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum DiagStatus {
    False,
    Unknown,
    Error,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct DiagSpan {
    pub file: String,
    pub line: u32,
    pub col: u32,
}

impl From<&Span> for DiagSpan {
    fn from(s: &Span) -> Self {
        Self {
            file: s.file.clone(),
            line: s.line,
            col: s.col,
        }
    }
}

impl Diagnostic {
    pub fn error(code: &str, function: &str, span: &Span, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            kind: "error".into(),
            status: DiagStatus::Error,
            function: function.into(),
            span: span.into(),
            obligation: String::new(),
            assumptions: vec![],
            counterexample: BTreeMap::new(),
            suggested_fixes: vec![],
            trust: vec![],
            message: message.into(),
        }
    }

    pub fn obligation(
        code: &str,
        kind: &str,
        status: DiagStatus,
        function: &str,
        span: &Span,
        obligation: impl Into<String>,
        assumptions: Vec<String>,
        counterexample: BTreeMap<String, serde_json::Value>,
        suggested_fixes: Vec<String>,
    ) -> Self {
        let obligation = obligation.into();
        Self {
            code: code.into(),
            kind: kind.into(),
            status,
            function: function.into(),
            span: span.into(),
            obligation: obligation.clone(),
            assumptions,
            counterexample,
            suggested_fixes,
            trust: vec![],
            message: obligation,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct AxiomManifest {
    pub artifact: String,
    pub axioms: Vec<AxiomRecord>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AxiomRecord {
    pub name: String,
    pub source: String,
    pub functions: Vec<String>,
}
