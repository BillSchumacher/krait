use krait_domain::Span;

#[derive(Clone, Debug, PartialEq)]
pub enum TokenKind {
    Ident(String),
    Int(i128),
    Float(String),
    Str(String),
    Fn,
    Pub,
    Let,
    Mut,
    If,
    Else,
    While,
    For,
    In,
    Return,
    Requires,
    Ensures,
    True,
    False,
    Const,
    Struct,
    Enum,
    Match,
    As,
    Forall,
    ForbidNan,
    Extern,
    Mod,
    Use,
    Plus,
    Minus,
    Star,
    Slash,
    Percent,
    Eq,
    EqEq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    Amp,
    AndAnd,
    OrOr,
    Bang,
    LParen,
    RParen,
    LBrace,
    RBrace,
    LBracket,
    RBracket,
    Comma,
    Semi,
    Colon,
    ColonColon,
    Arrow,
    FatArrow,
    Dot,
    DotDot,
    Hash,
    Eof,
}

#[derive(Clone, Debug)]
pub struct Token {
    pub kind: TokenKind,
    pub span: Span,
}

pub struct Lexer {
    file: String,
    chars: Vec<char>,
    i: usize,
    line: u32,
    col: u32,
}

impl Lexer {
    pub fn new(file: impl Into<String>, src: &str) -> Self {
        Self {
            file: file.into(),
            chars: src.chars().collect(),
            i: 0,
            line: 1,
            col: 1,
        }
    }

    pub fn tokenize(mut self) -> Result<Vec<Token>, String> {
        let mut out = Vec::new();
        loop {
            let tok = self.next_token()?;
            let eof = tok.kind == TokenKind::Eof;
            out.push(tok);
            if eof {
                break;
            }
        }
        Ok(out)
    }

    fn next_token(&mut self) -> Result<Token, String> {
        self.skip_ws_and_comments();
        let start = self.byte_pos();
        let line = self.line;
        let col = self.col;
        let Some(c) = self.peek() else {
            return Ok(Token {
                kind: TokenKind::Eof,
                span: Span::new(&self.file, line, col, start, start),
            });
        };
        let kind = if c.is_ascii_alphabetic() || c == '_' {
            self.lex_ident_or_kw()
        } else if c.is_ascii_digit() {
            self.lex_number()?
        } else if c == '"' {
            self.lex_string()?
        } else {
            self.lex_punct()?
        };
        Ok(Token {
            kind,
            span: Span::new(&self.file, line, col, start, self.byte_pos()),
        })
    }

    fn lex_ident_or_kw(&mut self) -> TokenKind {
        let mut s = String::new();
        while let Some(c) = self.peek() {
            if c.is_ascii_alphanumeric() || c == '_' {
                s.push(c);
                self.bump();
            } else {
                break;
            }
        }
        match s.as_str() {
            "fn" => TokenKind::Fn,
            "pub" => TokenKind::Pub,
            "let" => TokenKind::Let,
            "mut" => TokenKind::Mut,
            "if" => TokenKind::If,
            "else" => TokenKind::Else,
            "while" => TokenKind::While,
            "for" => TokenKind::For,
            "in" => TokenKind::In,
            "return" => TokenKind::Return,
            "requires" => TokenKind::Requires,
            "ensures" => TokenKind::Ensures,
            "true" => TokenKind::True,
            "false" => TokenKind::False,
            "const" => TokenKind::Const,
            "struct" => TokenKind::Struct,
            "enum" => TokenKind::Enum,
            "match" => TokenKind::Match,
            "as" => TokenKind::As,
            "forall" => TokenKind::Forall,
            "forbid_nan" => TokenKind::ForbidNan,
            "extern" => TokenKind::Extern,
            "mod" => TokenKind::Mod,
            "use" => TokenKind::Use,
            _ => TokenKind::Ident(s),
        }
    }

    fn lex_number(&mut self) -> Result<TokenKind, String> {
        let mut s = String::new();
        while let Some(c) = self.peek() {
            if c.is_ascii_digit() {
                s.push(c);
                self.bump();
            } else {
                break;
            }
        }
        if self.peek() == Some('.') && self.peek2().map(|c| c.is_ascii_digit()).unwrap_or(false) {
            s.push('.');
            self.bump();
            while let Some(c) = self.peek() {
                if c.is_ascii_digit() {
                    s.push(c);
                    self.bump();
                } else {
                    break;
                }
            }
            self.eat_float_suffix(&mut s);
            return Ok(TokenKind::Float(s));
        }
        let n: i128 = s.parse().map_err(|_| format!("invalid integer {s}"))?;
        Ok(TokenKind::Int(n))
    }

    fn eat_float_suffix(&mut self, s: &mut String) {
        if let Some(c) = self.peek() {
            if c.is_ascii_alphabetic() {
                while let Some(ch) = self.peek() {
                    if ch.is_ascii_alphanumeric() || ch == '_' {
                        s.push(ch);
                        self.bump();
                    } else {
                        break;
                    }
                }
            }
        }
    }

    fn lex_string(&mut self) -> Result<TokenKind, String> {
        self.bump();
        let mut s = String::new();
        while let Some(c) = self.peek() {
            self.bump();
            if c == '"' {
                return Ok(TokenKind::Str(s));
            }
            if c == '\\' {
                if let Some(n) = self.bump() {
                    s.push(n);
                }
            } else {
                s.push(c);
            }
        }
        Err("unterminated string literal".into())
    }

    fn lex_punct(&mut self) -> Result<TokenKind, String> {
        let c = self.bump().unwrap();
        Ok(match c {
            '+' => TokenKind::Plus,
            '-' => {
                if self.peek() == Some('>') {
                    self.bump();
                    TokenKind::Arrow
                } else {
                    TokenKind::Minus
                }
            }
            '*' => TokenKind::Star,
            '/' => TokenKind::Slash,
            '%' => TokenKind::Percent,
            '=' => {
                if self.peek() == Some('=') {
                    self.bump();
                    TokenKind::EqEq
                } else if self.peek() == Some('>') {
                    self.bump();
                    TokenKind::FatArrow
                } else {
                    TokenKind::Eq
                }
            }
            '!' => {
                if self.peek() == Some('=') {
                    self.bump();
                    TokenKind::Ne
                } else {
                    TokenKind::Bang
                }
            }
            '<' => {
                if self.peek() == Some('=') {
                    self.bump();
                    TokenKind::Le
                } else {
                    TokenKind::Lt
                }
            }
            '>' => {
                if self.peek() == Some('=') {
                    self.bump();
                    TokenKind::Ge
                } else {
                    TokenKind::Gt
                }
            }
            '&' => {
                if self.peek() == Some('&') {
                    self.bump();
                    TokenKind::AndAnd
                } else {
                    TokenKind::Amp
                }
            }
            '|' => {
                if self.peek() == Some('|') {
                    self.bump();
                    TokenKind::OrOr
                } else {
                    return Err("unexpected `|`".into());
                }
            }
            '(' => TokenKind::LParen,
            ')' => TokenKind::RParen,
            '{' => TokenKind::LBrace,
            '}' => TokenKind::RBrace,
            '[' => TokenKind::LBracket,
            ']' => TokenKind::RBracket,
            ',' => TokenKind::Comma,
            ';' => TokenKind::Semi,
            ':' => {
                if self.peek() == Some(':') {
                    self.bump();
                    TokenKind::ColonColon
                } else {
                    TokenKind::Colon
                }
            }
            '.' => {
                if self.peek() == Some('.') {
                    self.bump();
                    TokenKind::DotDot
                } else {
                    TokenKind::Dot
                }
            }
            '#' => TokenKind::Hash,
            other => return Err(format!("unexpected character `{other}`")),
        })
    }

    fn skip_ws_and_comments(&mut self) {
        loop {
            while matches!(self.peek(), Some(c) if c.is_whitespace()) {
                self.bump();
            }
            if self.peek() == Some('/') && self.peek2() == Some('/') {
                while let Some(c) = self.peek() {
                    self.bump();
                    if c == '\n' {
                        break;
                    }
                }
                continue;
            }
            break;
        }
    }

    fn peek(&self) -> Option<char> {
        self.chars.get(self.i).copied()
    }

    fn peek2(&self) -> Option<char> {
        self.chars.get(self.i + 1).copied()
    }

    fn bump(&mut self) -> Option<char> {
        let c = self.peek()?;
        self.i += 1;
        if c == '\n' {
            self.line += 1;
            self.col = 1;
        } else {
            self.col += 1;
        }
        Some(c)
    }

    fn byte_pos(&self) -> usize {
        self.chars[..self.i].iter().map(|c| c.len_utf8()).sum()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lex_fn_requires_forbid_nan_attr() {
        let src = "#[forbid_nan]\npub fn scale(x: f32) -> f32 requires { true } { x }";
        let toks = Lexer::new("t.kr", src).tokenize().unwrap();
        assert!(toks.iter().any(|t| t.kind == TokenKind::Hash));
        assert!(toks.iter().any(|t| t.kind == TokenKind::ForbidNan));
        assert!(toks.iter().any(|t| t.kind == TokenKind::Requires));
        assert!(toks
            .iter()
            .any(|t| matches!(&t.kind, TokenKind::Ident(s) if s == "f32")));
    }

    #[test]
    fn lex_float_and_range() {
        let toks = Lexer::new("t.kr", "1.5 0..N").tokenize().unwrap();
        assert!(matches!(toks[0].kind, TokenKind::Float(_)));
        assert_eq!(toks[2].kind, TokenKind::DotDot);
    }

    #[test]
    fn lex_rejects_unknown_char() {
        assert!(Lexer::new("t.kr", "@").tokenize().is_err());
    }

    #[test]
    fn lex_fat_arrow_and_enum_match_keywords() {
        let toks = Lexer::new("t.kr", "enum Kind { A } match k { Kind::A => 1 }")
            .tokenize()
            .unwrap();
        assert!(toks.iter().any(|t| t.kind == TokenKind::Enum));
        assert!(toks.iter().any(|t| t.kind == TokenKind::Match));
        assert!(toks.iter().any(|t| t.kind == TokenKind::FatArrow));
        assert!(toks.iter().any(|t| t.kind == TokenKind::ColonColon));
    }
}
