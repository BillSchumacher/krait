use serde::{Deserialize, Serialize};

/// Native LLVM target triples, including musl variants used for static releases.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum TargetTriple {
    X86_64Linux,
    X86_64LinuxMusl,
    Aarch64Linux,
    Aarch64LinuxMusl,
    Aarch64Macos,
}

/// How a standalone executable should be linked.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum LinkMode {
    /// Prefer static Linux executables when a CRT or static linker is available.
    Default,
    Static,
    Dynamic,
}

impl TargetTriple {
    pub const PHASE1: [TargetTriple; 3] = [
        TargetTriple::X86_64Linux,
        TargetTriple::Aarch64Linux,
        TargetTriple::Aarch64Macos,
    ];

    pub const RELEASE: [TargetTriple; 5] = [
        TargetTriple::X86_64Linux,
        TargetTriple::X86_64LinuxMusl,
        TargetTriple::Aarch64Linux,
        TargetTriple::Aarch64LinuxMusl,
        TargetTriple::Aarch64Macos,
    ];

    pub fn parse(s: &str) -> Option<Self> {
        match s {
            "x86_64-unknown-linux-gnu" | "x86_64-linux" | "x86_64" | "linux-amd64"
            | "linux-x86_64" => Some(Self::X86_64Linux),
            "x86_64-unknown-linux-musl" | "linux-amd64-musl" | "linux-x86_64-musl" => {
                Some(Self::X86_64LinuxMusl)
            }
            "aarch64-unknown-linux-gnu" | "aarch64-linux" | "arm64-linux" | "linux-arm64"
            | "linux-aarch64" => Some(Self::Aarch64Linux),
            "aarch64-unknown-linux-musl" | "linux-arm64-musl" | "linux-aarch64-musl" => {
                Some(Self::Aarch64LinuxMusl)
            }
            "aarch64-apple-darwin" | "aarch64-macos" | "arm64-macos" | "darwin-arm64"
            | "macos-arm64" => Some(Self::Aarch64Macos),
            _ => None,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::X86_64Linux => "x86_64-unknown-linux-gnu",
            Self::X86_64LinuxMusl => "x86_64-unknown-linux-musl",
            Self::Aarch64Linux => "aarch64-unknown-linux-gnu",
            Self::Aarch64LinuxMusl => "aarch64-unknown-linux-musl",
            Self::Aarch64Macos => "aarch64-apple-darwin",
        }
    }

    /// Go-style `GOOS-GOARCH` name used in release archives.
    pub fn go_name(self) -> &'static str {
        match self {
            Self::X86_64Linux | Self::X86_64LinuxMusl => "linux-amd64",
            Self::Aarch64Linux | Self::Aarch64LinuxMusl => "linux-arm64",
            Self::Aarch64Macos => "darwin-arm64",
        }
    }

    pub fn llvm_datalayout(self) -> &'static str {
        match self {
            Self::X86_64Linux | Self::X86_64LinuxMusl => {
                "e-m:e-p270:32:32-p271:32:32-p272:64:64-i64:64-f80:128-n8:16:32:64-S128"
            }
            Self::Aarch64Linux | Self::Aarch64LinuxMusl => {
                "e-m:e-i8:8:32-i16:16:32-i64:64-i128:128-n32:64-S128"
            }
            Self::Aarch64Macos => "e-m:o-i64:64-i128:128-n32:64-S128",
        }
    }

    pub fn is_linux(self) -> bool {
        matches!(
            self,
            Self::X86_64Linux | Self::X86_64LinuxMusl | Self::Aarch64Linux | Self::Aarch64LinuxMusl
        )
    }

    pub fn is_musl(self) -> bool {
        matches!(self, Self::X86_64LinuxMusl | Self::Aarch64LinuxMusl)
    }

    pub fn is_aarch64(self) -> bool {
        matches!(
            self,
            Self::Aarch64Linux | Self::Aarch64LinuxMusl | Self::Aarch64Macos
        )
    }

    pub fn same_arch(self, other: Self) -> bool {
        self.is_aarch64() == other.is_aarch64()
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

    #[test]
    fn parse_go_style_aliases() {
        assert_eq!(
            TargetTriple::parse("linux-amd64"),
            Some(TargetTriple::X86_64Linux)
        );
        assert_eq!(
            TargetTriple::parse("linux-x86_64"),
            Some(TargetTriple::X86_64Linux)
        );
        assert_eq!(
            TargetTriple::parse("linux-arm64"),
            Some(TargetTriple::Aarch64Linux)
        );
        assert_eq!(
            TargetTriple::parse("linux-aarch64"),
            Some(TargetTriple::Aarch64Linux)
        );
        assert_eq!(
            TargetTriple::parse("darwin-arm64"),
            Some(TargetTriple::Aarch64Macos)
        );
        assert_eq!(
            TargetTriple::parse("macos-arm64"),
            Some(TargetTriple::Aarch64Macos)
        );
    }

    #[test]
    fn parse_musl_triples() {
        let x64 = TargetTriple::parse("x86_64-unknown-linux-musl").expect("x86_64 musl");
        assert_eq!(x64.as_str(), "x86_64-unknown-linux-musl");
        assert!(x64.is_linux());
        assert!(x64.is_musl());
        let a64 = TargetTriple::parse("aarch64-unknown-linux-musl").expect("aarch64 musl");
        assert_eq!(a64.as_str(), "aarch64-unknown-linux-musl");
        assert!(a64.is_linux());
        assert!(a64.is_musl());
        assert!(a64.is_aarch64());
    }

    #[test]
    fn go_names_match_release_matrix() {
        assert_eq!(TargetTriple::X86_64Linux.go_name(), "linux-amd64");
        assert_eq!(TargetTriple::Aarch64Linux.go_name(), "linux-arm64");
        assert_eq!(TargetTriple::Aarch64Macos.go_name(), "darwin-arm64");
        let musl = TargetTriple::parse("x86_64-unknown-linux-musl").unwrap();
        assert_eq!(musl.go_name(), "linux-amd64");
    }
}
