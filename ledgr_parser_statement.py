
from dataclasses import dataclass, field

from ledgr_lexer import (tokenize, Token, T_KEYWORD, T_RESERVED, T_NOISE, T_IDENT, T_INT, T_DEC,
                         T_RATE, T_DATE, T_TEXT, T_ARITH, T_REL, T_ASSIGN, T_SEMI, T_COLON,
                         T_LBR, T_RBR, T_LPAR, T_RPAR, T_ERROR)

from ledgr_expression import ExpressionMixin

EOF = "EOF"
DATA_TYPES = {"money", "text", "date", "count"}
ACCOUNT_TYPES = {"asset", "liability", "equity", "income", "expense"}
# What a statement is called in a "missing ';' after ..." message.            # [#3]
STATEMENT_LABELS = {                                                          # [#3]
    "VarDecl": "declaration", "AccountDecl": "declaration", "CurrencyDecl": "declaration",
    "PeriodDecl": "declaration", "Assign": "assignment", "Show": "show statement",
    "Read": "read statement", "Approve": "approve statement", "Reverse": "reverse statement",
    "Lock": "lock statement", "Maker": "maker line", "Evidence": "evidence line",
    "Debit": "debit line", "Credit": "credit line", "Vat": "vat line",
}


@dataclass
class Node:
    kind: str
    line: int
    col: int
    data: dict = field(default_factory=dict)


class ParseError(Exception):
    def __init__(self, message, tok):
        super().__init__(message)
        self.info = {"line": tok.line, "col": tok.col, "message": message}


class Parser(ExpressionMixin):
    def __init__(self, tokens):
        # Lexical errors are already reported by the lexer, so skip ERROR tokens here.
        self.toks = [t for t in tokens if t.type != T_ERROR]
        last = self.toks[-1] if self.toks else None
        line, col = (last.line, last.col + len(last.lexeme)) if last else (1, 1)
        self.toks.append(Token(EOF, "", line, col))
        self.pos = 0
        self.errors = []

    # -- token helpers -----------------------------------------------------
    @property
    def tok(self):
        return self.toks[self.pos]

    def next(self):
        t = self.tok
        if t.type != EOF:
            self.pos += 1
        return t

    def word(self):
        """Keyword text without the p. prefix (None for non-word tokens)."""
        t = self.tok
        if t.type in (T_KEYWORD, T_RESERVED, T_NOISE):
            return t.lexeme[2:] if t.localized else t.lexeme
        return None

    def is_kw(self, name):
        return self.tok.type == T_KEYWORD and self.word() == name

    def found(self):
        return "end of file" if self.tok.type == EOF else "'%s'" % self.tok.lexeme

    def fail(self, message):
        raise ParseError(message, self.tok)

    def expect(self, ttype, what):
        if self.tok.type != ttype:
            self.fail("expected %s but found %s" % (what, self.found()))
        return self.next()

    def expect_kw(self, name):
        if not self.is_kw(name):
            self.fail("expected '%s' but found %s" % (name, self.found()))
        return self.next()

    def fail_at(self, tok, message):                                           # [#3]
        """Raise an error located at a specific token (not just the current one)."""
        raise ParseError(message, tok)

    def end_statement(self, kind):                                             # [#3]
        """Consume the ';' that ends a statement, or report exactly what is missing.

        When the ';' is simply forgotten (the next token starts a new statement, closes a
        block, or is on a later line) the error points to the END of the statement, which is
        where the ';' belongs, and parsing carries on as if it had been written.
        """
        if self.tok.type == T_SEMI:
            self.next()
            return
        what = STATEMENT_LABELS.get(kind, "statement")
        prev, t = self.toks[self.pos - 1], self.tok
        new_statement = (
            t.type in (EOF, T_RBR) or t.type == T_KEYWORD or t.line > prev.line
            or (t.type == T_RESERVED and t.lexeme in DATA_TYPES)
            or (t.type == T_IDENT and self.toks[self.pos + 1].type == T_ASSIGN))
        if new_statement:
            self.errors.append({"line": prev.line, "col": prev.col + len(prev.lexeme),
                                "message": "missing ';' after %s" % what})
            return
        self.fail("unexpected %s after %s (expected ';')" % (self.found(), what))

    def unexpected_start(self):                                                # [#3]
        """A token that cannot begin a statement: say why."""
        t, w = self.tok, self.word()
        if t.type == T_RBR:
            self.fail("unexpected ']' (there is no matching '[')")
        if t.type == T_LBR:
            self.fail("unexpected '[' (a block must follow a transaction header, 'when' or 'repeat')")
        if t.type == T_KEYWORD and w == "otherwise":
            self.fail("'otherwise' must come right after the ']' of a 'when' block")
        if t.type == T_KEYWORD and w in ("maker", "evidence", "debit", "credit", "vat"):
            self.fail("'%s' can only be used inside a transaction block" % t.lexeme)
        if t.type == T_KEYWORD and w == "checker":
            self.fail("'checker' can only be used in an approve statement")
        if t.type == T_NOISE:
            self.fail("'%s' is a noise word; it can only follow debit, credit, evidence or period" % t.lexeme)
        if t.type == T_RESERVED:
            self.fail("'%s' cannot start a statement" % t.lexeme)
        self.fail("unexpected %s at the start of a statement" % self.found())

    def skip_noise(self, name):
        if self.tok.type == T_NOISE and self.tok.lexeme == name:
            self.next()

    def node(self, kind, tok, **data):
        return Node(kind, tok.line, tok.col, data)

    # -- error recovery ----------------------------------------------------
    def sync(self):
        """Skip to just after the next ';' (or stop before a ']' or end of file).

        [#3] If a '[' is reached first, the broken statement owns that whole block, so the
        block is skipped as one unit.  This stops one mistake in a header (for example
        'when A = 1 [ ... ]') from producing a false "unexpected ']'" error afterwards."""
        while self.tok.type not in (EOF, T_RBR):
            t = self.next()
            if t.type == T_SEMI:
                break
            if t.type == T_LBR:
                depth = 1
                while depth and self.tok.type != EOF:
                    depth += {T_LBR: 1, T_RBR: -1}.get(self.next().type, 0)
                break

    def guarded(self, out, item):
        start = self.pos
        try:
            out.append(item())
        except ParseError as e:
            self.errors.append(e.info)
            self.sync()
            if self.pos == start:       # always make progress
                self.next()

    def block(self, item, after="the header"):                                 # [#3]
        """[ item item ... ]  ->  list of nodes"""
        if self.tok.type != T_LBR:
            self.fail("expected '[' to start the block after %s but found %s" % (after, self.found()))
        open_bracket = self.next()
        items = []
        while self.tok.type != T_RBR:
            if self.tok.type == EOF:
                self.fail_at(open_bracket, "missing ']' to close this '[' (reached end of file)")
            self.guarded(items, item)
        self.next()
        return items

    # -- program and statement dispatch -----------------------------------
    def program(self):
        stmts = []
        while self.tok.type != EOF:
            self.guarded(stmts, self.stmt)
        return Node("Program", 1, 1, {"statements": stmts})

    SIMPLE = {"account", "currency", "period", "show", "read", "approve", "reverse", "lock"}
    BLOCKS = {"transaction", "when", "repeat"}

    def stmt(self):
        t, w = self.tok, self.word()
        if t.type == T_RESERVED and w in DATA_TYPES:
            node = self.var_decl()
        elif t.type == T_IDENT:
            node = self.assign()
        elif t.type == T_KEYWORD and w in self.BLOCKS:
            return getattr(self, "stmt_" + w)()          # blocks need no ';'
        elif t.type == T_KEYWORD and w in self.SIMPLE:
            node = getattr(self, "stmt_" + w)()
        else:
            self.unexpected_start()                                            # [#3]
        self.end_statement(node.kind)                                          # [#3]
        return node

    # -- declarations ------------------------------------------------------
    def var_decl(self):
        t = self.next()
        name = self.expect(T_IDENT, "a variable name (must start with an uppercase letter)")
        value = None
        if self.tok.type == T_ASSIGN:
            self.next()
            value = self.expression()
        return self.node("VarDecl", t, type=t.lexeme, name=name.lexeme, value=value)

    def stmt_account(self):
        t = self.next()
        name = self.expect(T_IDENT, "an account name")
        if self.tok.type != T_COLON:                                           # [#3]
            self.fail("expected ':' between the account name '%s' and its type but found %s"
                      % (name.lexeme, self.found()))
        self.next()
        if not (self.tok.type == T_RESERVED and self.word() in ACCOUNT_TYPES):
            self.fail("expected an account type (asset, liability, equity, income, expense) "
                      "but found %s" % self.found())
        return self.node("AccountDecl", t, name=name.lexeme, type=self.next().lexeme)

    def stmt_currency(self):
        t = self.next()
        code = self.next().lexeme if self.tok.type == T_IDENT else None
        if code is None and not t.localized:
            self.fail("the standard form needs a currency code, e.g. currency USD;")
        return self.node("CurrencyDecl", t, code=code or "PHP")

    def stmt_period(self):
        t = self.next()
        self.skip_noise("for")
        name = self.expect(T_IDENT, "a period name")
        start = self.expect(T_DATE, "a start date (yyyy-mm-dd)")
        end = self.expect(T_DATE, "an end date (yyyy-mm-dd)")
        return self.node("PeriodDecl", t, name=name.lexeme, start=start.lexeme, end=end.lexeme)

    def assign(self):
        name = self.next()
        self.expect(T_ASSIGN, "'=' after '%s'" % name.lexeme)
        return self.node("Assign", name, name=name.lexeme, value=self.expression())

    # -- input / output ----------------------------------------------------
    def stmt_show(self):
        t = self.next()
        return self.node("Show", t, value=self.expression())

    def stmt_read(self):
        t = self.next()
        return self.node("Read", t, name=self.expect(T_IDENT, "a variable name").lexeme)

    # -- control statements ------------------------------------------------
    def stmt_approve(self):
        t = self.next()
        name = self.expect(T_IDENT, "a transaction name")
        self.expect_kw("checker")
        who = self.expect(T_TEXT, "the checker's name as text")
        return self.node("Approve", t, name=name.lexeme, checker=who.lexeme.strip('"'))

    def stmt_reverse(self):
        t = self.next()
        name = self.expect(T_IDENT, "a transaction name")
        period = self.expect(T_IDENT, "a period name")
        return self.node("Reverse", t, name=name.lexeme, period=period.lexeme)

    def stmt_lock(self):
        t = self.next()
        return self.node("Lock", t, period=self.expect(T_IDENT, "a period name").lexeme)

    def stmt_transaction(self):
        t = self.next()
        name = self.expect(T_IDENT, "a transaction name")
        period = self.expect(T_IDENT, "a period name")
        lines = self.block(self.txn_line, "the period name")                  # [#3]
        return self.node("Transaction", t, name=name.lexeme, period=period.lexeme, lines=lines)

    def txn_line(self):
        t = self.tok
        w = self.word() if t.type == T_KEYWORD else None
        if w == "maker":
            self.next()
            who = self.expect(T_TEXT, "the maker's name as text")
            node = self.node("Maker", t, who=who.lexeme.strip('"'))
        elif w == "evidence":
            self.next()
            self.skip_noise("for")
            ref = self.expect(T_TEXT, "an evidence reference as text")
            node = self.node("Evidence", t, ref=ref.lexeme.strip('"'))
        elif w in ("debit", "credit"):
            self.next()
            self.skip_noise("to" if w == "debit" else "from")
            acct = self.expect(T_IDENT, "an account name")
            amount = self.expect(T_DEC, "a money literal (for example 1000.00)")
            node = self.node(w.capitalize(), t, account=acct.lexeme, amount=amount.lexeme)
        elif w == "vat":
            self.next()
            acct = self.expect(T_IDENT, "an account name")
            rate = self.next().lexeme if self.tok.type == T_RATE else None
            base = self.expect(T_DEC, "a money literal for the VAT base (for example 1000.00)")
            node = self.node("Vat", t, account=acct.lexeme, rate=rate, base=base.lexeme)
        else:
            hint = ""                                                          # [#3]
            if (t.type == T_KEYWORD and w in self.SIMPLE | self.BLOCKS) or t.type == T_IDENT \
                    or (t.type == T_RESERVED and t.lexeme in DATA_TYPES):
                hint = " (is the ']' that closes the transaction missing?)"
            self.fail("expected maker, evidence, debit, credit or vat inside a transaction "
                      "block but found %s%s" % (self.found(), hint))
        self.end_statement(node.kind)                                          # [#3]
        return node

    # -- selection ---------------------------------------------------------
    def stmt_when(self):
        t = self.next()
        branches, otherwise = [], None
        while True:
            cond = self.expression()
            body = self.block(self.stmt, "the condition of '%s'" % ("when" if not branches else "otherwise when"))  # [#3]
            branches.append(self.node("Branch", t, cond=cond, body=body))
            if not self.is_kw("otherwise"):
                break
            self.next()
            if self.is_kw("when"):
                t = self.next()
                continue
            otherwise = self.block(self.stmt, "'otherwise'")                  # [#3]
            break
        return self.node("When", branches[0], branches=branches, otherwise=otherwise)

    # -- iteration ---------------------------------------------------------
    def bound(self, which):
        if self.tok.type != T_INT:
            self.fail("expected the %s of the range (a whole-number literal) but found %s"
                      % (which, self.found()))
        return self.next().lexeme

    def stmt_repeat(self):
        t = self.next()
        counter = self.expect(T_IDENT, "a counter name")
        start, end = self.bound("start"), self.bound("end")
        body = self.block(self.stmt, "the range of 'repeat'")             # [#3]
        return self.node("Repeat", t, counter=counter.lexeme, start=start, end=end, body=body)


# ---------------------------------------------------------------------------
def parse(source):
    """Return (Program node, errors).  Errors are lexical and syntax errors together."""
    tokens, lex_errors = tokenize(source)
    parser = Parser(tokens)
    tree = parser.program()
    # [#3] A bad word or number leaves a gap in the token list, so the parser often reports
    # a second, misleading error later on the same line.  Keep only the real (lexical) one.
    first_bad = {}
    for e in lex_errors:
        if not e["message"].startswith("mixed forms"):
            first_bad[e["line"]] = min(e["col"], first_bad.get(e["line"], e["col"]))
    syntax = [e for e in parser.errors if not (e["line"] in first_bad and e["col"] >= first_bad[e["line"]])]
    errors = sorted(lex_errors + syntax, key=lambda e: (e["line"], e["col"]))
    return tree, errors


