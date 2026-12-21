use crate::lexer::TokenKind;
use crate::parser::Parser;
use krait_domain::ast::*;
use krait_domain::Span;

impl Parser {
    pub(crate) fn parse_expr(&mut self) -> Result<Expr, String> {
        self.parse_or()
    }

    pub(crate) fn parse_expr_cond(&mut self) -> Result<Expr, String> {
        let prev = self.no_struct_lit;
        self.no_struct_lit = true;
        let expr = self.parse_expr();
        self.no_struct_lit = prev;
        expr
    }

    fn parse_or(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_and()?;
        while self.eat(TokenKind::OrOr) {
            let rhs = self.parse_and()?;
            lhs = bin(BinOp::Or, lhs, rhs);
        }
        Ok(lhs)
    }

    fn parse_and(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_cmp()?;
        while self.eat(TokenKind::AndAnd) {
            let rhs = self.parse_cmp()?;
            lhs = bin(BinOp::And, lhs, rhs);
        }
        Ok(lhs)
    }

    fn parse_cmp(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_add()?;
        loop {
            let op = if self.eat(TokenKind::EqEq) {
                BinOp::Eq
            } else if self.eat(TokenKind::Ne) {
                BinOp::Ne
            } else if self.eat(TokenKind::Lt) {
                BinOp::Lt
            } else if self.eat(TokenKind::Le) {
                BinOp::Le
            } else if self.eat(TokenKind::Gt) {
                BinOp::Gt
            } else if self.eat(TokenKind::Ge) {
                BinOp::Ge
            } else {
                break;
            };
            let rhs = self.parse_add()?;
            lhs = bin(op, lhs, rhs);
        }
        Ok(lhs)
    }

    fn parse_add(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_mul()?;
        loop {
            let op = if self.eat(TokenKind::Plus) {
                BinOp::Add
            } else if self.eat(TokenKind::Minus) {
                BinOp::Sub
            } else {
                break;
            };
            let rhs = self.parse_mul()?;
            lhs = bin(op, lhs, rhs);
        }
        Ok(lhs)
    }

    fn parse_mul(&mut self) -> Result<Expr, String> {
        let mut lhs = self.parse_unary()?;
        loop {
            let op = if self.eat(TokenKind::Star) {
                BinOp::Mul
            } else if self.eat(TokenKind::Slash) {
                BinOp::Div
            } else if self.eat(TokenKind::Percent) {
                BinOp::Rem
            } else {
                break;
            };
            let rhs = self.parse_unary()?;
            lhs = bin(op, lhs, rhs);
        }
        Ok(lhs)
    }

    fn parse_unary(&mut self) -> Result<Expr, String> {
        let span = self.span();
        if self.eat(TokenKind::Minus) {
            let expr = self.parse_unary()?;
            return Ok(Expr {
                kind: ExprKind::Unary {
                    op: UnOp::Neg,
                    expr: Box::new(expr),
                },
                span,
            });
        }
        if self.eat(TokenKind::Bang) {
            let expr = self.parse_unary()?;
            return Ok(Expr {
                kind: ExprKind::Unary {
                    op: UnOp::Not,
                    expr: Box::new(expr),
                },
                span,
            });
        }
        if self.eat(TokenKind::Amp) {
            let mutable = self.eat(TokenKind::Mut);
            let expr = self.parse_unary()?;
            return Ok(Expr {
                kind: ExprKind::Ref {
                    mutable,
                    expr: Box::new(expr),
                },
                span,
            });
        }
        if self.eat(TokenKind::Forall) {
            return self.parse_forall(span);
        }
        self.parse_postfix()
    }

    fn parse_forall(&mut self, span: Span) -> Result<Expr, String> {
        let mut vars = Vec::new();
        loop {
            let name = self.expect_ident()?;
            self.expect(TokenKind::In)?;
            let start = self.parse_add()?;
            self.expect(TokenKind::DotDot)?;
            let end = self.parse_add()?;
            vars.push((name, start, end));
            if !self.eat(TokenKind::Comma) {
                break;
            }
        }
        self.expect(TokenKind::LBrace)?;
        let body = self.parse_expr()?;
        self.expect(TokenKind::RBrace)?;
        Ok(Expr {
            kind: ExprKind::Forall {
                vars,
                body: Box::new(body),
            },
            span,
        })
    }

    fn parse_postfix(&mut self) -> Result<Expr, String> {
        let mut expr = self.parse_primary()?;
        loop {
            let span = expr.span.clone();
            if self.eat(TokenKind::LParen) {
                let mut args = Vec::new();
                while !self.is(TokenKind::RParen) {
                    args.push(self.parse_expr()?);
                    if !self.eat(TokenKind::Comma) {
                        break;
                    }
                }
                self.expect(TokenKind::RParen)?;
                expr = Expr {
                    kind: ExprKind::Call {
                        callee: Box::new(expr),
                        args,
                    },
                    span,
                };
            } else if self.eat(TokenKind::LBracket) {
                let mut indices = Vec::new();
                while !self.is(TokenKind::RBracket) {
                    indices.push(self.parse_expr()?);
                    if !self.eat(TokenKind::Comma) {
                        break;
                    }
                }
                self.expect(TokenKind::RBracket)?;
                expr = Expr {
                    kind: ExprKind::Index {
                        base: Box::new(expr),
                        indices,
                    },
                    span,
                };
            } else if self.eat(TokenKind::Dot) {
                expr = self.parse_dot(expr, span)?;
            } else if self.eat(TokenKind::As) {
                let ty = self.parse_type()?;
                expr = Expr {
                    kind: ExprKind::Cast {
                        expr: Box::new(expr),
                        ty,
                    },
                    span,
                };
            } else {
                break;
            }
        }
        Ok(expr)
    }

    fn parse_dot(&mut self, recv: Expr, span: Span) -> Result<Expr, String> {
        let name = self.expect_ident()?;
        let mut type_args = Vec::new();
        if self.eat(TokenKind::ColonColon) {
            self.expect(TokenKind::Lt)?;
            while !self.is(TokenKind::Gt) {
                type_args.push(self.parse_type()?);
                if !self.eat(TokenKind::Comma) {
                    break;
                }
            }
            self.expect(TokenKind::Gt)?;
        }
        if self.eat(TokenKind::LParen) {
            let mut args = Vec::new();
            while !self.is(TokenKind::RParen) {
                args.push(self.parse_expr()?);
                if !self.eat(TokenKind::Comma) {
                    break;
                }
            }
            self.expect(TokenKind::RParen)?;
            return Ok(Expr {
                kind: ExprKind::Method {
                    recv: Box::new(recv),
                    name,
                    type_args,
                    args,
                },
                span,
            });
        }
        Ok(Expr {
            kind: ExprKind::Field {
                base: Box::new(recv),
                name,
            },
            span,
        })
    }

    fn parse_primary(&mut self) -> Result<Expr, String> {
        let span = self.span();
        match self.kind() {
            TokenKind::Int(n) => {
                self.bump();
                Ok(Expr {
                    kind: ExprKind::Int(n),
                    span,
                })
            }
            TokenKind::Float(s) => {
                self.bump();
                Ok(Expr {
                    kind: ExprKind::Float(s),
                    span,
                })
            }
            TokenKind::True => {
                self.bump();
                Ok(Expr {
                    kind: ExprKind::Bool(true),
                    span,
                })
            }
            TokenKind::False => {
                self.bump();
                Ok(Expr {
                    kind: ExprKind::Bool(false),
                    span,
                })
            }
            TokenKind::Str(s) => {
                self.bump();
                Ok(Expr {
                    kind: ExprKind::Str(s),
                    span,
                })
            }
            TokenKind::Ident(name) => self.parse_ident_expr(name, span),
            TokenKind::Match => self.parse_match(span),
            TokenKind::If => self.parse_if(),
            TokenKind::LBrace => {
                let block = self.parse_block()?;
                Ok(Expr {
                    kind: ExprKind::Block(block),
                    span,
                })
            }
            TokenKind::LParen => {
                self.bump();
                let e = self.parse_expr()?;
                self.expect(TokenKind::RParen)?;
                Ok(e)
            }
            TokenKind::LBracket => {
                self.bump();
                let mut elems = Vec::new();
                while !self.is(TokenKind::RBracket) {
                    elems.push(self.parse_expr()?);
                    if !self.eat(TokenKind::Comma) {
                        break;
                    }
                }
                self.expect(TokenKind::RBracket)?;
                Ok(Expr {
                    kind: ExprKind::Array(elems),
                    span,
                })
            }
            _ => Err(self.err("expected expression")),
        }
    }

    fn parse_match(&mut self, span: Span) -> Result<Expr, String> {
        self.expect(TokenKind::Match)?;
        let scrutinee = self.parse_expr_cond()?;
        self.expect(TokenKind::LBrace)?;
        let mut arms = Vec::new();
        while !self.is(TokenKind::RBrace) {
            arms.push(self.parse_match_arm()?);
            let _ = self.eat(TokenKind::Comma);
        }
        self.expect(TokenKind::RBrace)?;
        Ok(Expr {
            kind: ExprKind::Match {
                scrutinee: Box::new(scrutinee),
                arms,
            },
            span,
        })
    }

    fn parse_match_arm(&mut self) -> Result<MatchArm, String> {
        let span = self.span();
        let (enum_name, variant, wildcard) = if matches!(self.kind(), TokenKind::Ident(s) if s == "_")
        {
            self.bump();
            (None, None, true)
        } else {
            let name = self.expect_ident()?;
            self.expect(TokenKind::ColonColon)?;
            let variant = self.expect_name()?;
            (Some(name), Some(variant), false)
        };
        self.expect(TokenKind::FatArrow)?;
        let body = self.parse_expr()?;
        Ok(MatchArm {
            enum_name,
            variant,
            wildcard,
            body,
            span,
        })
    }

    fn parse_if(&mut self) -> Result<Expr, String> {
        let span = self.span();
        self.expect(TokenKind::If)?;
        let cond = self.parse_expr_cond()?;
        let then_b = self.parse_block()?;
        let else_b = if self.eat(TokenKind::Else) {
            if self.is(TokenKind::If) {
                let e = self.parse_if()?;
                Some(Block {
                    stmts: vec![],
                    tail: Some(Box::new(e)),
                    span: span.clone(),
                })
            } else {
                Some(self.parse_block()?)
            }
        } else {
            None
        };
        Ok(Expr {
            kind: ExprKind::If {
                cond: Box::new(cond),
                then_b,
                else_b,
            },
            span,
        })
    }
}

impl Parser {
    fn parse_ident_expr(&mut self, name: String, span: Span) -> Result<Expr, String> {
        self.bump();
        if self.eat(TokenKind::ColonColon) {
            let item = self.expect_name()?;
            if name.chars().next().map(|c| c.is_uppercase()).unwrap_or(false) {
                return Ok(Expr {
                    kind: ExprKind::EnumLit {
                        name,
                        variant: item,
                    },
                    span,
                });
            }
            let qual = format!("{name}::{item}");
            if !self.no_struct_lit
                && self.is(TokenKind::LBrace)
                && item.chars().next().map(|c| c.is_uppercase()).unwrap_or(false)
            {
                return self.parse_struct_lit(qual, span);
            }
            return Ok(Expr {
                kind: ExprKind::Ident(qual),
                span,
            });
        }
        if !self.no_struct_lit
            && self.is(TokenKind::LBrace)
            && name.chars().next().map(|c| c.is_uppercase()).unwrap_or(false)
        {
            return self.parse_struct_lit(name, span);
        }
        Ok(Expr {
            kind: ExprKind::Ident(name),
            span,
        })
    }

    fn parse_struct_lit(&mut self, name: String, span: Span) -> Result<Expr, String> {
        self.expect(TokenKind::LBrace)?;
        let mut fields = Vec::new();
        while !self.is(TokenKind::RBrace) {
            let fname = self.expect_ident()?;
            self.expect(TokenKind::Colon)?;
            let value = self.parse_expr()?;
            fields.push((fname, value));
            if !self.eat(TokenKind::Comma) {
                break;
            }
        }
        self.expect(TokenKind::RBrace)?;
        Ok(Expr {
            kind: ExprKind::StructLit { name, fields },
            span,
        })
    }
}

fn bin(op: BinOp, lhs: Expr, rhs: Expr) -> Expr {
    let span = lhs.span.clone();
    Expr {
        kind: ExprKind::Binary {
            op,
            lhs: Box::new(lhs),
            rhs: Box::new(rhs),
        },
        span,
    }
}
