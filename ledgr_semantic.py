"""
LEDGR Semantic Checker

Runs after the parser.  The grammar decides whether a program is shaped correctly; these
checks decide whether it obeys the rules of the language.  Every rule here can be decided
from the program text alone, before it runs, because transaction amounts are literals.

  E01  a transaction does not balance (debits must equal credits; VAT is a credit)
  E02  the checker of an approve statement is the maker of the transaction
  E03  posting into, or reversing into, a period that an earlier lock statement closed
  E04  a transaction has no evidence line
  E05  an identifier does not start with an uppercase letter (reported by the lexer)
  E06  unknown account (not declared before it is used)
  E07  the standard form posts to the ledger but never declares a currency
  E08  unknown period
  E09  unknown transaction (approve or reverse names a transaction that does not exist yet)
  E10  unknown variable (used, assigned or read before it is declared)
  E11  a name is declared twice
  E12  a transaction has no maker line, or more than one
  E13  an impossible date, or a period that ends before it starts
  E14  type mismatch

Scope: accounts, periods, transactions and the currency belong to the whole ledger.
Variables belong to the block they are declared in (and the blocks inside it), and a
repeat counter exists only inside its own block.

Only statements that parsed correctly are checked.  Names that appear in a statement with
a syntax error are not reported as unknown, so one mistake does not cause a chain of
false errors.
"""

import datetime
from decimal import Decimal, ROUND_HALF_UP

from ledgr_lexer import T_IDENT, T_KEYWORD, tokenize
from ledgr_parser_statement import parse_tokens

NUMERIC = {"count", "money", "rate"}
LOCAL_VAT_RATE = Decimal("12")
CENT = Decimal("0.01")


def analyze(source):
    """Full check of a LEDGR program.

    Returns (tree, tokens, errors, syntax_ok).  errors holds the lexical, syntax and
    semantic errors in source order.  syntax_ok is True when there are no lexical or
    syntax errors, so the derivations and parse trees can be shown even when a semantic
    rule is broken.
    """
    tokens, lex_errors = tokenize(source)
    tree, syntax_errors, parser = parse_tokens(tokens, lex_errors)
    semantic = Checker(tokens, parser).check(tree)
    errors = sorted(syntax_errors + semantic, key=lambda e: (e["line"], e["col"]))
    return tree, tokens, errors, not syntax_errors


def _money(value):
    return value.quantize(CENT, ROUND_HALF_UP)


def _valid_date(text):
    try:
        return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        return None


class Checker:
    def __init__(self, tokens, parser):
        keywords = [t for t in tokens if t.type == T_KEYWORD]
        local = sum(1 for t in keywords if t.localized)
        self.localized = local > 0 and local >= len(keywords) - local
        self.errors = []
        self.accounts, self.periods, self.transactions = {}, {}, {}
        self.locked = {}                # period name -> line of the top-level lock
        self.scopes = [{}]              # variables: name -> (type, line); one dict per block
        self.currency_line = None
        # E07 asks only that a currency line exists somewhere (the order of a program is a
        # convention, not a rule).  A currency line with a syntax error still counts, since
        # that mistake is already reported.
        self.has_currency = any(t.lexeme in ("currency", "p.currency") for t in keywords)
        self.e07_reported = False
        # Names inside statements that failed to parse are never reported as unknown.
        self.tainted = set()
        for start, end in parser.failed:
            self.tainted.update(t.lexeme for t in parser.toks[start:end] if t.type == T_IDENT)

    # -- helpers -----------------------------------------------------------
    def error(self, pos, code, message):
        line, col = pos
        self.errors.append({"line": line, "col": col, "message": "%s %s" % (code, message)})

    def lookup_var(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def kind_of(self, name):
        """What a name is known as so far: 'variable', 'account', 'period', 'transaction'."""
        if self.lookup_var(name):
            return "variable"
        for kind, table in (("account", self.accounts), ("period", self.periods),
                            ("transaction", self.transactions)):
            if name in table:
                return kind
        return None

    def declared_line(self, name):
        if self.lookup_var(name):
            return self.lookup_var(name)[1]
        for table in (self.accounts, self.periods, self.transactions):
            if name in table:
                return table[name]["line"]
        return None

    def check_new_name(self, name, pos, what):
        """E11: a declaration must not reuse a name that is already taken."""
        if name in self.tainted:
            return True
        kind = self.kind_of(name)
        if name in self.scopes[-1]:
            kind = "variable"
        elif kind == "variable" and what == "variable":
            kind = None                 # a variable in an inner block may reuse an outer name
        if kind is None:
            return True
        self.error(pos, "E11", "'%s' is already declared as a%s %s on line %d"
                   % (name, "n" if kind[0] in "aeiou" else "", kind, self.declared_line(name)))
        return False

    def ledger_statement(self, node):
        """E07: the standard form must declare a currency before it uses the ledger."""
        if self.localized or self.e07_reported or self.has_currency:
            return
        self.e07_reported = True
        self.error((node.line, node.col), "E07",
                   "currency not declared: a standard-form program that uses the ledger must "
                   "declare its currency, e.g. currency USD; (only p. programs default to PHP)")

    def need(self, table, name, pos, code, what, example):
        if name in table or name in self.tainted:
            return name in table
        later = self.later.get(name)
        if later and later[0] > pos[0]:
            self.error(pos, code, "%s '%s' is used before it is declared (on line %d); "
                       "declarations must come first" % (what, name, later[0]))
        else:
            self.error(pos, code, "unknown %s '%s' (declare it first, e.g. %s)" % (what, name, example))
        return False

    def unknown_variable(self, name, pos):
        later = self.later.get(name)
        if later and later[1] == "variable" and later[0] > pos[0]:
            self.error(pos, "E10", "variable '%s' is used before it is declared (on line %d)"
                       % (name, later[0]))
        else:
            self.error(pos, "E10", "unknown variable '%s' (declare it first, e.g. money %s;)"
                       % (name, name))

    # -- statements --------------------------------------------------------
    def check(self, program):
        # Where every name is declared, so a name used too early gets a clear message.
        self.later = {}
        kinds = {"VarDecl": "variable", "AccountDecl": "account", "PeriodDecl": "period",
                 "Transaction": "transaction"}

        def scan(statements):
            for s in statements:
                if s.kind in kinds:
                    self.later.setdefault(s.data["name"], (s.line, kinds[s.kind]))
                for child in ([s.data.get("body")] + [b.data["body"] for b in s.data.get("branches", [])]
                              + [s.data.get("otherwise")]):
                    if child:
                        scan(child)
        scan(program.data["statements"])
        self.block(program.data["statements"], top_level=True)
        return self.errors

    def block(self, statements, top_level=False, counter=None):
        self.scopes.append({})
        if counter:
            self.scopes[-1][counter[0]] = ("count", counter[1])
        for statement in statements:
            getattr(self, "stmt_" + statement.kind)(statement, top_level)
        self.scopes.pop()

    def stmt_VarDecl(self, node, top_level):
        d = node.data
        value_type = self.expr_type(d["value"]) if d["value"] is not None else None
        if self.check_new_name(d["name"], d["name_at"], "variable"):
            self.scopes[-1][d["name"]] = (d["type"], node.line)
        if d["value"] is not None:
            self.compatible(d["type"], value_type, d["value"], "variable '%s'" % d["name"])

    def stmt_AccountDecl(self, node, top_level):
        self.ledger_statement(node)
        name = node.data["name"]
        if self.check_new_name(name, node.data["name_at"], "account"):
            self.accounts[name] = {"line": node.line, "type": node.data["type"]}

    def stmt_CurrencyDecl(self, node, top_level):
        if self.currency_line is not None:
            self.error((node.line, node.col), "E11",
                       "the currency is already declared on line %d" % self.currency_line)
            return
        self.currency_line = node.line

    def stmt_PeriodDecl(self, node, top_level):
        self.ledger_statement(node)
        d = node.data
        start, end = _valid_date(d["start"]), _valid_date(d["end"])
        for text, value, pos in ((d["start"], start, d["start_at"]), (d["end"], end, d["end_at"])):
            if value is None:
                self.error(pos, "E13", "'%s' is not a real calendar date" % text)
        if start and end and end < start:
            self.error(d["end_at"], "E13", "period %s ends (%s) before it starts (%s)"
                       % (d["name"], d["end"], d["start"]))
        if self.check_new_name(d["name"], d["name_at"], "period"):
            self.periods[d["name"]] = {"line": node.line}

    def stmt_Assign(self, node, top_level):
        d = node.data
        value_type = self.expr_type(d["value"])
        target = self.lookup_var(d["name"])
        if target is None:
            self.not_a_variable(d["name"], (node.line, node.col), "assign to")
            return
        self.compatible(target[0], value_type, d["value"], "variable '%s'" % d["name"])

    def stmt_Show(self, node, top_level):
        self.expr_type(node.data["value"])

    def stmt_Read(self, node, top_level):
        if self.lookup_var(node.data["name"]) is None:
            self.not_a_variable(node.data["name"], node.data["name_at"], "read into")

    def not_a_variable(self, name, pos, action):
        if name in self.tainted:
            return
        kind = self.kind_of(name)
        if kind:
            self.error(pos, "E10", "cannot %s '%s': it is a%s %s, not a variable"
                       % (action, name, "n" if kind[0] in "aeiou" else "", kind))
        else:
            self.unknown_variable(name, pos)

    def stmt_Transaction(self, node, top_level):
        self.ledger_statement(node)
        d = node.data
        if self.need(self.periods, d["period"], d["period_at"], "E08", "period",
                     "period %s <start date> <end date>;" % d["period"]) and d["period"] in self.locked:
            self.error((node.line, node.col), "E03",
                       "period %s is locked (line %d): a closed period cannot be changed; "
                       "post the entry in an open period instead"
                       % (d["period"], self.locked[d["period"]]))
        debits = credits = vat_total = Decimal("0")
        makers, evidence = [], 0
        for line in d["lines"]:
            kind, ld = line.kind, line.data
            if kind == "Maker":
                makers.append(ld["who"])
            elif kind == "Evidence":
                evidence += 1
            else:
                self.need(self.accounts, ld["account"], ld["account_at"], "E06", "account",
                          "account %s : <type>;" % ld["account"])
                if kind == "Debit":
                    debits += Decimal(ld["amount"])
                elif kind == "Credit":
                    credits += Decimal(ld["amount"])
                else:
                    rate = Decimal(ld["rate"].rstrip("%")) if ld["rate"] else LOCAL_VAT_RATE
                    vat_total += _money(Decimal(ld["base"]) * rate / 100)
        if d["complete"]:
            where = (node.line, node.col)
            if not evidence:
                self.error(where, "E04", "transaction %s has no evidence line; every entry needs "
                           "a source document, e.g. evidence \"OR-0142\";" % d["name"])
            if not makers:
                self.error(where, "E12", "transaction %s has no maker line, so it cannot be "
                           "approved by a different checker; add e.g. maker \"ana\";" % d["name"])
            elif len(makers) > 1:
                self.error(where, "E12", "transaction %s has %d maker lines; it must have exactly one"
                           % (d["name"], len(makers)))
            credits_all = credits + vat_total
            if _money(debits) != _money(credits_all):
                vat_note = " (including VAT %s)" % _money(vat_total) if vat_total else ""
                self.error(where, "E01", "transaction %s does not balance: debits %s, credits %s%s"
                           % (d["name"], _money(debits), _money(credits_all), vat_note))
        if self.check_new_name(d["name"], d["name_at"], "transaction"):
            self.transactions[d["name"]] = {"line": node.line, "makers": makers}

    def stmt_Approve(self, node, top_level):
        self.ledger_statement(node)
        d = node.data
        if not self.need(self.transactions, d["name"], d["name_at"], "E09", "transaction",
                         "transaction %s Oct2026 [ ... ]" % d["name"]):
            return
        makers = self.transactions[d["name"]]["makers"]
        if makers and d["checker"].strip().lower() == makers[0].strip().lower():
            self.error(d["checker_at"], "E02", "checker \"%s\" is the maker of %s; the checker "
                       "must be a different person" % (d["checker"], d["name"]))

    def stmt_Reverse(self, node, top_level):
        self.ledger_statement(node)
        d = node.data
        self.need(self.transactions, d["name"], d["name_at"], "E09", "transaction",
                  "transaction %s Oct2026 [ ... ]" % d["name"])
        if self.need(self.periods, d["period"], d["period_at"], "E08", "period",
                     "period %s <start date> <end date>;" % d["period"]) and d["period"] in self.locked:
            self.error(d["period_at"], "E03", "period %s is locked (line %d); reverse into an "
                       "open period instead" % (d["period"], self.locked[d["period"]]))

    def stmt_Lock(self, node, top_level):
        self.ledger_statement(node)
        d = node.data
        if self.need(self.periods, d["period"], d["period_at"], "E08", "period",
                     "period %s <start date> <end date>;" % d["period"]) and top_level:
            # Only an unconditional (top-level) lock is certain to have happened.
            self.locked.setdefault(d["period"], node.line)

    def stmt_When(self, node, top_level):
        for branch in node.data["branches"]:
            cond = branch.data["cond"]
            ctype = self.expr_type(cond)
            if ctype is not None and ctype != "bool":
                self.error((cond.line, cond.col), "E14", "the condition of 'when' must be true or "
                           "false (a comparison), but '%s' is %s" % (cond.data["text"], ctype))
            self.block(branch.data["body"])
        if node.data["otherwise"] is not None:
            self.block(node.data["otherwise"])

    def stmt_Repeat(self, node, top_level):
        d = node.data
        self.block(d["body"], counter=(d["counter"], node.line))

    # -- types -------------------------------------------------------------
    def compatible(self, target, value, expr, what):
        """E14: may a value of type `value` be stored in something of type `target`?"""
        if value is None or value == target or (target == "money" and value == "count"):
            return
        if value == "bool":
            detail = "a comparison gives true or false, which no LEDGR type can hold"
        else:
            detail = "the value is %s" % value
        self.error((expr.line, expr.col), "E14", "type mismatch: %s is %s, but %s"
                   % (what, target, detail))

    def expr_type(self, node):
        """Type of an expression: count, money, rate, date, text, bool, or None (unknown).
        Reports E10, E13 and E14 problems found inside it."""
        k, d = node.kind, node.data
        if k == "Expr":
            return self.expr_type(d["tree"])
        if k == "Group":
            return self.expr_type(d["expr"])
        if k == "Literal":
            if d["type"] == "date" and _valid_date(d["value"]) is None:
                self.error((node.line, node.col), "E13", "'%s' is not a real calendar date" % d["value"])
            return d["type"]
        if k == "Name":
            var = self.lookup_var(d["name"])
            if var:
                return var[0]
            if d["name"] in self.accounts:
                return "money"                      # an account stands for its balance
            if d["name"] not in self.tainted:
                kind = self.kind_of(d["name"])
                if kind:
                    self.error((node.line, node.col), "E14", "'%s' is a %s, not a value" % (d["name"], kind))
                else:
                    self.unknown_variable(d["name"], (node.line, node.col))
            return None
        if k == "UnaryOp":
            t = self.expr_type(d["operand"])
            want = "bool" if d["op"] == "not" else "number"
            if t is not None and ((want == "bool") != (t == "bool") or (want == "number" and t not in NUMERIC)):
                self.error((node.line, node.col), "E14", "'%s' needs %s, but its operand is %s"
                           % (d["op"], "a true/false condition" if want == "bool" else "a number", t))
                return None
            return t
        # BinaryOp
        op = d["op"]
        left, right = self.expr_type(d["left"]), self.expr_type(d["right"])
        if left is None or right is None:
            return "bool" if op in ("and", "or", "==", "!=", "<", "<=", ">", ">=") else None
        pos = (node.line, node.col)

        def bad(reason):
            self.error(pos, "E14", "type mismatch: '%s' %s (left side is %s, right side is %s)"
                       % (op, reason, left, right))

        if op in ("and", "or"):
            if left != "bool" or right != "bool":
                bad("joins two true/false conditions")
            return "bool"
        if op in ("==", "!="):
            same_family = (left in NUMERIC and right in NUMERIC) or left == right
            if not same_family:
                bad("compares values of different types")
            return "bool"
        if op in ("<", "<=", ">", ">="):
            if not ((left in NUMERIC and right in NUMERIC) or (left == right == "date")):
                bad("needs two numbers or two dates")
            return "bool"
        # arithmetic: + - * / ^
        if "date" in (left, right):
            if op == "-" and left == right == "date":
                return "count"                      # days between two dates
            if op in ("+", "-") and left == "date" and right == "count":
                return "date"
            if op == "+" and left == "count" and right == "date":
                return "date"
            bad("cannot be used with these dates")
            return None
        if left not in NUMERIC or right not in NUMERIC:
            bad("needs numbers")
            return None
        if op == "^":
            return left
        if "money" in (left, right):
            return "money"
        if "rate" in (left, right):
            return "rate"
        return "count"
