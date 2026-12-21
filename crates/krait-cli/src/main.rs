mod release;

use krait_adapters::{Cvc5Solver, LlvmBackend, OsFileSystem, Z3Solver};
use krait_application::{build_source, check_source, BuildOptions};
use krait_domain::TargetTriple;
use krait_ports::{FileSystemPort, SolverPort};
use std::env;
use std::path::PathBuf;
use std::process::{exit, Command};

fn main() {
    let mut args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        eprintln!("usage: krait <check|build|test|axioms|release> <file.kr> [options]");
        exit(2);
    }
    let cmd = args.remove(0);
    let code = match cmd.as_str() {
        "check" => cmd_check(&args),
        "build" => cmd_build(&args),
        "test" => cmd_test(&args),
        "axioms" => cmd_axioms(&args),
        "release" => cmd_release(&args),
        other => {
            eprintln!("unknown command `{other}`");
            2
        }
    };
    exit(code);
}

fn cmd_check(args: &[String]) -> i32 {
    let (file, opts) = parse_common(args);
    let src = read_file(&file);
    let solver = pick_solver(&opts);
    let report = check_source(&file, &src, solver.as_ref());
    if opts.json {
        println!(
            "{}",
            serde_json::to_string_pretty(&report.diagnostics).unwrap()
        );
    } else if report.ok {
        println!("ok: {file}");
    } else {
        for d in &report.diagnostics {
            eprintln!("{} {}:{}: {}", d.code, d.span.file, d.span.line, d.message);
            if !d.counterexample.is_empty() {
                eprintln!(
                    "  counterexample: {}",
                    serde_json::to_string(&d.counterexample).unwrap()
                );
            }
        }
    }
    if report.ok {
        0
    } else {
        1
    }
}

fn cmd_build(args: &[String]) -> i32 {
    let (file, opts) = parse_common(args);
    let src = read_file(&file);
    let solver = pick_solver(&opts);
    let backend = LlvmBackend;
    let report = build_source(
        &file,
        &src,
        solver.as_ref(),
        &backend,
        &BuildOptions {
            target: opts.target,
            proved: !opts.unproved,
            release: opts.release,
            emit_llvm: opts.emit_llvm,
            incremental: opts.incremental,
            output: opts.output.clone(),
            cache_dir: opts.cache_dir.clone(),
            crate_type: opts.crate_type.clone(),
            link: opts.link,
        },
    );
    if !report.ok {
        for d in &report.diagnostics {
            eprintln!("{}: {}", d.code, d.message);
        }
        return 1;
    }
    if let Some(art) = report.artifact {
        if opts.emit_llvm {
            print!("{}", art.llvm_ir);
        } else if let Some(p) = art.binary_path {
            println!("built {}", p.display());
        }
    }
    0
}

fn cmd_test(args: &[String]) -> i32 {
    let (file, opts) = parse_common(args);
    let src = read_file(&file);
    let solver = pick_solver(&opts);
    let backend = LlvmBackend;
    let out = opts.output.clone();
    let report = build_source(
        &file,
        &src,
        solver.as_ref(),
        &backend,
        &BuildOptions {
            target: TargetTriple::host(),
            proved: !opts.unproved,
            release: false,
            emit_llvm: false,
            incremental: true,
            output: out.clone(),
            cache_dir: opts.cache_dir.clone(),
            crate_type: "bin".into(),
            link: krait_domain::LinkMode::Default,
        },
    );
    if !report.ok {
        eprintln!("test build failed");
        return 1;
    }
    let status = Command::new(&out).status();
    match status {
        Ok(s) if s.success() => {
            println!("test ok: {file}");
            0
        }
        Ok(s) => {
            eprintln!("test failed: {s}");
            1
        }
        Err(e) => {
            eprintln!("failed to run {}: {e}", out.display());
            1
        }
    }
}

fn cmd_release(args: &[String]) -> i32 {
    release::cmd_release(args)
}

fn cmd_axioms(args: &[String]) -> i32 {
    let (file, opts) = parse_common(args);
    let src = read_file(&file);
    let solver = pick_solver(&opts);
    let report = check_source(&file, &src, solver.as_ref());
    println!("{}", serde_json::to_string_pretty(&report.axioms).unwrap());
    0
}

struct CliOpts {
    json: bool,
    unproved: bool,
    release: bool,
    emit_llvm: bool,
    incremental: bool,
    solver: String,
    target: TargetTriple,
    output: PathBuf,
    cache_dir: PathBuf,
    crate_type: String,
    link: krait_domain::LinkMode,
}

fn parse_common(args: &[String]) -> (String, CliOpts) {
    let mut file = None;
    let mut opts = CliOpts {
        json: false,
        unproved: false,
        release: false,
        emit_llvm: false,
        incremental: true,
        solver: "z3".into(),
        target: TargetTriple::host(),
        output: PathBuf::from("a.out"),
        cache_dir: PathBuf::from(".krait-cache"),
        crate_type: "bin".into(),
        link: krait_domain::LinkMode::Default,
    };
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--json" => opts.json = true,
            "--unproved" | "--debug" => opts.unproved = true,
            "--release" => opts.release = true,
            "--emit-llvm" => opts.emit_llvm = true,
            "--solver" => {
                i += 1;
                opts.solver = args.get(i).cloned().unwrap_or_else(|| "z3".into());
            }
            "--target" => {
                i += 1;
                let t = args.get(i).map(String::as_str).unwrap_or("");
                opts.target = TargetTriple::parse(t).unwrap_or_else(|| {
                    eprintln!("unknown target `{t}`");
                    exit(2);
                });
            }
            "-o" => {
                i += 1;
                opts.output = PathBuf::from(args.get(i).cloned().unwrap_or_else(|| "a.out".into()));
            }
            "--crate-type" => {
                i += 1;
                opts.crate_type = args.get(i).cloned().unwrap_or_else(|| "bin".into());
            }
            "--static" => opts.link = krait_domain::LinkMode::Static,
            "--dynamic" => opts.link = krait_domain::LinkMode::Dynamic,
            "--cache-dir" => {
                i += 1;
                opts.cache_dir =
                    PathBuf::from(args.get(i).cloned().unwrap_or_else(|| ".krait-cache".into()));
            }
            other if !other.starts_with('-') => file = Some(other.to_string()),
            other => {
                eprintln!("unknown option `{other}`");
                exit(2);
            }
        }
        i += 1;
    }
    if opts.cache_dir == PathBuf::from(".krait-cache") {
        let stem = opts
            .output
            .file_name()
            .and_then(|s| s.to_str())
            .unwrap_or("out");
        opts.cache_dir = PathBuf::from(format!(".krait-cache/{stem}"));
    }
    (file.expect("missing .kr file"), opts)
}

fn pick_solver(opts: &CliOpts) -> Box<dyn SolverPort> {
    if opts.solver == "cvc5" {
        Box::new(Cvc5Solver)
    } else {
        Box::new(Z3Solver)
    }
}

fn read_file(path: &str) -> String {
    OsFileSystem
        .read_to_string(std::path::Path::new(path))
        .unwrap_or_else(|e| {
            eprintln!("cannot read {path}: {e}");
            exit(1);
        })
}
