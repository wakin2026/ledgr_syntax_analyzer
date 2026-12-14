#!/usr/bin/env python3
"""
LEDGR Lexical Analyzer
PUP CCIS, COSC-303 Principles of Programming Languages, Group 4

Reads LEDGR source text and produces tokens.  Every rule below matches the
"Syntactic Elements of the Language" section of the proposal:

  1. Character set          (illegal characters are reported)
  2. Identifiers + literals (CAP (ALPHA | DIGITS | _)*, numbers, dates, text)
  3. Operation symbols      (+ - * / ^  < <= > >= == !=  =  and or not)
  4. Keywords / reserved words, with the optional "p." localized prefix
  5. Noise words            (to, from, for)
  6. Comments               (// ... and /* ... */)
  7. Blanks                 (space, tab, newline separate tokens)
  8. Delimiters             ( ; : [ ] ( ) )

Usage:
    python ledgr_lexer.py program.ledgr          # print the token table
    python ledgr_lexer.py program.ledgr --json   # print tokens as JSON
    python ledgr_lexer.py -                      # read from standard input
Exit status is 0 when there are no lexical errors, 1 otherwise.
"""
import json
import sys
from dataclasses import dataclass, asdict

# ---------------------------------------------------------------------------
# Word lists (single source of truth, shared with the proposal document)
# ---------------------------------------------------------------------------
KEYWORDS = [
    "account", "currency", "period", "transaction", "maker", "debit", "credit",
    "vat", "evidence", "approve", "checker", "reverse", "lock",
    "when", "otherwise", "repeat", "show", "read",
]
RESERVED_WORDS = [
    "money", "text", "date", "count",
    "asset", "liability", "equity", "income", "expense",
    "and", "or", "not",
]
NOISE_WORDS = ["to", "from", "for"]

CAP = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
SM = set("abcdefghijklmnopqrstuvwxyz")
ALPHA = CAP | SM
DIGITS = set("0123456789")
SYMBOLS = set('.+-*/^<>=!:;"()[]_% \t\n\r')
CHARACTERS = ALPHA | DIGITS | SYMBOLS

# Token types
T_KEYWORD, T_RESERVED, T_NOISE = "KEYWORD", "RESERVED_WORD", "NOISE_WORD"
T_IDENT = "IDENTIFIER"
T_INT, T_DEC, T_RATE, T_DATE, T_TEXT = (
    "COUNT_LITERAL", "MONEY_LITERAL", "RATE_LITERAL", "DATE_LITERAL", "TEXT_LITERAL")
T_ARITH, T_REL, T_ASSIGN = "ARITHMETIC_OP", "RELATIONAL_OP", "ASSIGNMENT_OP"
T_SEMI, T_COLON, T_LBR, T_RBR, T_LPAR, T_RPAR = (
    "SEMICOLON", "COLON", "LBRACKET", "RBRACKET", "LPAREN", "RPAREN")
T_ERROR = "ERROR"


@dataclass
class Token:
    type: str
    lexeme: str
    line: int
    col: int
    localized: bool = False   # True when a keyword was written with the p. prefix


class LexicalError(Exception):
    pass


class Lexer:
    def __init__(self, source: str):
        self.src = source
        self.n = len(source)
        self.i = 0
        self.line = 1
        self.col = 1
        self.tokens = []
        self.errors = []

    # -- helpers -----------------------------------------------------------
    def peek(self, k=0):
        j = self.i + k
        return self.src[j] if j < self.n else ""

    def advance(self):
        ch = self.src[self.i]
        self.i += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def error(self, msg, line, col, text=""):
        self.errors.append({"line": line, "col": col, "message": msg, "text": text})
        self.tokens.append(Token(T_ERROR, text, line, col))

    def add(self, ttype, lexeme, line, col, localized=False):
        self.tokens.append(Token(ttype, lexeme, line, col, localized))

    # -- main loop ---------------------------------------------------------
    def tokenize(self):
        while self.i < self.n:
            ch = self.peek()
            line, col = self.line, self.col
            if ch in " \t\r\n":                       # 7. Blanks
                self.advance()
            elif ch == "/" and self.peek(1) == "/":   # 6. single-line comment
                self.single_line_comment()
            elif ch == "/" and self.peek(1) == "*":   # 6. multi-line comment
                self.multi_line_comment(line, col)
            elif ch in CAP:                           # 2. identifiers
                self.identifier(line, col)
            elif ch in SM:                            # 4./5. words, p. prefix
                self.word(line, col)
            elif ch in DIGITS:                        # 2. number / date literals
                self.number(line, col)
            elif ch == '"':                           # 2. text literal
                self.text(line, col)
            else:
                self.symbol(ch, line, col)            # 3./8. operators, delimiters
        self.check_mode_consistency()
        return self.tokens

    # -- 6. comments -------------------------------------------------------
    def single_line_comment(self):
        # Q1 -/-> Q2 -/-> Q3 (loop on any character except newline) -newline-> Q4
        self.advance(); self.advance()
        while self.i < self.n and self.peek() != "\n":
            self.advance()

    def multi_line_comment(self, line, col):
        # Q1 -/-> Q2 -*-> Q3; Q3 loops on non-*; Q3 -*-> Q4; Q4 -*-> Q4;
        # Q4 -/-> Q5 (accept); Q4 -other-> Q3
        self.advance(); self.advance()
        state = 3
        while self.i < self.n:
            ch = self.advance()
            if state == 3:
                if ch == "*":
                    state = 4
            else:
                if ch == "/":
                    return
                if ch != "*":
                    state = 3
        self.error("unterminated comment (missing */)", line, col, "/*")

    # -- 2. identifiers ----------------------------------------------------
    def identifier(self, line, col):
        # Q1 -CAP-> Q2 (accept); Q2 loops on ALPHA, DIGITS, _
        start = self.i
        self.advance()
        while self.peek() and (self.peek() in ALPHA or self.peek() in DIGITS or self.peek() == "_"):
            self.advance()
        self.add(T_IDENT, self.src[start:self.i], line, col)

    # -- 4./5. keywords, reserved words, noise words, p. prefix ------------
    def read_lower_word(self):
        start = self.i
        while self.peek() and (self.peek() in ALPHA or self.peek() in DIGITS or self.peek() == "_"):
            self.advance()
        return self.src[start:self.i]

    def word(self, line, col):
        localized = False
        if self.peek() == "p" and self.peek(1) == "." and self.peek(2) in SM:
            self.advance(); self.advance()            # consume "p."
            localized = True
        text = self.read_lower_word()
        lexeme = ("p." + text) if localized else text
        if text in KEYWORDS:
            self.add(T_KEYWORD, lexeme, line, col, localized)
        elif localized:
            self.error("the p. prefix may only be used on a keyword, not '%s'" % text, line, col, lexeme)
        elif text in RESERVED_WORDS:
            self.add(T_RESERVED, text, line, col)
        elif text in NOISE_WORDS:
            self.add(T_NOISE, text, line, col)
        else:
            self.error("unknown word '%s' (identifiers must start with an uppercase letter)" % text,
                       line, col, text)

    # -- 2. literals -------------------------------------------------------
    def digits(self):
        s = ""
        while self.peek() and self.peek() in DIGITS:
            s += self.advance()
        return s

    def number(self, line, col):
        # Date literal DDDD-DD-DD is tested first (longest match).
        s = self.src
        i = self.i
        if (i + 10 <= self.n and s[i:i + 4].isdigit() and s[i + 4:i + 5] == "-"
                and s[i + 5:i + 7].isdigit() and s[i + 7:i + 8] == "-" and s[i + 8:i + 10].isdigit()
                and not (i + 10 < self.n and s[i + 10] in DIGITS)):
            lex = s[i:i + 10]
            for _ in range(10):
                self.advance()
            self.add(T_DATE, lex, line, col)
            return
        whole = self.digits()
        lex = whole
        kind = T_INT
        if self.peek() == "." and self.peek(1) in DIGITS:
            self.advance()
            lex += "." + self.digits()
            kind = T_DEC
        if self.peek() == "%":
            self.advance()
            lex += "%"
            kind = T_RATE
        if self.peek() and self.peek() in ALPHA:
            # e.g. 12abc -> a number must not run straight into a letter
            while self.peek() and (self.peek() in ALPHA or self.peek() in DIGITS or self.peek() == "_"):
                lex += self.advance()
            self.error("malformed number '%s'" % lex, line, col, lex)
            return
        self.add(kind, lex, line, col)

    def text(self, line, col):
        # Q1 -"-> Q2; Q2 loops on any character except " and newline; Q2 -"-> Q3 (accept)
        start = self.i
        self.advance()
        while self.i < self.n and self.peek() not in ('"', "\n"):
            self.advance()
        if self.peek() == '"':
            self.advance()
            self.add(T_TEXT, self.src[start:self.i], line, col)
        else:
            self.error("unterminated text literal", line, col, self.src[start:self.i])

    # -- 3./8. operators and delimiters -----------------------------------
    def symbol(self, ch, line, col):
        two = ch + self.peek(1)
        if two in ("<=", ">=", "==", "!="):
            self.advance(); self.advance()
            self.add(T_REL, two, line, col)
        elif ch in "<>":
            self.advance(); self.add(T_REL, ch, line, col)
        elif ch == "=":
            self.advance(); self.add(T_ASSIGN, ch, line, col)
        elif ch in "+-*/^":
            self.advance(); self.add(T_ARITH, ch, line, col)
        elif ch == ";":
            self.advance(); self.add(T_SEMI, ch, line, col)
        elif ch == ":":
            self.advance(); self.add(T_COLON, ch, line, col)
        elif ch == "[":
            self.advance(); self.add(T_LBR, ch, line, col)
        elif ch == "]":
            self.advance(); self.add(T_RBR, ch, line, col)
        elif ch == "(":
            self.advance(); self.add(T_LPAR, ch, line, col)
        elif ch == ")":
            self.advance(); self.add(T_RPAR, ch, line, col)
        elif ch == "!":
            self.advance(); self.error("'!' must be followed by '=' (use 'not' for negation)", line, col, ch)
        elif ch == "%":
            self.advance(); self.error("'%' is only valid directly after a number (e.g. 12%)", line, col, ch)
        elif ch == "_":
            self.advance(); self.error("an identifier must start with an uppercase letter", line, col, ch)
        elif ch == "." :
            self.advance(); self.error("'.' is only valid in a decimal number or in the p. prefix", line, col, ch)
        else:
            self.advance(); self.error("illegal character %r (not in the LEDGR character set)" % ch, line, col, ch)

    # -- rule R2: one file uses all p. keywords or none --------------------
    def check_mode_consistency(self):
        kws = [t for t in self.tokens if t.type == T_KEYWORD]
        local = [t for t in kws if t.localized]
        std = [t for t in kws if not t.localized]
        if local and std:
            # report the minority style
            bad = std if len(local) >= len(std) else local
            for t in bad:
                self.errors.append({
                    "line": t.line, "col": t.col, "text": t.lexeme,
                    "message": "mixed forms: this file uses %s keywords, but '%s' is %s" % (
                        "localized (p.)" if bad is std else "standard",
                        t.lexeme, "standard" if bad is std else "localized (p.)")})


def tokenize(source: str):
    lx = Lexer(source)
    tokens = lx.tokenize()
    lx.errors.sort(key=lambda e: (e["line"], e["col"]))
    return tokens, lx.errors


def format_table(tokens):
    rows = [("LINE", "COL", "TOKEN TYPE", "LEXEME")]
    for t in tokens:
        rows.append((str(t.line), str(t.col), t.type + (" (p.)" if t.localized else ""), t.lexeme))
    w = [max(len(r[k]) for r in rows) for k in range(4)]
    out = []
    for idx, r in enumerate(rows):
        out.append("  ".join(r[k].ljust(w[k]) for k in range(4)).rstrip())
        if idx == 0:
            out.append("  ".join("-" * w[k] for k in range(4)))
    return "\n".join(out)


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    as_json = "--json" in argv
    if not args:
        print(__doc__)
        return 2
    src = sys.stdin.read() if args[0] == "-" else open(args[0], encoding="utf-8").read()
    tokens, errors = tokenize(src)
    if as_json:
        print(json.dumps({"tokens": [asdict(t) for t in tokens], "errors": errors}, indent=2))
    else:
        print(format_table(tokens))
        print()
        if errors:
            print("%d lexical error(s):" % len(errors))
            for e in errors:
                print("  line %d, col %d: %s" % (e["line"], e["col"], e["message"]))
        else:
            print("No lexical errors. %d token(s)." % len(tokens))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
