use krait_domain::ast::*;
use krait_domain::hir::*;
use krait_domain::types::*;
use krait_domain::Diagnostic;
use std::collections::HashMap;

pub struct Typeck<'a> {
    fns: HashMap<String, FnSig>,
    locals: HashMap<String, Type>,
    generics: HashMap<String, Type>,
    enums: HashMap<String, Vec<String>>,
    pub(crate) structs: HashMap<String, Vec<(String, Type)>>,
    diags: Vec<Diagnostic>,
    fname: String,
    _file: &'a str,
}

#[derive(Clone)]
struct FnSig {
    params: Vec<Type>,
    ret: Type,
}

#[cfg(test)]
#[path = "typeck_tests.rs"]
mod tests;

pub fn typeck_program(program: &Program) -> Result<HirProgram, Vec<Diagnostic>> {
    let structs = crate::typeck_struct::collect_structs(program);
    let fns = collect_sigs(program, &structs);
    let enums = crate::typeck_selfhost::collect_enums(program);
    let mut functions = Vec::new();
    let mut diags = Vec::new();
    for item in &program.items {
        match item {
            Item::Fn(f) => {
                let mut ck = Typeck {
                    fns: fns.clone(),
                    locals: HashMap::new(),
                    generics: HashMap::new(),
                    enums: enums.clone(),
                    structs: structs.clone(),
                    diags: Vec::new(),
                    fname: f.name.clone(),
                    _file: &program.file,
                };
                match ck.check_fn(f) {
                    Ok(hf) => functions.push(hf),
                    Err(()) => {}
                }
                diags.extend(ck.diags);
            }
            Item::Extern(block) => {
                for f in &block.functions {
                    functions.push(crate::typeck_phase2::extern_hir(f));
                }
            }
            Item::Struct(_) | Item::Enum(_) | Item::Mod(_) | Item::Use(_) => {}
        }
    }
    if diags
        .iter()
        .any(|d| d.status == krait_domain::DiagStatus::Error)
    {
        Err(diags)
    } else {
        Ok(HirProgram {
            functions,
            file: program.file.clone(),
        })
    }
}

fn collect_sigs(
    program: &Program,
    structs: &HashMap<String, Vec<(String, Type)>>,
) -> HashMap<String, FnSig> {
    let mut fns = HashMap::new();
    for item in &program.items {
        match item {
            Item::Fn(f) => {
                fns.insert(f.name.clone(), sig_of(&f.params, f.ret.as_ref(), structs));
            }
            Item::Extern(block) => {
                for f in &block.functions {
                    fns.insert(f.name.clone(), sig_of(&f.params, f.ret.as_ref(), structs));
                }
            }
            Item::Struct(_) | Item::Enum(_) | Item::Mod(_) | Item::Use(_) => {}
        }
    }
    for name in builtin_names() {
        if let Some((params, ret)) = crate::typeck_phase2::builtin_sig(name)
            .or_else(|| crate::typeck_selfhost::builtin_sig(name))
        {
            fns.insert((*name).to_string(), FnSig { params, ret });
        }
    }
    fns
}

fn sig_of(
    params: &[Param],
    ret: Option<&AstType>,
    structs: &HashMap<String, Vec<(String, Type)>>,
) -> FnSig {
    FnSig {
        params: params
            .iter()
            .map(|p| {
                crate::typeck_struct::rewrite_named(lower_type_simple(&p.ty, &HashMap::new()), structs)
            })
            .collect(),
        ret: ret
            .map(|t| {
                crate::typeck_struct::rewrite_named(lower_type_simple(t, &HashMap::new()), structs)
            })
            .unwrap_or(Type::Unit),
    }
}

fn builtin_names() -> &'static [&'static str] {
    &[
        "simd_dot",
        "simd_dot_i8",
        "atomic_load_relaxed",
        "atomic_load_acquire",
        "atomic_load_seqcst",
        "atomic_store_relaxed",
        "atomic_store_release",
        "atomic_store_seqcst",
        "atomic_fetch_add_relaxed",
        "atomic_fetch_add_acquire",
        "atomic_fetch_add_release",
        "atomic_fetch_add_acqrel",
        "atomic_fetch_add_seqcst",
        "fault_scope_begin",
        "fault_scope_end",
        "str_len",
        "str_byte",
        "read_file",
        "write_file",
        "print_i32",
        "print_str",
        "buf_new",
        "buf_push",
        "buf_len",
        "buf_byte",
    ]
}

impl<'a> Typeck<'a> {
    fn check_fn(&mut self, f: &FnItem) -> Result<HirFn, ()> {
        for g in &f.generics {
            match g {
                GenericParam::Type { name, .. } => {
                    self.generics
                        .insert(name.clone(), Type::Param(name.clone()));
                }
                GenericParam::Const { name, .. } => {
                    self.generics
                        .insert(name.clone(), Type::ConstParam(name.clone()));
                    self.locals.insert(name.clone(), Type::Int(IntTy::Usize));
                }
            }
        }
        let mut params = Vec::new();
        for p in &f.params {
            let ty = self.lower_type(&p.ty);
            self.locals.insert(p.name.clone(), ty.clone());
            params.push(HirParam {
                name: p.name.clone(),
                ty,
                span: p.span.clone(),
            });
        }
        let ret = f
            .ret
            .as_ref()
            .map(|t| self.lower_type(t))
            .unwrap_or(Type::Unit);
        let requires = f
            .requires
            .iter()
            .map(|e| self.check_expr(e, Some(&Type::Bool)))
            .collect();
        self.locals.insert("result".into(), ret.clone());
        let ensures = f
            .ensures
            .iter()
            .map(|e| self.check_expr(e, Some(&Type::Bool)))
            .collect();
        let body = self.check_block(&f.body, Some(&ret));
        if body.ty != Type::Unit && body.ty != ret && ret != Type::Unit && body.ty != Type::Error {
            self.err(
                &f.span,
                format!(
                    "return type mismatch: expected {}, found {}",
                    ret.display(),
                    body.ty.display()
                ),
            );
        }
        let generics = f
            .generics
            .iter()
            .map(|g| match g {
                GenericParam::Type { name, .. } => HirGeneric::Type(name.clone()),
                GenericParam::Const { name, ty, .. } => HirGeneric::Const {
                    name: name.clone(),
                    ty: self.lower_type(ty),
                },
            })
            .collect();
        Ok(HirFn {
            name: f.name.clone(),
            generics,
            params,
            ret,
            requires,
            ensures,
            attrs: f.attrs.clone(),
            body,
            span: f.span.clone(),
        })
    }

    fn check_block(&mut self, block: &Block, expected: Option<&Type>) -> HirBlock {
        let saved = self.locals.clone();
        let mut stmts = Vec::new();
        for stmt in &block.stmts {
            stmts.push(self.check_stmt(stmt));
        }
        let tail = block
            .tail
            .as_ref()
            .map(|e| Box::new(self.check_expr(e, expected)));
        let ty = tail.as_ref().map(|t| t.ty.clone()).unwrap_or(Type::Unit);
        self.locals = saved;
        HirBlock {
            stmts,
            tail,
            ty,
            span: block.span.clone(),
        }
    }

    fn check_stmt(&mut self, stmt: &Stmt) -> HirStmt {
        match stmt {
            Stmt::Let {
                mutable,
                name,
                ty,
                init,
                span,
            } => {
                let expected = ty.as_ref().map(|t| self.lower_type(t));
                let init_h = self.check_expr(init, expected.as_ref());
                let ty = expected.unwrap_or_else(|| init_h.ty.clone());
                if ty != init_h.ty && init_h.ty != Type::Error && ty != Type::Error {
                    if !coerce_ok(&init_h.ty, &ty) {
                        self.err(
                            span,
                            format!(
                                "let type mismatch: {} vs {}",
                                ty.display(),
                                init_h.ty.display()
                            ),
                        );
                    }
                }
                self.locals.insert(name.clone(), ty.clone());
                HirStmt::Let {
                    mutable: *mutable,
                    name: name.clone(),
                    ty,
                    init: init_h,
                    span: span.clone(),
                }
            }
            Stmt::Assign {
                target,
                value,
                span,
            } => {
                let t = self.check_expr(target, None);
                let v = self.check_expr(value, Some(&t.ty));
                HirStmt::Assign {
                    target: t,
                    value: v,
                    span: span.clone(),
                }
            }
            Stmt::Expr(e) => HirStmt::Expr(self.check_expr(e, None)),
            Stmt::While { cond, body, span } => HirStmt::While {
                cond: self.check_expr(cond, Some(&Type::Bool)),
                body: self.check_block(body, None),
                span: span.clone(),
            },
            Stmt::For {
                var,
                start,
                end,
                body,
                span,
            } => {
                let start_h = self.check_expr(start, Some(&Type::Int(IntTy::Usize)));
                let end_h = self.check_expr(end, Some(&Type::Int(IntTy::Usize)));
                self.locals.insert(var.clone(), Type::Int(IntTy::Usize));
                HirStmt::For {
                    var: var.clone(),
                    start: start_h,
                    end: end_h,
                    body: self.check_block(body, None),
                    span: span.clone(),
                }
            }
            Stmt::Return { value, span } => HirStmt::Return {
                value: value.as_ref().map(|v| self.check_expr(v, None)),
                span: span.clone(),
            },
        }
    }

    fn check_expr(&mut self, expr: &Expr, expected: Option<&Type>) -> HirExpr {
        let span = expr.span.clone();
        match &expr.kind {
            ExprKind::Int(n) => {
                let ty = expected
                    .cloned()
                    .filter(|t| t.is_int())
                    .unwrap_or(Type::Int(IntTy::I32));
                HirExpr {
                    kind: HirExprKind::Int(*n),
                    ty,
                    span,
                }
            }
            ExprKind::Float(s) => {
                let ty = expected
                    .cloned()
                    .filter(|t| t.is_float())
                    .unwrap_or(Type::Float(FloatTy::F64));
                HirExpr {
                    kind: HirExprKind::Float(s.clone()),
                    ty,
                    span,
                }
            }
            ExprKind::Bool(b) => HirExpr {
                kind: HirExprKind::Bool(*b),
                ty: Type::Bool,
                span,
            },
            ExprKind::Str(s) => HirExpr {
                kind: HirExprKind::Str(s.clone()),
                ty: Type::Str,
                span,
            },
            ExprKind::EnumLit { name, variant } => {
                let tag = self.enum_tag(name, variant, &span);
                crate::typeck_selfhost::check_enum_lit(tag, name, variant, span)
            }
            ExprKind::StructLit { name, fields } => {
                crate::typeck_struct::check_struct_lit(self, name, fields, span)
            }
            ExprKind::Match { scrutinee, arms } => {
                crate::typeck_selfhost::check_match(self, scrutinee, arms, expected, span)
            }
            ExprKind::Ident(n) => self.check_ident(n, span),
            ExprKind::Unary { op, expr } => {
                let e = self.check_expr(expr, expected);
                HirExpr {
                    kind: HirExprKind::Unary {
                        op: *op,
                        expr: Box::new(e.clone()),
                    },
                    ty: e.ty,
                    span,
                }
            }
            ExprKind::Binary { op, lhs, rhs } => self.check_binary(*op, lhs, rhs, expected, span),
            ExprKind::Call { callee, args } => self.check_call(callee, args, span),
            ExprKind::Method {
                recv,
                name,
                type_args,
                args,
            } => self.check_method(recv, name, type_args, args, span),
            ExprKind::Index { base, indices } => self.check_index(base, indices, span),
            ExprKind::Cast { expr, ty } => {
                let e = self.check_expr(expr, None);
                let to = self.lower_type(ty);
                HirExpr {
                    kind: HirExprKind::Convert {
                        expr: Box::new(e),
                        to: to.clone(),
                    },
                    ty: to,
                    span,
                }
            }
            ExprKind::Ref { mutable, expr } => {
                let e = self.check_expr(expr, None);
                let ty = Type::Ref {
                    mutable: *mutable,
                    inner: Box::new(e.ty.clone()),
                };
                HirExpr {
                    kind: HirExprKind::Ref {
                        mutable: *mutable,
                        expr: Box::new(e),
                    },
                    ty,
                    span,
                }
            }
            ExprKind::Array(elems) => self.check_array(elems, expected, span),
            ExprKind::If { .. } | ExprKind::Block(_) | ExprKind::Forall { .. } | ExprKind::Field { .. } => {
                self.check_compound(expr, expected)
            }
        }
    }

    fn check_ident(&mut self, n: &str, span: krait_domain::Span) -> HirExpr {
        if let Some(ty) = self.locals.get(n).cloned() {
            HirExpr {
                kind: HirExprKind::Local(n.to_string()),
                ty,
                span,
            }
        } else if self.generics.contains_key(n) {
            HirExpr {
                kind: HirExprKind::Const(ConstExpr::Param(n.to_string())),
                ty: Type::Int(IntTy::Usize),
                span,
            }
        } else if let Some(sig) = self.fns.get(n) {
            HirExpr {
                kind: HirExprKind::Local(n.to_string()),
                ty: Type::Fn {
                    params: sig.params.clone(),
                    ret: Box::new(sig.ret.clone()),
                },
                span,
            }
        } else {
            self.err(&span, format!("unknown name `{n}`"));
            HirExpr {
                kind: HirExprKind::Local(n.to_string()),
                ty: Type::Error,
                span,
            }
        }
    }

    fn check_array(
        &mut self,
        elems: &[Expr],
        expected: Option<&Type>,
        span: krait_domain::Span,
    ) -> HirExpr {
        let mut hs = Vec::new();
        let mut ety = Type::Error;
        for e in elems {
            let h = self.check_expr(e, expected.and_then(array_elem));
            ety = h.ty.clone();
            hs.push(h);
        }
        let n = hs.len() as i128;
        let arr = HirExpr {
            kind: HirExprKind::Array(hs),
            ty: Type::Array(Box::new(ety), ConstExpr::Lit(n)),
            span,
        };
        if let Some(exp) = expected {
            crate::typeck_phase2::array_as_simd(arr, exp)
        } else {
            arr
        }
    }

    fn check_compound(&mut self, expr: &Expr, expected: Option<&Type>) -> HirExpr {
        let span = expr.span.clone();
        match &expr.kind {
            ExprKind::If {
                cond,
                then_b,
                else_b,
            } => {
                let c = self.check_expr(cond, Some(&Type::Bool));
                let t = self.check_block(then_b, expected);
                let e = else_b.as_ref().map(|b| self.check_block(b, expected));
                let ty = t.ty.clone();
                HirExpr {
                    kind: HirExprKind::If {
                        cond: Box::new(c),
                        then_b: t,
                        else_b: e,
                    },
                    ty,
                    span,
                }
            }
            ExprKind::Block(b) => {
                let hb = self.check_block(b, expected);
                let ty = hb.ty.clone();
                HirExpr {
                    kind: HirExprKind::Block(hb),
                    ty,
                    span,
                }
            }
            ExprKind::Forall { body, .. } => {
                let b = self.check_expr(body, Some(&Type::Bool));
                HirExpr {
                    kind: b.kind,
                    ty: Type::Bool,
                    span,
                }
            }
            ExprKind::Field { base, name } => {
                crate::typeck_struct::check_field(self, base, name, span)
            }
            _ => HirExpr {
                kind: HirExprKind::Bool(false),
                ty: Type::Bool,
                span,
            },
        }
    }

    fn check_binary(
        &mut self,
        op: BinOp,
        lhs: &Expr,
        rhs: &Expr,
        expected: Option<&Type>,
        span: krait_domain::Span,
    ) -> HirExpr {
        let l = self.check_expr(lhs, expected.filter(|t| t.is_numeric()));
        let r = self.check_expr(rhs, Some(&l.ty));
        let ty = match op {
            BinOp::Eq
            | BinOp::Ne
            | BinOp::Lt
            | BinOp::Le
            | BinOp::Gt
            | BinOp::Ge
            | BinOp::And
            | BinOp::Or => Type::Bool,
            _ => l.ty.clone(),
        };
        HirExpr {
            kind: HirExprKind::Binary {
                op,
                lhs: Box::new(l),
                rhs: Box::new(r),
            },
            ty,
            span,
        }
    }

    fn check_call(&mut self, callee: &Expr, args: &[Expr], span: krait_domain::Span) -> HirExpr {
        let name = match &callee.kind {
            ExprKind::Ident(n) => n.clone(),
            _ => {
                self.err(&span, "unsupported callee");
                String::new()
            }
        };
        let sig = self.fns.get(&name).cloned();
        let mut hargs = Vec::new();
        for (i, a) in args.iter().enumerate() {
            let exp = sig.as_ref().and_then(|s| s.params.get(i));
            let h = self.check_expr(a, exp);
            if let Some(exp) = exp {
                if crate::typeck_phase3::device_mismatch(&h.ty, exp) {
                    self.err(&span, format!("cannot mix {} with {}", h.ty.display(), exp.display()));
                }
            }
            hargs.push(h);
        }
        if let Some(b) = crate::typeck_phase2::builtin_call(&name, hargs.clone(), span.clone()) {
            return b;
        }
        let ret = sig.map(|s| s.ret).unwrap_or(Type::Error);
        HirExpr {
            kind: HirExprKind::Call { name, args: hargs },
            ty: ret,
            span,
        }
    }

    fn check_method(
        &mut self,
        recv: &Expr,
        name: &str,
        type_args: &[AstType],
        args: &[Expr],
        span: krait_domain::Span,
    ) -> HirExpr {
        let r = self.check_expr(recv, None);
        let mut hargs = Vec::new();
        for a in args {
            hargs.push(self.check_expr(a, None));
        }
        if name == "to" {
            let to = type_args
                .first()
                .map(|t| self.lower_type(t))
                .unwrap_or(Type::Float(FloatTy::F32));
            return HirExpr {
                kind: HirExprKind::Convert {
                    expr: Box::new(r),
                    to: to.clone(),
                },
                ty: to,
                span,
            };
        }
        if name == "cast" {
            let to = type_args
                .first()
                .map(|t| self.lower_type(t))
                .unwrap_or(Type::Float(FloatTy::F32));
            let simd_ty = crate::typeck_phase2::simd_cast_ty(&r.ty, to);
            return HirExpr {
                kind: HirExprKind::SimdCast {
                    expr: Box::new(r),
                    to: simd_ty.clone(),
                },
                ty: simd_ty,
                span,
            };
        }
        if name == "is_finite" || name == "is_nan" {
            return HirExpr {
                kind: HirExprKind::Call {
                    name: name.into(),
                    args: vec![r],
                },
                ty: Type::Bool,
                span,
            };
        }
        HirExpr {
            kind: HirExprKind::Call {
                name: name.into(),
                args: {
                    let mut v = vec![r];
                    v.extend(hargs);
                    v
                },
            },
            ty: Type::Unit,
            span,
        }
    }

    fn check_index(&mut self, base: &Expr, indices: &[Expr], span: krait_domain::Span) -> HirExpr {
        let b = self.check_expr(base, None);
        let mut idxs = Vec::new();
        for i in indices {
            idxs.push(self.check_expr(i, Some(&Type::Int(IntTy::Usize))));
        }
        let ty = index_result_ty(&b.ty);
        HirExpr {
            kind: HirExprKind::Index {
                base: Box::new(b),
                indices: idxs,
            },
            ty,
            span,
        }
    }

    fn lower_type(&mut self, ty: &AstType) -> Type {
        crate::typeck_struct::rewrite_named(lower_type_simple(ty, &self.generics), &self.structs)
    }

    pub(crate) fn check_expr_pub(&mut self, expr: &Expr, expected: Option<&Type>) -> HirExpr {
        self.check_expr(expr, expected)
    }

    pub(crate) fn enum_tag(
        &mut self,
        name: &str,
        variant: &str,
        span: &krait_domain::Span,
    ) -> Option<i32> {
        let tag = self
            .enums
            .get(name)
            .and_then(|vs| vs.iter().position(|v| v == variant))
            .map(|i| i as i32);
        if tag.is_none() {
            self.err(span, format!("unknown enum variant `{name}::{variant}`"));
        }
        tag
    }

    pub(crate) fn err(&mut self, span: &krait_domain::Span, message: impl Into<String>) {
        self.diags
            .push(Diagnostic::error("K0201", &self.fname, span, message));
    }
}

fn array_elem(t: &Type) -> Option<&Type> {
    match t {
        Type::Array(e, _) => Some(e),
        Type::Tensor { elem, .. } => Some(elem),
        _ => None,
    }
}

fn coerce_ok(from: &Type, to: &Type) -> bool {
    from == to
        || matches!((from, to), (Type::Int(_), Type::Int(_)))
        || matches!(
            (from, to),
            (
                Type::Ref { inner: a, .. },
                Type::Ref { inner: b, .. }
            ) if a == b
        )
}

fn index_result_ty(ty: &Type) -> Type {
    match ty {
        Type::Array(e, _) | Type::Slice(e) => *e.clone(),
        Type::Tensor { elem, .. } => *elem.clone(),
        Type::Ref { inner, .. } => index_result_ty(inner),
        other => other.clone(),
    }
}

pub fn lower_type_simple(ty: &AstType, generics: &HashMap<String, Type>) -> Type {
    match ty {
        AstType::Unit { .. } => Type::Unit,
        AstType::Ref { mutable, inner, .. } => Type::Ref {
            mutable: *mutable,
            inner: Box::new(lower_type_simple(inner, generics)),
        },
        AstType::Slice { elem, .. } => Type::Slice(Box::new(lower_type_simple(elem, generics))),
        AstType::Ptr { mutable, inner, .. } => {
            crate::typeck_phase2::lower_ptr(*mutable, inner, generics)
        }
        AstType::Array { elem, len, .. } => {
            Type::Array(Box::new(lower_type_simple(elem, generics)), len.clone())
        }
        AstType::Named { name, args, .. } => {
            if let Some(p) = primitive_type(name) {
                return p;
            }
            if let Some(g) = generics.get(name) {
                return g.clone();
            }
            if name == "str" {
                return Type::Str;
            }
            if name == "Buf" {
                return Type::Buf;
            }
            if name.chars().next().map(|c| c.is_uppercase()).unwrap_or(false)
                && name != "Tensor"
                && name != "DeviceTensor"
                && name != "Simd"
                && name != "View"
                && name != "ViewMut"
            {
                return Type::Enum(name.clone());
            }
            if let Some(t) = crate::typeck_phase3::lower_ml_named(name, args, generics) {
                return t;
            }
            Type::Param(name.clone())
        }
    }
}
