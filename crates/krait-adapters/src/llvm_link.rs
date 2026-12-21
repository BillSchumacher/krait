use krait_domain::{LinkMode, TargetTriple};
use krait_ports::{BackendError, CodegenOptions};
use std::path::{Path, PathBuf};
use std::process::Command;

pub fn find_runtime_lib() -> Option<String> {
    find_runtime_lib_for(TargetTriple::host())
}

pub fn find_runtime_lib_for(target: TargetTriple) -> Option<String> {
    if let Ok(p) = std::env::var("KRAIT_RUNTIME_LIB") {
        if PathBuf::from(&p).exists() {
            return Some(p);
        }
    }
    let mut roots = vec![
        PathBuf::from("target/debug"),
        PathBuf::from("target/release"),
        PathBuf::from("../../target/debug"),
        PathBuf::from("../../target/release"),
    ];
    let foreign_arch = !target.same_arch(TargetTriple::host());
    if target.is_musl() || foreign_arch {
        let mut matched = Vec::new();
        let triple = target.as_str();
        matched.push(PathBuf::from(format!("target/{triple}/debug")));
        matched.push(PathBuf::from(format!("target/{triple}/release")));
        matched.push(PathBuf::from(format!("../../target/{triple}/debug")));
        matched.push(PathBuf::from(format!("../../target/{triple}/release")));
        for root in matched {
            if let Some(found) = runtime_in_root(&root) {
                return Some(found);
            }
        }
        if target.is_musl() || foreign_arch {
            return None;
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            roots.push(dir.to_path_buf());
            roots.push(dir.join(".."));
            roots.push(dir.join("../.."));
        }
    }
    for root in roots {
        if let Some(found) = runtime_in_root(&root) {
            return Some(found);
        }
    }
    None
}

fn runtime_in_root(root: &Path) -> Option<String> {
    let direct = root.join("libkrait_runtime.a");
    if direct.exists() {
        return Some(direct.to_string_lossy().into_owned());
    }
    let deps = root.join("deps");
    let entries = std::fs::read_dir(&deps)
        .or_else(|_| std::fs::read_dir(root))
        .ok()?;
    for e in entries.flatten() {
        let name = e.file_name();
        let name = name.to_string_lossy();
        if name.starts_with("libkrait_runtime") && name.ends_with(".a") {
            return Some(e.path().to_string_lossy().into_owned());
        }
    }
    None
}

pub fn static_link_available(target: TargetTriple) -> bool {
    static_crt_available(target) || tool_exists("ld.lld") || tool_exists("lld")
}

pub fn static_crt_available(target: TargetTriple) -> bool {
    crt_candidates(target).iter().any(|p| Path::new(p).exists())
}

fn crt_candidates(target: TargetTriple) -> Vec<&'static str> {
    match target {
        TargetTriple::X86_64Linux => vec![
            "/usr/lib/x86_64-linux-gnu/libc.a",
            "/usr/lib/x86_64-linux-gnu/crt1.o",
            "/usr/lib/libc.a",
        ],
        TargetTriple::X86_64LinuxMusl => vec![
            "/usr/lib/x86_64-linux-musl/libc.a",
            "/usr/lib/musl/lib/libc.a",
            "/lib/x86_64-linux-musl/libc.a",
        ],
        TargetTriple::Aarch64Linux => vec![
            "/usr/lib/aarch64-linux-gnu/libc.a",
            "/usr/aarch64-linux-gnu/lib/libc.a",
        ],
        TargetTriple::Aarch64LinuxMusl => vec![
            "/usr/lib/aarch64-linux-musl/libc.a",
            "/usr/aarch64-linux-musl/lib/libc.a",
        ],
        TargetTriple::Aarch64Macos => vec![],
    }
}

pub fn resolve_link_mode(opts: &CodegenOptions) -> Result<bool, BackendError> {
    if opts.crate_type == "cdylib" {
        if opts.link == LinkMode::Static {
            return Err(BackendError {
                message: "static linking is not supported for cdylib crates".into(),
            });
        }
        return Ok(false);
    }
    if !opts.target.is_linux() {
        if opts.link == LinkMode::Static {
            return Err(BackendError {
                message: format!(
                    "static linking requested for {}, but Darwin SDK static CRT is not available on this host",
                    opts.target
                ),
            });
        }
        return Ok(false);
    }
    match opts.link {
        LinkMode::Dynamic => Ok(false),
        LinkMode::Static => {
            if static_link_available(opts.target) {
                Ok(true)
            } else {
                Err(BackendError {
                    message: format!(
                        "static linking requested for {}, but no static libc/CRT or lld static link path is available",
                        opts.target
                    ),
                })
            }
        }
        LinkMode::Default => {
            if static_link_available(opts.target) {
                Ok(true)
            } else {
                eprintln!(
                    "krait: static libc/CRT or lld static link path not available for {}; falling back to dynamic linking",
                    opts.target
                );
                Ok(false)
            }
        }
    }
}

pub fn can_emit_executable(target: TargetTriple) -> bool {
    if target == TargetTriple::host() {
        return true;
    }
    if !target.is_linux() {
        return false;
    }
    if target.same_arch(TargetTriple::host()) && TargetTriple::host().is_linux() {
        return true;
    }
    cross_linker(target).is_some() && find_runtime_lib_for(target).is_some()
}

pub fn emit_unlinked_object(obj: &Path, output: &Path) -> Result<PathBuf, BackendError> {
    if let Some(parent) = output.parent() {
        std::fs::create_dir_all(parent).ok();
    }
    std::fs::copy(obj, output).map_err(|e| BackendError {
        message: format!("failed to write object {}: {e}", output.display()),
    })?;
    Ok(output.to_path_buf())
}

pub fn link_executable(
    obj: &Path,
    opts: &CodegenOptions,
    static_link: bool,
) -> Result<PathBuf, BackendError> {
    let linker = choose_linker(opts.target, static_link)?;
    let mut cmd = Command::new(&linker);
    if linker == "clang" || linker.ends_with("clang") {
        cmd.args(["-target", opts.target.as_str()]);
    }
    if static_link {
        cmd.arg("-static");
        if linker == "clang" && tool_exists("ld.lld") {
            cmd.args(["-fuse-ld=lld"]);
        }
    }
    if opts.target.is_musl() {
        if let Some(sysroot) = musl_sysroot(opts.target) {
            cmd.arg(format!("--sysroot={sysroot}"));
        }
    }
    cmd.arg(obj.to_str().unwrap());
    let runtime = find_runtime_lib_for(opts.target).or_else(|| {
        if opts.target.is_musl() || !opts.target.same_arch(TargetTriple::host()) {
            None
        } else {
            find_runtime_lib()
        }
    });
    if let Some(rt) = runtime {
        cmd.arg(rt);
        if opts.target.is_musl() {
            if let Some(unwind) = musl_libunwind(opts.target) {
                cmd.arg(unwind);
            }
        }
        if opts.target.is_linux() {
            cmd.args(["-lpthread", "-ldl", "-lm"]);
        } else {
            cmd.args(["-lpthread", "-lm"]);
        }
    } else if opts.target.is_musl() {
        return Err(BackendError {
            message: format!(
                "musl runtime libkrait_runtime.a not found for {}; build with `cargo build -p krait-runtime --target {}`",
                opts.target, opts.target
            ),
        });
    }
    cmd.args(["-o", opts.output.to_str().unwrap()]);
    let out = cmd.output().map_err(|e| BackendError {
        message: format!("{linker} failed to start: {e}"),
    })?;
    if !out.status.success() {
        return Err(BackendError {
            message: format!(
                "link failed for {} (static={static_link}): {}",
                opts.target,
                String::from_utf8_lossy(&out.stderr)
            ),
        });
    }
    Ok(opts.output.clone())
}

fn choose_linker(target: TargetTriple, static_link: bool) -> Result<String, BackendError> {
    if target.is_musl() && target.same_arch(TargetTriple::host()) && tool_exists("musl-gcc") {
        return Ok("musl-gcc".into());
    }
    if target.same_arch(TargetTriple::host()) {
        return Ok("clang".into());
    }
    if let Some(cc) = cross_linker(target) {
        return Ok(cc);
    }
    if static_link {
        return Err(BackendError {
            message: format!("no cross linker available for {target}"),
        });
    }
    Ok("clang".into())
}

fn cross_linker(target: TargetTriple) -> Option<String> {
    let candidates: &[&str] = match target {
        TargetTriple::Aarch64Linux | TargetTriple::Aarch64LinuxMusl => {
            &["aarch64-linux-gnu-gcc", "gcc-aarch64-linux-gnu"]
        }
        TargetTriple::X86_64Linux | TargetTriple::X86_64LinuxMusl => {
            &["x86_64-linux-gnu-gcc", "gcc-x86-64-linux-gnu"]
        }
        TargetTriple::Aarch64Macos => &[],
    };
    candidates
        .iter()
        .find(|c| tool_exists(c))
        .map(|s| (*s).to_string())
}

fn musl_libunwind(target: TargetTriple) -> Option<String> {
    let sysroot = Command::new("rustc")
        .args(["--print", "sysroot"])
        .output()
        .ok()
        .and_then(|o| String::from_utf8(o.stdout).ok())?;
    let path = PathBuf::from(sysroot.trim())
        .join("lib/rustlib")
        .join(target.as_str())
        .join("lib/self-contained/libunwind.a");
    if path.exists() {
        Some(path.to_string_lossy().into_owned())
    } else {
        None
    }
}

fn musl_sysroot(target: TargetTriple) -> Option<String> {
    let paths: &[&str] = match target {
        TargetTriple::X86_64LinuxMusl => &["/usr/lib/x86_64-linux-musl", "/usr"],
        TargetTriple::Aarch64LinuxMusl => &["/usr/lib/aarch64-linux-musl"],
        _ => &[],
    };
    paths
        .iter()
        .find(|p| Path::new(p).join("libc.a").exists() || Path::new(p).exists())
        .map(|s| (*s).to_string())
}

pub fn tool_exists(name: &str) -> bool {
    Command::new(name)
        .arg("--version")
        .output()
        .map(|o| o.status.success() || !o.stdout.is_empty() || !o.stderr.is_empty())
        .unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;
    use krait_ports::OptLevel;

    fn opts(target: TargetTriple, link: LinkMode) -> CodegenOptions {
        CodegenOptions {
            target,
            opt: OptLevel::O0,
            proved: false,
            emit_llvm: false,
            incremental: false,
            cache_dir: PathBuf::from("/tmp/krait-link-test"),
            output: PathBuf::from("/tmp/krait-link-test.out"),
            crate_type: "bin".into(),
            link,
        }
    }

    #[test]
    fn default_linux_prefers_static_when_crt_exists() {
        if static_link_available(TargetTriple::X86_64Linux) {
            let want =
                resolve_link_mode(&opts(TargetTriple::X86_64Linux, LinkMode::Default)).unwrap();
            assert!(want);
        }
    }

    #[test]
    fn explicit_dynamic_skips_static() {
        let want = resolve_link_mode(&opts(TargetTriple::host(), LinkMode::Dynamic)).unwrap();
        assert!(!want);
    }

    #[test]
    fn darwin_default_link_is_dynamic() {
        let want = resolve_link_mode(&opts(TargetTriple::Aarch64Macos, LinkMode::Default)).unwrap();
        assert!(!want);
    }

    #[test]
    fn darwin_static_link_is_rejected() {
        let err =
            resolve_link_mode(&opts(TargetTriple::Aarch64Macos, LinkMode::Static)).unwrap_err();
        assert!(err.message.contains("static"));
    }

    #[test]
    fn host_can_emit_an_executable() {
        assert!(can_emit_executable(TargetTriple::host()));
    }

    #[test]
    fn darwin_executable_requires_a_darwin_host() {
        let can = can_emit_executable(TargetTriple::Aarch64Macos);
        if TargetTriple::host() == TargetTriple::Aarch64Macos {
            assert!(can);
        } else {
            assert!(!can);
        }
    }
}
