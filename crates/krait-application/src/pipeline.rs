use crate::borrowck::borrowck_program;
use crate::linearity::linearity_program;
use crate::mir_lower::lower_program;
use crate::parser::parse_source;
use crate::resolve::{resolve_block_names, resolve_program};
use crate::typeck::typeck_program;
use krait_domain::ast::Item;
use krait_domain::{Diagnostic, HirProgram, MirProgram, Program};
use std::collections::HashSet;

pub struct FrontEnd {
    pub ast: Program,
    pub hir: HirProgram,
    pub mir: MirProgram,
}

pub fn compile_to_mir(file: &str, src: &str) -> Result<FrontEnd, Vec<Diagnostic>> {
    let ast = parse_source(file, src).map_err(|e| {
        vec![Diagnostic::error(
            "K0001",
            "",
            &krait_domain::Span::new(file, 1, 1, 0, 0),
            e,
        )]
    })?;
    let ast = crate::modules::expand_modules(file, ast).map_err(|e| {
        vec![Diagnostic::error(
            "K0002",
            "",
            &krait_domain::Span::new(file, 1, 1, 0, 0),
            e,
        )]
    })?;
    let fns = resolve_program(&ast)?;
    let mut diags = Vec::new();
    for item in &ast.items {
        if let Item::Fn(f) = item {
            let mut locals: HashSet<String> = f.params.iter().map(|p| p.name.clone()).collect();
            for g in &f.generics {
                match g {
                    krait_domain::ast::GenericParam::Const { name, .. }
                    | krait_domain::ast::GenericParam::Type { name, .. } => {
                        locals.insert(name.clone());
                    }
                }
            }
            locals.insert("result".into());
            resolve_block_names(&f.body, &mut locals, &fns, &mut diags, &f.name);
            for req in &f.requires {
                crate::resolve_req(req, &locals, &fns, &mut diags, &f.name);
            }
        }
    }
    if !diags.is_empty() {
        return Err(diags);
    }
    let hir = typeck_program(&ast)?;
    diags.extend(borrowck_program(&hir));
    diags.extend(linearity_program(&hir));
    if !diags.is_empty() {
        return Err(diags);
    }
    let mir = lower_program(&hir);
    diags.extend(crate::gpu::check_gpu_kernels(&hir));
    if !diags.is_empty() {
        return Err(diags);
    }
    Ok(FrontEnd { ast, hir, mir })
}

/// Resolve names inside a contract expression.
pub fn resolve_req(
    expr: &krait_domain::ast::Expr,
    locals: &HashSet<String>,
    fns: &HashSet<String>,
    diags: &mut Vec<Diagnostic>,
    fname: &str,
) {
    let mut block_locals = locals.clone();
    let dummy = krait_domain::ast::Block {
        stmts: vec![krait_domain::ast::Stmt::Expr(expr.clone())],
        tail: None,
        span: expr.span.clone(),
    };
    resolve_block_names(&dummy, &mut block_locals, fns, diags, fname);
}
