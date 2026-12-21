use serde::{Deserialize, Serialize};

/// Phase 1 native LLVM target triples.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum TargetTriple {
    X86_64Linux,
    Aarch64Linux,
    Aarch64Macos,
}

impl TargetTriple {
    pub const PHASE1: [TargetTriple; 3] = [
        TargetTriple::X86_64Linux,
        TargetTriple::Aarch64Linux,
        TargetTriple::Aarch64Macos,
    ];

    pub fn parse(s: &str) -> Option<Self> {
        match s {
            "x86_64-unknown-linux-gnu" | "x86_64-linux" | "x86_64" => Some(Self::X86_64Linux),
            "aarch64-unknown-linux-gnu" | "aarch64-linux" | "arm64-linux" => {
                Some(Self::Aarch64Linux)
            }
            "aarch64-apple-darwin" | "aarch64-macos" | "arm64-macos" => Some(Self::Aarch64Macos),
            _ => None,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::X86_64Linux => "x86_64-unknown-linux-gnu",
            Self::Aarch64Linux => "aarch64-unknown-linux-gnu",
            Self::Aarch64Macos => "aarch64-apple-darwin",
        }
    }

    pub fn llvm_datalayout(self) -> &'static str {
        match self {
            Self::X86_64Linux => {
                "e-m:e-p270:32:32-p271:32:32-p272:64:64-i64:64-f80:128-n8:16:32:64-S128"
            }
            Self::Aarch64Linux => "e-m:e-i8:8:32-i16:16:32-i64:64-i128:128-n32:64-S128",
            Self::Aarch64Macos => "e-m:o-i64:64-i128:128-n32:64-S128",
        }
    }

    pub fn is_linux(self) -> bool {
        matches!(self, Self::X86_64Linux | Self::Aarch64Linux)
    }

    pub fn is_aarch64(self) -> bool {
        matches!(self, Self::Aarch64Linux | Self::Aarch64Macos)
    }

    pub fn host() -> Self {
        if cfg!(all(target_arch = "aarch64", target_os = "macos")) {
            Self::Aarch64Macos
        } else if cfg!(all(target_arch = "aarch64", target_os = "linux")) {
            Self::Aarch64Linux
        } else {
            Self::X86_64Linux
        }
    }
}

impl std::fmt::Display for TargetTriple {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn phase1_includes_aarch64_linux_and_macos() {
        let triples: Vec<_> = TargetTriple::PHASE1.iter().map(|t| t.as_str()).collect();
        assert!(triples.contains(&"x86_64-unknown-linux-gnu"));
        assert!(triples.contains(&"aarch64-unknown-linux-gnu"));
        assert!(triples.contains(&"aarch64-apple-darwin"));
    }

    #[test]
    fn parse_arm64_aliases() {
        assert_eq!(
            TargetTriple::parse("aarch64-unknown-linux-gnu"),
            Some(TargetTriple::Aarch64Linux)
        );
        assert_eq!(
            TargetTriple::parse("aarch64-apple-darwin"),
            Some(TargetTriple::Aarch64Macos)
        );
    }
}
