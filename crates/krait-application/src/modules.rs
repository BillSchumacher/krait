use crate::parser::parse_source;
use krait_domain::ast::*;
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};

pub fn expand_modules(file: &str, program: Program) -> Result<Program, String> {
    let dir = Path::new(file)
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."))
        .to_path_buf();
    let mut visited = HashSet::new();
    let mut stack = HashSet::new();
    visited.insert(PathBuf::from(file));
    stack.insert(PathBuf::from(file));
    let items = expand_items(program.items, &dir, "", &mut visited, &mut stack)?;
    stack.remove(&PathBuf::from(file));
    Ok(Program {
        items,
        file: program.file,
    })
}

fn expand_items(
    items: Vec<Item>,
    dir: &Path,
    prefix: &str,
    visited: &mut HashSet<PathBuf>,
    stack: &mut HashSet<PathBuf>,
) -> Result<Vec<Item>, String> {
    let mut local = Vec::new();
    let mut nested = Vec::new();
    let mut aliases = HashMap::new();
    for item in items {
        match item {
            Item::Mod(m) => {
                let child_prefix = if m.body.is_some() {
                    qualify(prefix, &m.name)
                } else {
                    m.name.clone()
                };
                let file_mod = m.body.is_none();
                let body = if let Some(body) = m.body {
                    body
                } else {
                    load_file_mod(dir, &m.name, visited, stack)?
                };
                nested.extend(expand_items(body, dir, &child_prefix, visited, stack)?);
                if file_mod {
                    stack.remove(&dir.join(format!("{}.kr", m.name)));
                }
            }
            Item::Use(u) => {
                aliases.insert(u.item.clone(), qualify(&u.module, &u.item));
            }
            other => local.push(other),
        }
    }
    let locals = module_names(&local);
    let mut out: Vec<Item> = local
        .into_iter()
        .map(|it| rewrite_item(it, prefix, &aliases, &locals))
        .collect();
    out.extend(nested);
    Ok(out)
}

fn module_names(items: &[Item]) -> HashSet<String> {
    let mut names = HashSet::new();
    for item in items {
        match item {
            Item::Fn(f) => {
                names.insert(f.name.clone());
            }
            Item::Struct(s) => {
                names.insert(s.name.clone());
            }
            Item::Enum(e) => {
                names.insert(e.name.clone());
            }
            Item::Extern(b) => {
                for f in &b.functions {
                    names.insert(f.name.clone());
                }
            }
            Item::Mod(_) | Item::Use(_) => {}
        }
    }
    names
}

fn load_file_mod(
    dir: &Path,
    name: &str,
    visited: &mut HashSet<PathBuf>,
    stack: &mut HashSet<PathBuf>,
) -> Result<Vec<Item>, String> {
    let path = dir.join(format!("{name}.kr"));
    if stack.contains(&path) {
        return Err(format!("cyclic module `{name}`"));
    }
    if !visited.insert(path.clone()) {
        return Ok(Vec::new());
    }
    stack.insert(path.clone());
    let src = std::fs::read_to_string(&path)
        .map_err(|e| format!("cannot read module `{name}` at {}: {e}", path.display()))?;
    let parsed = parse_source(&path.display().to_string(), &src)?;
    Ok(parsed.items)
}

fn qualify(prefix: &str, name: &str) -> String {
    if prefix.is_empty() {
        name.to_string()
    } else {
        format!("{prefix}::{name}")
    }
}

fn rewrite_item(
    item: Item,
    prefix: &str,
    aliases: &HashMap<String, String>,
    locals: &HashSet<String>,
) -> Item {
    match item {
        Item::Fn(mut f) => {
            f.name = map_name(&f.name, prefix, aliases);
            rewrite_block(&mut f.body, prefix, aliases, locals);
            for e in &mut f.requires {
                rewrite_expr(e, prefix, aliases, locals);
            }
            for e in &mut f.ensures {
                rewrite_expr(e, prefix, aliases, locals);
            }
            for p in &mut f.params {
                rewrite_type(&mut p.ty, prefix, aliases, locals);
            }
            if let Some(t) = &mut f.ret {
                rewrite_type(t, prefix, aliases, locals);
            }
            Item::Fn(f)
        }
        Item::Struct(mut s) => {
            s.name = map_name(&s.name, prefix, aliases);
            for f in &mut s.fields {
                rewrite_type(&mut f.ty, prefix, aliases, locals);
            }
            Item::Struct(s)
        }
        Item::Enum(mut e) => {
            e.name = map_name(&e.name, prefix, aliases);
            Item::Enum(e)
        }
        Item::Extern(mut b) => {
            for f in &mut b.functions {
                for p in &mut f.params {
                    rewrite_type(&mut p.ty, prefix, aliases, locals);
                }
                if let Some(t) = &mut f.ret {
                    rewrite_type(t, prefix, aliases, locals);
                }
            }
            Item::Extern(b)
        }
        other => other,
    }
}

fn map_name(name: &str, prefix: &str, aliases: &HashMap<String, String>) -> String {
    if let Some(a) = aliases.get(name) {
        return a.clone();
    }
    qualify(prefix, name)
}

fn rewrite_type(
    ty: &mut AstType,
    prefix: &str,
    aliases: &HashMap<String, String>,
    locals: &HashSet<String>,
) {
    match ty {
        AstType::Named { name, args, .. } => {
            *name = map_type_name(name, prefix, aliases, locals);
            for a in args {
                if let TypeArg::Type(t) = a {
                    rewrite_type(t, prefix, aliases, locals);
                }
            }
        }
        AstType::Ref { inner, .. } | AstType::Ptr { inner, .. } => {
            rewrite_type(inner, prefix, aliases, locals)
        }
        AstType::Array { elem, .. } | AstType::Slice { elem, .. } => {
            rewrite_type(elem, prefix, aliases, locals)
        }
        AstType::Unit { .. } => {}
    }
}

fn map_type_name(
    name: &str,
    prefix: &str,
    aliases: &HashMap<String, String>,
    locals: &HashSet<String>,
) -> String {
    if let Some(a) = aliases.get(name) {
        return a.clone();
    }
    if locals.contains(name) {
        qualify(prefix, name)
    } else {
        name.to_string()
    }
}

fn rewrite_block(
    block: &mut Block,
    prefix: &str,
    aliases: &HashMap<String, String>,
    locals: &HashSet<String>,
) {
    for s in &mut block.stmts {
        rewrite_stmt(s, prefix, aliases, locals);
    }
    if let Some(t) = &mut block.tail {
        rewrite_expr(t, prefix, aliases, locals);
    }
}

fn rewrite_stmt(
    stmt: &mut Stmt,
    prefix: &str,
    aliases: &HashMap<String, String>,
    locals: &HashSet<String>,
) {
    match stmt {
        Stmt::Let { ty, init, .. } => {
            if let Some(t) = ty {
                rewrite_type(t, prefix, aliases, locals);
            }
            rewrite_expr(init, prefix, aliases, locals);
        }
        Stmt::Assign { target, value, .. } => {
            rewrite_expr(target, prefix, aliases, locals);
            rewrite_expr(value, prefix, aliases, locals);
        }
        Stmt::Expr(e) => rewrite_expr(e, prefix, aliases, locals),
        Stmt::While { cond, body, .. } => {
            rewrite_expr(cond, prefix, aliases, locals);
            rewrite_block(body, prefix, aliases, locals);
        }
        Stmt::For {
            start, end, body, ..
        } => {
            rewrite_expr(start, prefix, aliases, locals);
            rewrite_expr(end, prefix, aliases, locals);
            rewrite_block(body, prefix, aliases, locals);
        }
        Stmt::Return { value, .. } => {
            if let Some(v) = value {
                rewrite_expr(v, prefix, aliases, locals);
            }
        }
    }
}

fn rewrite_expr(
    expr: &mut Expr,
    prefix: &str,
    aliases: &HashMap<String, String>,
    locals: &HashSet<String>,
) {
    match &mut expr.kind {
        ExprKind::Ident(n) => *n = map_value_name(n, prefix, aliases, locals),
        ExprKind::EnumLit { name, .. } => *name = map_type_name(name, prefix, aliases, locals),
        ExprKind::StructLit { name, fields } => {
            *name = map_type_name(name, prefix, aliases, locals);
            for (_, e) in fields {
                rewrite_expr(e, prefix, aliases, locals);
            }
        }
        ExprKind::Unary { expr, .. } | ExprKind::Cast { expr, .. } | ExprKind::Ref { expr, .. } => {
            rewrite_expr(expr, prefix, aliases, locals);
        }
        ExprKind::Binary { lhs, rhs, .. } => {
            rewrite_expr(lhs, prefix, aliases, locals);
            rewrite_expr(rhs, prefix, aliases, locals);
        }
        ExprKind::Call { callee, args } => {
            rewrite_expr(callee, prefix, aliases, locals);
            for a in args {
                rewrite_expr(a, prefix, aliases, locals);
            }
        }
        ExprKind::Method {
            recv,
            args,
            type_args,
            ..
        } => {
            rewrite_expr(recv, prefix, aliases, locals);
            for a in args {
                rewrite_expr(a, prefix, aliases, locals);
            }
            for t in type_args {
                rewrite_type(t, prefix, aliases, locals);
            }
        }
        ExprKind::Index { base, indices } => {
            rewrite_expr(base, prefix, aliases, locals);
            for i in indices {
                rewrite_expr(i, prefix, aliases, locals);
            }
        }
        ExprKind::Field { base, .. } => rewrite_expr(base, prefix, aliases, locals),
        ExprKind::Array(es) => {
            for e in es {
                rewrite_expr(e, prefix, aliases, locals);
            }
        }
        ExprKind::If {
            cond,
            then_b,
            else_b,
        } => {
            rewrite_expr(cond, prefix, aliases, locals);
            rewrite_block(then_b, prefix, aliases, locals);
            if let Some(e) = else_b {
                rewrite_block(e, prefix, aliases, locals);
            }
        }
        ExprKind::Block(b) => rewrite_block(b, prefix, aliases, locals),
        ExprKind::Match { scrutinee, arms } => {
            rewrite_expr(scrutinee, prefix, aliases, locals);
            for arm in arms {
                if let Some(n) = &mut arm.enum_name {
                    *n = map_type_name(n, prefix, aliases, locals);
                }
                rewrite_expr(&mut arm.body, prefix, aliases, locals);
            }
        }
        ExprKind::Forall { vars, body } => {
            for (_, s, e) in vars {
                rewrite_expr(s, prefix, aliases, locals);
                rewrite_expr(e, prefix, aliases, locals);
            }
            rewrite_expr(body, prefix, aliases, locals);
        }
        ExprKind::Int(_) | ExprKind::Float(_) | ExprKind::Bool(_) | ExprKind::Str(_) => {}
    }
}

fn map_value_name(
    name: &str,
    prefix: &str,
    aliases: &HashMap<String, String>,
    locals: &HashSet<String>,
) -> String {
    if let Some(a) = aliases.get(name) {
        return a.clone();
    }
    if locals.contains(name) {
        qualify(prefix, name)
    } else {
        name.to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn use_alias_rewrites_unqualified_call() {
        let src = r#"
            mod math {
                fn add(a: i32, b: i32) -> i32 { a + b }
            }
            use math::add;
            fn main() -> i32 { add(1, 2) }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        let e = expand_modules("t.kr", p).unwrap();
        let main = e.items.iter().find_map(|i| match i {
            Item::Fn(f) if f.name == "main" => Some(f),
            _ => None,
        });
        let main = main.expect("main");
        let tail = main.body.tail.as_ref().expect("tail");
        match &tail.kind {
            ExprKind::Call { callee, .. } => match &callee.kind {
                ExprKind::Ident(n) => assert_eq!(n, "math::add"),
                other => panic!("{other:?}"),
            },
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn nested_file_module_keeps_sibling_prefix() {
        let dir = std::env::temp_dir().join(format!("krait-nested-mod-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("util.kr"), "fn one() -> i32 { 1 }\n").unwrap();
        std::fs::write(
            dir.join("cc.kr"),
            "mod util;\nfn two() -> i32 { util::one() + 1 }\n",
        )
        .unwrap();
        let main = dir.join("main.kr");
        let src = "mod cc;\nmod util;\nfn main() -> i32 { cc::two() + util::one() }\n";
        std::fs::write(&main, src).unwrap();
        let p = parse_source(main.to_str().unwrap(), src).unwrap();
        let e = expand_modules(main.to_str().unwrap(), p).expect("nested file modules");
        let names: Vec<_> = e
            .items
            .iter()
            .filter_map(|i| match i {
                Item::Fn(f) => Some(f.name.clone()),
                _ => None,
            })
            .collect();
        assert!(names.contains(&"util::one".into()), "{names:?}");
        assert!(names.contains(&"cc::two".into()), "{names:?}");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn diamond_file_modules_load_once() {
        let dir = std::env::temp_dir().join(format!("krait-diamond-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("a.kr"), "fn fa() -> i32 { 1 }\n").unwrap();
        std::fs::write(
            dir.join("b.kr"),
            "mod a;\nuse a::fa;\nfn fb() -> i32 { fa() }\n",
        )
        .unwrap();
        let main = dir.join("main.kr");
        let src = "mod a;\nmod b;\nfn main() -> i32 { a::fa() + b::fb() }\n";
        std::fs::write(&main, src).unwrap();
        let p = parse_source(main.to_str().unwrap(), src).unwrap();
        let e = expand_modules(main.to_str().unwrap(), p).expect("diamond modules");
        let names: Vec<_> = e
            .items
            .iter()
            .filter_map(|i| match i {
                Item::Fn(f) => Some(f.name.clone()),
                _ => None,
            })
            .collect();
        assert!(names.contains(&"a::fa".into()), "{names:?}");
        assert!(names.contains(&"b::fb".into()), "{names:?}");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn inline_module_prefixes_function_names() {
        let src = r#"
            mod math {
                fn add(a: i32, b: i32) -> i32 { a + b }
            }
            fn main() -> i32 { math::add(1, 2) }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        let e = expand_modules("t.kr", p).unwrap();
        let names: Vec<_> = e
            .items
            .iter()
            .filter_map(|i| match i {
                Item::Fn(f) => Some(f.name.clone()),
                _ => None,
            })
            .collect();
        assert!(names.contains(&"math::add".into()), "{names:?}");
        assert!(names.contains(&"main".into()), "{names:?}");
    }
}
