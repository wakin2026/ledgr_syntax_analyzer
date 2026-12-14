"""
LEDGR Expression Parser

Plugs into the statement parser through ExpressionMixin.expression().  It reads an
expression from the token list, builds an expression tree, and reports syntax errors with
the line and column of the problem.

PRODUCTION RULES  (loosest operator first, so precedence and associativity come from the
grammar itself and the grammar is not ambiguous)

   <Expr>       ::= <OrExpr>
   <OrExpr>     ::= <OrExpr> or <AndExpr>       | <AndExpr>
   <AndExpr>    ::= <AndExpr> and <NotExpr>     | <NotExpr>
   <NotExpr>    ::= not <NotExpr>               | <EqExpr>
   <EqExpr>     ::= <EqExpr> <EqOp> <RelExpr>   | <RelExpr>
   <RelExpr>    ::= <RelExpr> <RelOp> <AddExpr> | <AddExpr>
   <AddExpr>    ::= <AddExpr> <AddOp> <MulExpr> | <MulExpr>
   <MulExpr>    ::= <MulExpr> <MulOp> <UnaryExpr> | <UnaryExpr>
   <UnaryExpr>  ::= - <UnaryExpr>               | <PowExpr>
   <PowExpr>    ::= <Primary> ^ <UnaryExpr>     | <Primary>
   <Primary>    ::= IDENTIFIER | COUNT_LITERAL | MONEY_LITERAL | RATE_LITERAL
                  | DATE_LITERAL | TEXT_LITERAL | ( <Expr> )
   <EqOp>  ::= == | !=          <RelOp> ::= < | <= | > | >=
   <AddOp> ::= + | -            <MulOp> ::= * | /

Precedence, highest to lowest:  ^   unary -   * /   + -   < <= > >=   == !=   not   and   or
Associativity: ^ is right-to-left, unary - and not are right-to-left, everything else is
left-to-right.  The parser below uses a loop for each left-recursive rule, which builds the
same tree.
"""

from ledgr_lexer import (T_KEYWORD, T_RESERVED, T_NOISE, T_IDENT, T_INT, T_DEC, T_RATE, T_DATE,
                         T_TEXT, T_ARITH, T_REL, T_ASSIGN, T_LPAR, T_RPAR, T_SEMI, T_RBR, T_LBR)

LITERAL_TYPES = {T_INT: "count", T_DEC: "money", T_RATE: "rate", T_DATE: "date", T_TEXT: "text"}
OPERAND_START = {T_IDENT, T_INT, T_DEC, T_RATE, T_DATE, T_TEXT, T_LPAR}


class ExpressionMixin:
    """Mixed into Parser.  Needs: self.toks, self.pos, self.tok, self.next(), self.node(),
    self.found(), self.fail(message), self.fail_at(token, message) and
    self.fail_after(token, message)."""

    # -- entry point -------------------------------------------------------
    def expression(self):
        first, start = self.pos, self.tok
        tree = self._or()
        self._check_expression_end()
        text = " ".join(t.lexeme for t in self.toks[first:self.pos])
        return self.node("Expr", start, text=text, tree=tree)

    # -- helpers -----------------------------------------------------------
    def _is_word(self, word):
        return self.tok.type == T_RESERVED and self.tok.lexeme == word

    def _is_op(self, ttype, lexemes):
        return self.tok.type == ttype and self.tok.lexeme in lexemes

    def _binary(self, op, left, right):
        return self.node("BinaryOp", op, op=op.lexeme, left=left, right=right)

    # -- one method per precedence level ----------------------------------
    def _or(self):
        left = self._and()
        while self._is_word("or"):
            op = self.next()
            left = self._binary(op, left, self._and())
        return left

    def _and(self):
        left = self._not()
        while self._is_word("and"):
            op = self.next()
            left = self._binary(op, left, self._not())
        return left

    def _not(self):
        if self._is_word("not"):
            op = self.next()
            return self.node("UnaryOp", op, op="not", operand=self._not())
        return self._equality()

    def _equality(self):
        left = self._relational()
        while self._is_op(T_REL, ("==", "!=")):
            op = self.next()
            left = self._binary(op, left, self._relational())
        return left

    def _relational(self):
        left = self._additive()
        while self._is_op(T_REL, ("<", "<=", ">", ">=")):
            op = self.next()
            left = self._binary(op, left, self._additive())
        return left

    def _additive(self):
        left = self._multiplicative()
        while self._is_op(T_ARITH, ("+", "-")):
            op = self.next()
            left = self._binary(op, left, self._multiplicative())
        return left

    def _multiplicative(self):
        left = self._unary()
        while self._is_op(T_ARITH, ("*", "/")):
            op = self.next()
            left = self._binary(op, left, self._unary())
        return left

    def _unary(self):
        if self._is_op(T_ARITH, ("-",)):
            op = self.next()
            return self.node("UnaryOp", op, op="-", operand=self._unary())
        return self._power()

    def _power(self):
        base = self._primary()
        if self._is_op(T_ARITH, ("^",)):
            op = self.next()
            return self._binary(op, base, self._unary())      # right-to-left
        return base

    def _primary(self):
        t = self.tok
        if t.type == T_IDENT:
            self.next()
            return self.node("Name", t, name=t.lexeme)
        if t.type in LITERAL_TYPES:
            self.next()
            return self.node("Literal", t, type=LITERAL_TYPES[t.type], value=t.lexeme)
        if t.type == T_LPAR:
            open_paren = self.next()
            if self.tok.type == T_RPAR:
                self.fail_at(open_paren, "empty parentheses: expected an expression between '(' and ')'")
            inner = self._or()
            if self.tok.type != T_RPAR:
                self.fail_at(open_paren, "missing ')' to close this '(' (found %s instead)" % self.found())
            self.next()
            return self.node("Group", open_paren, expr=inner)
        self._operand_error()

    # -- error messages ----------------------------------------------------
    def _operand_error(self):
        """A value was expected here but something else was found."""
        t = self.tok
        prev = self.toks[self.pos - 1] if self.pos else None
        if prev is not None and (t.type == "EOF" or t.line > prev.line):
            # Nothing follows on this line: point at the gap, not at the next line.
            self.fail_after(prev, "missing value after '%s' (nothing follows it on line %d)"
                            % (prev.lexeme, prev.line))
        after_operator = prev is not None and (
            prev.type in (T_ARITH, T_REL, T_LPAR)
            or (prev.type == T_RESERVED and prev.lexeme in ("and", "or", "not")))
        if t.type == T_RESERVED and t.lexeme == "not" and after_operator:
            self.fail("'not' cannot follow '%s' directly; put it in parentheses, e.g. (not ...)" % prev.lexeme)
        if t.type == T_ASSIGN:
            self.fail("unexpected '='; '=' assigns a value, so it cannot be used in an expression "
                      "(use '==' to compare)")
        if t.type == T_ARITH and t.lexeme == "+" and after_operator is False:
            self.fail("'+' cannot be used as a sign; only '-' can be placed before a value")
        if not after_operator and (t.type in (T_ARITH, T_REL) or (t.type == T_RESERVED and t.lexeme in ("and", "or"))):
            self.fail("'%s' needs a value on its left side" % t.lexeme)
        if not after_operator and t.type == T_RPAR:
            self.fail("unexpected ')' with no matching '('")
        if after_operator:
            msg = "expected a value after '%s' but found %s" % (prev.lexeme, self.found())
        elif prev is not None:
            msg = "expected an expression after '%s' but found %s" % (prev.lexeme, self.found())
        else:
            msg = "expected an expression but found %s" % self.found()
        if t.type in (T_KEYWORD, T_RESERVED, T_NOISE):
            msg += " (keywords cannot be used as values)"
        self.fail(msg)

    def _check_expression_end(self):
        """The expression is complete.  Look at what follows for common mistakes."""
        t = self.tok
        prev = self.toks[self.pos - 1]
        if t.type == T_ASSIGN:
            self.fail("'=' cannot be used inside an expression; use '==' to compare two values")
        if t.type == T_RPAR:
            self.fail("unexpected ')' with no matching '('")
        if t.type == T_RESERVED and t.lexeme == "not":
            self.fail("'not' cannot follow a value; did you mean 'and' or 'or'?")
        starts_new_statement = (t.type == T_IDENT and self.pos + 1 < len(self.toks)
                                and self.toks[self.pos + 1].type == T_ASSIGN)
        if t.type in OPERAND_START and t.line == prev.line and not starts_new_statement:
            self.fail("missing operator between '%s' and '%s'" % (prev.lexeme, t.lexeme))


