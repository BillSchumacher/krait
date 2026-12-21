use crate::lexer::{Token, TokenKind};
use krait_domain::ast::*;
use krait_domain::types::{ConstExpr, ConstOp};
use krait_domain::Span;

pub struct Parser {
    tokens: Vec<Token>,
    i: usize,
    file: String,
    pub(crate) no_struct_lit: bool,
}

impl Parser {
    pub fn new(file: impl Into<String>, tokens: Vec<Token>) -> Self {
        Self {
            tokens,
            i: 0,
            file: file.into(),
            no_struct_lit: false,
        }
    }

    pub fn parse_program(&mut self) -> Result<Program, String> {
        let mut items = Vec::new();
        while !self.is(TokenKind::Eof) {
            items.push(self.parse_item()?);
        }
        Ok(Program {
            items,
            file: self.file.clone(),
        })
    }

    pub(crate) fn parse_item(&mut self) -> Result<Item, String> {
        let attrs = self.parse_attrs()?;
        let public = self.eat(TokenKind::Pub);
        if self.eat(TokenKind::ForbidNan) {
            let mut f = self.parse_fn(public, attrs)?;
            f.attrs.forbid_nan = true;
            return Ok(Item::Fn(f));
        }
        if self.is(TokenKind::Fn) {
            return Ok(Item::Fn(self.parse_fn(public, attrs)?));
        }
        if self.eat(TokenKind::Struct) {
            return Ok(Item::Struct(self.parse_struct()?));
        }
        if self.eat(TokenKind::Enum) {
            return Ok(Item::Enum(self.parse_enum()?));
        }
        if self.eat(TokenKind::Extern) {
            return Ok(Item::Extern(self.parse_extern()?));
        }
        if self.is(TokenKind::Mod) {
            return crate::parser_mod::parse_mod(self);
        }
        if self.is(TokenKind::Use) {
            return crate::parser_mod::parse_use(self);
        }
        Err(self.err("expected function, struct, enum, module, or extern block"))
    }

    fn parse_extern(&mut self) -> Result<ExternBlock, String> {
        let span = self.span();
        let abi = match self.kind() {
            TokenKind::Str(s) => {
                self.bump();
                s
            }
            _ => "C".into(),
        };
        self.expect(TokenKind::LBrace)?;
        let mut functions = Vec::new();
        while !self.is(TokenKind::RBrace) {
            functions.push(self.parse_extern_fn()?);
        }
        self.expect(TokenKind::RBrace)?;
        Ok(ExternBlock {
            abi,
            functions,
            span,
        })
    }

    fn parse_extern_fn(&mut self) -> Result<ExternFn, String> {
        let span = self.span();
        self.expect(TokenKind::Fn)?;
        let name = self.expect_ident()?;
        self.expect(TokenKind::LParen)?;
        let mut params = Vec::new();
        while !self.is(TokenKind::RParen) {
            params.push(self.parse_param()?);
            if !self.eat(TokenKind::Comma) {
                break;
            }
        }
        self.expect(TokenKind::RParen)?;
        let ret = if self.eat(TokenKind::Arrow) {
            Some(self.parse_type()?)
        } else {
            None
        };
        let mut requires = Vec::new();
        if self.eat(TokenKind::Requires) {
            requires.extend(self.parse_contract_block()?);
        }
        let _ = self.eat(TokenKind::Semi);
        Ok(ExternFn {
            name,
            params,
            ret,
            requires,
            span,
        })
    }

    fn parse_attrs(&mut self) -> Result<FnAttrs, String> {
        let mut attrs = FnAttrs::default();
        while self.eat(TokenKind::Hash) {
            self.expect(TokenKind::LBracket)?;
            let name = if self.eat(TokenKind::ForbidNan) {
                "forbid_nan".to_string()
            } else {
                self.expect_ident()?
            };
            let mut parts = Vec::new();
            if self.eat(TokenKind::LParen) {
                while !self.is(TokenKind::RParen) {
                    match self.kind() {
                        TokenKind::Ident(s) => {
                            parts.push(s);
                            self.bump();
                        }
                        TokenKind::Str(s) => {
                            parts.push(s);
                            self.bump();
                        }
                        TokenKind::Comma | TokenKind::Eq => {
                            self.bump();
                        }
                        _ => {
                            self.bump();
                        }
                    }
                }
                self.expect(TokenKind::RParen)?;
            }
            self.expect(TokenKind::RBracket)?;
            match name.as_str() {
                "forbid_nan" => attrs.forbid_nan = true,
                "total" => attrs.total = true,
                "runtime_check" => attrs.runtime_check = true,
                "specialize" => attrs.specialize = true,
                "float_mode" => attrs.float_mode = Some(parts.join(",")),
                "export" => {
                    attrs.extern_c = true;
                    attrs.export_name = parts
                        .iter()
                        .rev()
                        .find(|p| *p != "c" && *p != "name")
                        .cloned();
                }
                "callback" => attrs.callback = true,
                "gpu_kernel" => attrs.gpu_kernel = true,
                "grad" => attrs.grad = true,
                _ => {}
            }
        }
        Ok(attrs)
    }

    fn parse_fn(&mut self, public: bool, attrs: FnAttrs) -> Result<FnItem, String> {
        let span = self.span();
        self.expect(TokenKind::Fn)?;
        let name = self.expect_ident()?;
        let generics = self.parse_generics()?;
        self.expect(TokenKind::LParen)?;
        let mut params = Vec::new();
        while !self.is(TokenKind::RParen) {
            params.push(self.parse_param()?);
            if !self.eat(TokenKind::Comma) {
                break;
            }
        }
        self.expect(TokenKind::RParen)?;
        let ret = if self.eat(TokenKind::Arrow) {
            Some(self.parse_type()?)
        } else {
            None
        };
        let mut requires = Vec::new();
        let mut ensures = Vec::new();
        loop {
            if self.eat(TokenKind::Requires) {
                requires.extend(self.parse_contract_block()?);
            } else if self.eat(TokenKind::Ensures) {
                ensures.extend(self.parse_contract_block()?);
            } else {
                break;
            }
        }
        let body = self.parse_block()?;
        Ok(FnItem {
            public,
            name,
            generics,
            params,
            ret,
            requires,
            ensures,
            attrs,
            body,
            span,
        })
    }

    fn parse_contract_block(&mut self) -> Result<Vec<Expr>, String> {
        self.expect(TokenKind::LBrace)?;
        let mut exprs = Vec::new();
        while !self.is(TokenKind::RBrace) {
            exprs.push(self.parse_expr()?);
            let _ = self.eat(TokenKind::Comma) || self.eat(TokenKind::Semi);
        }
        self.expect(TokenKind::RBrace)?;
        Ok(exprs)
    }

    fn parse_generics(&mut self) -> Result<Vec<GenericParam>, String> {
        let mut out = Vec::new();
        if !self.eat(TokenKind::Lt) {
            return Ok(out);
        }
        while !self.is(TokenKind::Gt) {
            let span = self.span();
            if self.eat(TokenKind::Const) {
                let name = self.expect_ident()?;
                self.expect(TokenKind::Colon)?;
                let ty = self.parse_type()?;
                out.push(GenericParam::Const { name, ty, span });
            } else {
                let name = self.expect_ident()?;
                if self.eat(TokenKind::Colon) {
                    let _ = self.parse_type()?;
                }
                out.push(GenericParam::Type { name, span });
            }
            if !self.eat(TokenKind::Comma) {
                break;
            }
        }
        self.expect(TokenKind::Gt)?;
        Ok(out)
    }

    fn parse_param(&mut self) -> Result<Param, String> {
        let span = self.span();
        let name = self.expect_ident()?;
        self.expect(TokenKind::Colon)?;
        let ty = self.parse_type()?;
        Ok(Param { name, ty, span })
    }

    fn parse_enum(&mut self) -> Result<EnumItem, String> {
        let span = self.span();
        let name = self.expect_ident()?;
        self.expect(TokenKind::LBrace)?;
        let mut variants = Vec::new();
        while !self.is(TokenKind::RBrace) {
            variants.push(self.expect_name()?);
            let _ = self.eat(TokenKind::Comma);
        }
        self.expect(TokenKind::RBrace)?;
        Ok(EnumItem {
            name,
            variants,
            span,
        })
    }

    fn parse_struct(&mut self) -> Result<StructItem, String> {
        let span = self.span();
        let name = self.expect_ident()?;
        self.expect(TokenKind::LBrace)?;
        let mut fields = Vec::new();
        while !self.is(TokenKind::RBrace) {
            fields.push(self.parse_param()?);
            let _ = self.eat(TokenKind::Comma);
        }
        self.expect(TokenKind::RBrace)?;
        Ok(StructItem { name, fields, span })
    }

    pub(crate) fn parse_type(&mut self) -> Result<AstType, String> {
        let span = self.span();
        if self.eat(TokenKind::Amp) {
            let mutable = self.eat(TokenKind::Mut);
            let inner = self.parse_type()?;
            return Ok(AstType::Ref {
                mutable,
                inner: Box::new(inner),
                span,
            });
        }
        if self.eat(TokenKind::Star) {
            let mutable = if self.eat(TokenKind::Mut) {
                true
            } else {
                let _ = self.eat(TokenKind::Const);
                false
            };
            let inner = self.parse_type()?;
            return Ok(AstType::Ptr {
                mutable,
                inner: Box::new(inner),
                span,
            });
        }
        if self.eat(TokenKind::LBracket) {
            let elem = self.parse_type()?;
            if self.eat(TokenKind::Semi) {
                let len = self.parse_const_expr()?;
                self.expect(TokenKind::RBracket)?;
                return Ok(AstType::Array {
                    elem: Box::new(elem),
                    len,
                    span,
                });
            }
            self.expect(TokenKind::RBracket)?;
            return Ok(AstType::Slice {
                elem: Box::new(elem),
                span,
            });
        }
        if self.eat(TokenKind::LParen) {
            self.expect(TokenKind::RParen)?;
            return Ok(AstType::Unit { span });
        }
        let mut name = self.expect_ident()?;
        if self.eat(TokenKind::ColonColon) {
            let item = self.expect_name()?;
            name = format!("{name}::{item}");
        }
        let mut args = Vec::new();
        if self.eat(TokenKind::Lt) {
            while !self.is(TokenKind::Gt) {
                args.push(self.parse_type_arg()?);
                if !self.eat(TokenKind::Comma) {
                    break;
                }
            }
            self.expect(TokenKind::Gt)?;
        }
        Ok(AstType::Named { name, args, span })
    }

    fn parse_type_arg(&mut self) -> Result<TypeArg, String> {
        if self.is(TokenKind::LBracket) {
            self.bump();
            let mut dims = Vec::new();
            while !self.is(TokenKind::RBracket) {
                dims.push(self.parse_const_expr()?);
                if !self.eat(TokenKind::Comma) {
                    break;
                }
            }
            self.expect(TokenKind::RBracket)?;
            return Ok(TypeArg::Shape(dims));
        }
        if self.starts_const_expr() && !self.starts_type_name() {
            return Ok(TypeArg::Const(self.parse_const_expr()?));
        }
        Ok(TypeArg::Type(self.parse_type()?))
    }

    fn starts_type_name(&self) -> bool {
        matches!(self.kind(), TokenKind::Ident(s) if is_type_name(&s))
            || self.is(TokenKind::Amp)
            || self.is(TokenKind::Star)
            || self.is(TokenKind::LBracket)
    }

    fn starts_const_expr(&self) -> bool {
        matches!(
            self.kind(),
            TokenKind::Int(_) | TokenKind::Ident(_) | TokenKind::LParen | TokenKind::Minus
        )
    }

    pub fn parse_const_expr(&mut self) -> Result<ConstExpr, String> {
        self.parse_const_add()
    }

    fn parse_const_add(&mut self) -> Result<ConstExpr, String> {
        let mut lhs = self.parse_const_mul()?;
        loop {
            let op = if self.eat(TokenKind::Plus) {
                ConstOp::Add
            } else if self.eat(TokenKind::Minus) {
                ConstOp::Sub
            } else {
                break;
            };
            let rhs = self.parse_const_mul()?;
            lhs = ConstExpr::Binary {
                op,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_const_mul(&mut self) -> Result<ConstExpr, String> {
        let mut lhs = self.parse_const_atom()?;
        loop {
            let op = if self.eat(TokenKind::Star) {
                ConstOp::Mul
            } else if self.eat(TokenKind::Slash) {
                ConstOp::Div
            } else if self.eat(TokenKind::Percent) {
                ConstOp::Rem
            } else {
                break;
            };
            let rhs = self.parse_const_atom()?;
            lhs = ConstExpr::Binary {
                op,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }
        Ok(lhs)
    }

    fn parse_const_atom(&mut self) -> Result<ConstExpr, String> {
        if let TokenKind::Int(n) = self.kind() {
            self.bump();
            return Ok(ConstExpr::Lit(n));
        }
        if let TokenKind::Ident(name) = self.kind() {
            self.bump();
            if matches!(name.as_str(), "min" | "max" | "ceil_div") && self.eat(TokenKind::LParen) {
                let a = self.parse_const_expr()?;
                self.expect(TokenKind::Comma)?;
                let b = self.parse_const_expr()?;
                self.expect(TokenKind::RParen)?;
                return Ok(match name.as_str() {
                    "min" => ConstExpr::Min(Box::new(a), Box::new(b)),
                    "max" => ConstExpr::Max(Box::new(a), Box::new(b)),
                    _ => ConstExpr::CeilDiv(Box::new(a), Box::new(b)),
                });
            }
            return Ok(ConstExpr::Param(name));
        }
        if self.eat(TokenKind::LParen) {
            let e = self.parse_const_expr()?;
            self.expect(TokenKind::RParen)?;
            return Ok(e);
        }
        Err(self.err("expected const expression"))
    }

    pub(crate) fn parse_block(&mut self) -> Result<Block, String> {
        let span = self.span();
        self.expect(TokenKind::LBrace)?;
        let mut stmts = Vec::new();
        let mut tail = None;
        while !self.is(TokenKind::RBrace) && !self.is(TokenKind::Eof) {
            if self.is(TokenKind::Let)
                || self.is(TokenKind::While)
                || self.is(TokenKind::For)
                || self.is(TokenKind::Return)
            {
                stmts.push(self.parse_stmt()?);
                continue;
            }
            let expr = self.parse_expr()?;
            if self.eat(TokenKind::Eq) {
                let value = self.parse_expr()?;
                self.expect(TokenKind::Semi)?;
                stmts.push(Stmt::Assign {
                    target: expr.clone(),
                    value,
                    span: expr.span.clone(),
                });
            } else if self.eat(TokenKind::Semi) {
                stmts.push(Stmt::Expr(expr));
            } else if self.is(TokenKind::RBrace) {
                tail = Some(Box::new(expr));
            } else {
                stmts.push(Stmt::Expr(expr));
            }
        }
        self.expect(TokenKind::RBrace)?;
        Ok(Block { stmts, tail, span })
    }

    fn parse_stmt(&mut self) -> Result<Stmt, String> {
        let span = self.span();
        if self.is(TokenKind::Let) {
            return self.parse_let(span);
        }
        if self.is(TokenKind::While) || self.is(TokenKind::For) {
            return self.parse_loop(span);
        }
        if self.eat(TokenKind::Return) {
            let value = if self.is(TokenKind::Semi) {
                None
            } else {
                Some(self.parse_expr()?)
            };
            self.expect(TokenKind::Semi)?;
            return Ok(Stmt::Return { value, span });
        }
        Err(self.err("expected statement"))
    }

    fn parse_let(&mut self, span: Span) -> Result<Stmt, String> {
        self.expect(TokenKind::Let)?;
        let mutable = self.eat(TokenKind::Mut);
        let name = self.expect_ident()?;
        let ty = if self.eat(TokenKind::Colon) {
            Some(self.parse_type()?)
        } else {
            None
        };
        self.expect(TokenKind::Eq)?;
        let init = self.parse_expr()?;
        self.expect(TokenKind::Semi)?;
        Ok(Stmt::Let {
            mutable,
            name,
            ty,
            init,
            span,
        })
    }

    fn parse_loop(&mut self, span: Span) -> Result<Stmt, String> {
        if self.eat(TokenKind::While) {
            let cond = self.parse_expr_cond()?;
            let body = self.parse_block()?;
            return Ok(Stmt::While { cond, body, span });
        }
        self.expect(TokenKind::For)?;
        let var = self.expect_ident()?;
        self.expect(TokenKind::In)?;
        let start = self.parse_expr_cond()?;
        self.expect(TokenKind::DotDot)?;
        let end = self.parse_expr_cond()?;
        let body = self.parse_block()?;
        Ok(Stmt::For {
            var,
            start,
            end,
            body,
            span,
        })
    }

    pub(crate) fn kind(&self) -> TokenKind {
        self.tokens
            .get(self.i)
            .map(|t| t.kind.clone())
            .unwrap_or(TokenKind::Eof)
    }

    pub(crate) fn span(&self) -> Span {
        self.tokens
            .get(self.i)
            .map(|t| t.span.clone())
            .unwrap_or_else(Span::dummy)
    }

    pub(crate) fn is(&self, k: TokenKind) -> bool {
        std::mem::discriminant(&self.kind()) == std::mem::discriminant(&k)
            && match (&self.kind(), &k) {
                (TokenKind::Ident(_), TokenKind::Ident(_)) => true,
                (a, b) => a == b,
            }
    }

    pub(crate) fn eat(&mut self, k: TokenKind) -> bool {
        if self.is(k.clone()) {
            self.i += 1;
            true
        } else {
            false
        }
    }

    pub(crate) fn bump(&mut self) -> Token {
        let t = self.tokens[self.i].clone();
        self.i += 1;
        t
    }

    pub(crate) fn expect(&mut self, k: TokenKind) -> Result<(), String> {
        if self.eat(k.clone()) {
            Ok(())
        } else {
            Err(self.err(&format!("expected {k:?}, found {:?}", self.kind())))
        }
    }

    pub(crate) fn expect_ident(&mut self) -> Result<String, String> {
        match self.kind() {
            TokenKind::Ident(s) => {
                self.bump();
                Ok(s)
            }
            other => Err(self.err(&format!("expected identifier, found {other:?}"))),
        }
    }

    pub(crate) fn expect_name(&mut self) -> Result<String, String> {
        if let Some(name) = keyword_name(&self.kind()) {
            self.bump();
            return Ok(name);
        }
        self.expect_ident()
    }

    pub(crate) fn err(&self, msg: &str) -> String {
        let sp = self.span();
        format!("{}:{}:{}: {msg}", sp.file, sp.line, sp.col)
    }
}

fn keyword_name(kind: &TokenKind) -> Option<String> {
    Some(
        match kind {
            TokenKind::Fn => "fn",
            TokenKind::Pub => "pub",
            TokenKind::Let => "let",
            TokenKind::Mut => "mut",
            TokenKind::If => "if",
            TokenKind::Else => "else",
            TokenKind::While => "while",
            TokenKind::For => "for",
            TokenKind::In => "in",
            TokenKind::Return => "return",
            TokenKind::Requires => "requires",
            TokenKind::Ensures => "ensures",
            TokenKind::True => "true",
            TokenKind::False => "false",
            TokenKind::Const => "const",
            TokenKind::Struct => "struct",
            TokenKind::Enum => "enum",
            TokenKind::Match => "match",
            TokenKind::As => "as",
            TokenKind::Forall => "forall",
            TokenKind::ForbidNan => "forbid_nan",
            TokenKind::Extern => "extern",
            TokenKind::Mod => "mod",
            TokenKind::Use => "use",
            _ => return None,
        }
        .into(),
    )
}

fn is_type_name(s: &str) -> bool {
    matches!(
        s,
        "bool"
            | "i8"
            | "i16"
            | "i32"
            | "i64"
            | "isize"
            | "u8"
            | "u16"
            | "u32"
            | "u64"
            | "usize"
            | "f16"
            | "bf16"
            | "fp8_e4m3"
            | "fp8_e5m2"
            | "f32"
            | "f64"
            | "Tensor"
            | "DeviceTensor"
            | "Simd"
            | "View"
            | "ViewMut"
            | "cuda"
            | "metal"
            | "cpu"
    ) || s.chars().next().map(|c| c.is_uppercase()).unwrap_or(false)
}

pub fn parse_source(file: &str, src: &str) -> Result<Program, String> {
    let tokens = crate::lexer::Lexer::new(file, src).tokenize()?;
    Parser::new(file, tokens).parse_program()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_requires_ensures_and_forbid_nan() {
        let src = r#"
            #[forbid_nan]
            pub fn scale(x: f32, s: f32) -> f32
                requires { true }
                ensures { true }
            { x * s }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        match &p.items[0] {
            Item::Fn(f) => {
                assert!(f.attrs.forbid_nan);
                assert_eq!(f.requires.len(), 1);
                assert_eq!(f.ensures.len(), 1);
            }
            _ => panic!("expected fn"),
        }
    }

    #[test]
    fn parse_export_extern_and_float_mode() {
        let src = r#"
            #[float_mode(ftz, daz)]
            #[export(c, name = "krait_dot")]
            pub fn dot(n: i32) -> i32 { n }
            extern "C" {
                fn cblas_sdot(n: i32) -> f32
                    requires { n >= 0 };
            }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        match &p.items[0] {
            Item::Fn(f) => {
                assert_eq!(f.attrs.float_mode.as_deref(), Some("ftz,daz"));
                assert_eq!(f.attrs.export_name.as_deref(), Some("krait_dot"));
            }
            other => panic!("{other:?}"),
        }
        assert!(matches!(p.items[1], Item::Extern(_)));
    }

    #[test]
    fn parse_const_generic_tensor_shape() {
        let src = r#"
            fn matmul<const B: usize, const M: usize, const K: usize, const N: usize>(
                a: &Tensor<bf16, [B, M, K]>,
                b: &Tensor<bf16, [B, K, N]>,
            ) -> Tensor<f32, [B, M, N]> { a }
        "#;
        let p = parse_source("t.kr", src).unwrap();
        match &p.items[0] {
            Item::Fn(f) => {
                assert_eq!(f.generics.len(), 4);
                assert_eq!(f.params.len(), 2);
            }
            _ => panic!("expected fn"),
        }
    }

    #[test]
    fn parse_const_arithmetic_in_array_len() {
        let src = "fn f<const N: usize>(xs: &[i32; N + 1]) -> i32 { 0 }";
        parse_source("t.kr", src).unwrap();
    }

    #[test]
    fn parse_fails_on_missing_brace() {
        let src = "fn f() { ";
        assert!(parse_source("t.kr", src).is_err());
    }

    #[test]
    fn parse_enum_match_and_str() {
        let src = r#"
            enum Kind { Fn, Ident, Eof }
            fn tag(k: Kind) -> i32 {
                match k {
                    Kind::Fn => 1,
                    Kind::Ident => 2,
                    Kind::Eof => 0,
                }
            }
            fn greet() -> str { "krait" }
            fn pick(k: Kind) -> i32 {
                match k {
                    Kind::Fn => 1,
                    _ => 0,
                }
            }
        "#;
        let p = parse_source("t.kr", src).expect("parse enum/match/str");
        assert!(matches!(p.items[0], Item::Enum(_)));
    }
}
