use serde::{Deserialize, Serialize};

/// Source location in a `.kr` file.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Span {
    pub file: String,
    pub line: u32,
    pub col: u32,
    pub start: usize,
    pub end: usize,
}

impl Span {
    pub fn new(file: impl Into<String>, line: u32, col: u32, start: usize, end: usize) -> Self {
        Self {
            file: file.into(),
            line,
            col,
            start,
            end,
        }
    }

    pub fn dummy() -> Self {
        Self::new("<unknown>", 1, 1, 0, 0)
    }
}

impl Default for Span {
    fn default() -> Self {
        Self::dummy()
    }
}
