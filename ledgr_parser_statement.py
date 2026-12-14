"""
LEDGR Statement Parser

Reads the token list produced by ledgr_lexer.py and builds a syntax tree for:
 - declarations   : variable, account, currency, period
 - assignment     : Name = expression;
 - I/O            : show, read
 - control stmts  : transaction block, approve, reverse, lock
 - selection      : when / otherwise when / otherwise
 - iteration      : repeat

Expressions are parsed by ledgr_expression.py (ExpressionMixin.expression()).
The semantic rules (E01-E13) are checked afterwards by ledgr_semantic.py.

Every error is a dictionary {"line": ..., "col": ..., "message": ...}.  After an error the
parser skips the broken statement and carries on, so a single run reports every problem.
"""

from dataclasses import dataclass, field

from ledgr_lexer import (tokenize, Token, T_KEYWORD, T_RESERVED, T_NOISE, T_IDENT, T_INT, T_DEC,
                         T_RATE, T_DATE, T_TEXT, T_ARITH, T_REL, T_ASSIGN, T_SEMI, T_COLON,
                         T_LBR, T_RBR, T_LPAR, T_RPAR, T_ERROR)

from ledgr_expression import ExpressionMixin

EOF = "EOF"
DATA_TYPES = {"money", "text", "date", "count"}
ACCOUNT_TYPES = {"asset", "liability", "equity", "income", "expense"}
# What a statement is called in a "missing ';' after ..." message.
STATEMENT_LABELS = {
    "VarDecl": "declaration", "AccountDecl": "declaration", "CurrencyDecl": "declaration",
    "PeriodDecl": "declaration", "Assign": "assignment", "Show": "show statement",
    "Read": "read statement", "Approve": "approve statement", "Reverse": "reverse statement",
    "Lock": "lock statement", "Maker": "maker line", "Evidence": "evidence line",
    "Debit": "debit line", "Credit": "credit line", "Vat": "vat line",
}
# Keywords that may start a statement or a transaction line (used by error recovery).
STATEMENT_KEYWORDS = {"account", "currency", "period", "transaction", "maker", "debit", "credit",
                      "vat", "evidence", "approve", "reverse", "lock", "when", "repeat", "show",
                      "read"}


@dataclass
class Node:
    kind: str
    line: int
    col: int
    data: dict = field(default_factory=dict)


def at(tok):
    """Source position of a token, kept in the tree so later checks can point at it."""
    return (tok.line, tok.col)


class ParseError(Exception):
    def __init__(self, message, line, col, silent=False):
        super().__init__(message)
        self.info = {"line": line, "col": col, "message": message}
        # A silent error was caused by a token the lexer already rejected (an ERROR
        # token).  The lexer has reported that problem, so the parser stays quiet.
        self.silent = silent


class Parser(ExpressionMixin):
    def __init__(self, tokens):
        # ERROR tokens stay in the list.  The parser never accepts one, so a statement
        # with a lexical error stops right there instead of running on into the next
        # line (which used to produce a second, false error on that line).
        self.toks = list(tokens)
        last = self.toks[-1] if self.toks else None
        line, col = (last.line, last.col + len(last.lexeme)) if last else (1, 1)
        self.toks.append(Token(EOF, "", line, col))
        self.pos = 0
        self.errors = []
        self.failed = []        # (start, end) token ranges of statements that failed to parse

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
        self.fail_at(self.tok, message)

    def fail_at(self, tok, message):
        """Raise an error located at a specific token (not just the current one)."""
        raise ParseError(message, tok.line, tok.col, silent=self.tok.type == T_ERROR)

    def fail_after(self, tok, message):
        """Raise an error located just after a token, where something is missing."""
        raise ParseError(message, tok.line, tok.col + len(tok.lexeme))

    def expect(self, ttype, what):
        if self.tok.type != ttype:
            self.fail("expected %s but found %s" % (what, self.found()))
        return self.next()

    def expect_kw(self, name):
        if not self.is_kw(name):
            self.fail("expected '%s' but found %s" % (name, self.found()))
        return self.next()

    def starts_statement(self):
        """True when the current token can only be the start of a new statement."""
        t, w = self.tok, self.word()
        if t.type == T_KEYWORD:
            return w in STATEMENT_KEYWORDS
        if t.type == T_RESERVED:
            return w in DATA_TYPES
        if t.type == T_IDENT:
            return self.toks[self.pos + 1].type == T_ASSIGN
        return t.type == T_ERROR

    def end_statement(self, kind):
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

    def unexpected_start(self):
        """A token that cannot begin a statement: say why."""
        t, w = self.tok, self.word()
        if t.type == T_RBR:
            self.fail("unexpected ']' (there is no matching '[')")
        if t.type == T_LBR:
            self.fail("unexpected '[' (a block must follow a transaction header, 'when' or 'repeat')")
        if t.type == T_SEMI:
            self.fail("unexpected ';' (there is no statement before it)")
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
    def skip_block(self):
        """The '[' has just been consumed: skip to just after its matching ']'."""
        depth = 1
        while depth and self.tok.type != EOF:
            depth += {T_LBR: 1, T_RBR: -1}.get(self.next().type, 0)

    def sync(self, start):
        """Skip the rest of a broken statement.

        Stops just after the next ';', or before a ']', the end of the file, or a token on a
        later line that can only start a new statement (so a statement that lost its ';'
        does not swallow the next one).  If a '[' is reached first, the broken statement
        owns that whole block, so the block is skipped as one unit, together with any
        'otherwise' branches that follow it.  This stops one mistake in a header (for
        example 'when A = 1 [ ... ] otherwise [ ... ]') from producing false errors later.
        """
        if self.pos == start:                       # always make progress
            t = self.next()
            if t.type == T_SEMI:
                return
            if t.type == T_LBR:
                self.skip_block()
                return
        while self.tok.type not in (EOF, T_RBR):
            if self.tok.line > self.toks[self.pos - 1].line and self.starts_statement():
                return
            t = self.next()
            if t.type == T_SEMI:
                return
            if t.type == T_LBR:
                self.skip_block()
                if not self.is_kw("otherwise"):
                    return

    def guarded(self, out, item):
        start = self.pos
        try:
            out.append(item())
        except ParseError as e:
            if not e.silent:
                self.errors.append(e.info)
            self.sync(start)
            self.failed.append((start, self.pos))

    def block(self, item, after="the header"):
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
            self.unexpected_start()
        self.end_statement(node.kind)
        return node

    # -- declarations ------------------------------------------------------
    def var_decl(self):
        t = self.next()
        name = self.expect(T_IDENT, "a variable name (must start with an uppercase letter)")
        value = None
        if self.tok.type == T_ASSIGN:
            self.next()
            value = self.expression()
        return self.node("VarDecl", t, type=t.lexeme, name=name.lexeme, value=value, name_at=at(name))

    def stmt_account(self):
        t = self.next()
        name = self.expect(T_IDENT, "an account name")
        if self.tok.type != T_COLON:
            self.fail("expected ':' between the account name '%s' and its type but found %s"
                      % (name.lexeme, self.found()))
        self.next()
        if not (self.tok.type == T_RESERVED and self.word() in ACCOUNT_TYPES):
            self.fail("expected an account type (asset, liability, equity, income, expense) "
                      "but found %s" % self.found())
        return self.node("AccountDecl", t, name=name.lexeme, type=self.next().lexeme, name_at=at(name))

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
        return self.node("PeriodDecl", t, name=name.lexeme, start=start.lexeme, end=end.lexeme,
                         name_at=at(name), start_at=at(start), end_at=at(end))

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
        name = self.expect(T_IDENT, "a variable name")
        return self.node("Read", t, name=name.lexeme, name_at=at(name))

    # -- control statements ------------------------------------------------
    def stmt_approve(self):
        t = self.next()
        name = self.expect(T_IDENT, "a transaction name")
        self.expect_kw("checker")
        who = self.expect(T_TEXT, "the checker's name as text")
        return self.node("Approve", t, name=name.lexeme, checker=who.lexeme.strip('"'),
                         name_at=at(name), checker_at=at(who))

    def stmt_reverse(self):
        t = self.next()
        name = self.expect(T_IDENT, "a transaction name")
        period = self.expect(T_IDENT, "a period name")
        return self.node("Reverse", t, name=name.lexeme, period=period.lexeme,
                         name_at=at(name), period_at=at(period))

    def stmt_lock(self):
        t = self.next()
        period = self.expect(T_IDENT, "a period name")
        return self.node("Lock", t, period=period.lexeme, period_at=at(period))

    def stmt_transaction(self):
        t = self.next()
        name = self.expect(T_IDENT, "a transaction name")
        period = self.expect(T_IDENT, "a period name")
        failures_before = len(self.failed)
        lines = self.block(self.txn_line, "the period name")
        # A line with a syntax error is left out of the tree, so balance and evidence
        # cannot be judged fairly; the semantic checker skips those rules for this block.
        complete = len(self.failed) == failures_before
        return self.node("Transaction", t, name=name.lexeme, period=period.lexeme, lines=lines,
                         name_at=at(name), period_at=at(period), complete=complete)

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
            node = self.node(w.capitalize(), t, account=acct.lexeme, amount=amount.lexeme,
                             account_at=at(acct))
        elif w == "vat":
            self.next()
            acct = self.expect(T_IDENT, "an account name")
            rate = self.next().lexeme if self.tok.type == T_RATE else None
            if rate is None and not t.localized:
                self.fail("expected a VAT rate (for example 12%%) but found %s; only p.vat "
                          "defaults to 12%%, the standard form must give the rate" % self.found())
            base = self.expect(T_DEC, "a money literal for the VAT base (for example 1000.00)")
            node = self.node("Vat", t, account=acct.lexeme, rate=rate, base=base.lexeme,
                             account_at=at(acct))
        else:
            hint = ""
            if (t.type == T_KEYWORD and w in self.SIMPLE | self.BLOCKS) or t.type == T_IDENT \
                    or (t.type == T_RESERVED and t.lexeme in DATA_TYPES):
                hint = " (is the ']' that closes the transaction missing?)"
            self.fail("expected maker, evidence, debit, credit or vat inside a transaction "
                      "block but found %s%s" % (self.found(), hint))
        self.end_statement(node.kind)
        return node

    # -- selection ---------------------------------------------------------
    def stmt_when(self):
        t = self.next()
        branches, otherwise = [], None
        while True:
            cond = self.expression()
            body = self.block(self.stmt, "the condition of '%s'" % ("when" if not branches else "otherwise when"))
            branches.append(self.node("Branch", t, cond=cond, body=body))
            if not self.is_kw("otherwise"):
                break
            self.next()
            if self.is_kw("when"):
                t = self.next()
                continue
            otherwise = self.block(self.stmt, "'otherwise'")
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
        body = self.block(self.stmt, "the range of 'repeat'")
        return self.node("Repeat", t, counter=counter.lexeme, start=start, end=end, body=body,
                         counter_at=at(counter))


# ---------------------------------------------------------------------------
def parse_tokens(tokens, lex_errors):
    """Parse a token list.  Returns (Program node, lexical + syntax errors, parser)."""
    parser = Parser(tokens)
    tree = parser.program()
    # A bad word or number is reported by the lexer.  Drop any syntax error that the
    # parser found later on the same line, because it is only a side effect of that one.
    first_bad = {}
    for e in lex_errors:
        if not e["message"].startswith("mixed forms"):
            first_bad[e["line"]] = min(e["col"], first_bad.get(e["line"], e["col"]))
    syntax = [e for e in parser.errors if not (e["line"] in first_bad and e["col"] >= first_bad[e["line"]])]
    errors = sorted(lex_errors + syntax, key=lambda e: (e["line"], e["col"]))
    return tree, errors, parser


def parse(source):
    """Return (Program node, errors).  Errors are lexical and syntax errors together."""
    tokens, lex_errors = tokenize(source)
    tree, errors, _ = parse_tokens(tokens, lex_errors)
    return tree, errors
