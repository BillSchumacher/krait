use crate::lexer::TokenKind;
use crate::parser::Parser;
use krait_domain::ast::*;

pub fn parse_mod(p: &mut Parser) -> Result<Item, String> {
    let span = p.span();
    p.expect(TokenKind::Mod)?;
    let name = p.expect_ident()?;
    if p.eat(TokenKind::Semi) {
        return Ok(Item::Mod(ModItem {
            name,
            body: None,
            span,
        }));
    }
    p.expect(TokenKind::LBrace)?;
    let mut body = Vec::new();
    while !p.is(TokenKind::RBrace) {
        body.push(p.parse_item()?);
    }
    p.expect(TokenKind::RBrace)?;
    Ok(Item::Mod(ModItem {
        name,
        body: Some(body),
        span,
    }))
}

pub fn parse_use(p: &mut Parser) -> Result<Item, String> {
    let span = p.span();
    p.expect(TokenKind::Use)?;
    let module = p.expect_ident()?;
    p.expect(TokenKind::ColonColon)?;
    let item = p.expect_name()?;
    p.expect(TokenKind::Semi)?;
    Ok(Item::Use(UseItem {
        module,
        item,
        span,
    }))
}
