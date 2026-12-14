"""Unit tests for the LEDGR lexical analyzer.

Run:  python tests/test_ledgr_lexer.py   (or python -m unittest discover -s tests for every test)
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ledgr_lexer import (tokenize, KEYWORDS, RESERVED_WORDS, NOISE_WORDS, T_KEYWORD, T_RESERVED,
                         T_NOISE, T_IDENT, T_INT, T_DEC, T_RATE, T_DATE, T_TEXT, T_ARITH, T_REL,
                         T_ASSIGN, T_SEMI, T_COLON, T_LBR, T_RBR, T_LPAR, T_RPAR, T_ERROR)


def kinds(src):
    toks, errs = tokenize(src)
    return [t.type for t in toks], errs


def lexemes(src):
    toks, _ = tokenize(src)
    return [t.lexeme for t in toks]


class Words(unittest.TestCase):
    def test_every_keyword(self):
        for w in KEYWORDS:
            toks, errs = tokenize(w)
            self.assertEqual([t.type for t in toks], [T_KEYWORD], w)
            self.assertFalse(errs)

    def test_every_reserved_word(self):
        for w in RESERVED_WORDS:
            toks, errs = tokenize(w)
            self.assertEqual([t.type for t in toks], [T_RESERVED], w)
            self.assertFalse(errs)

    def test_every_noise_word(self):
        for w in NOISE_WORDS:
            toks, errs = tokenize(w)
            self.assertEqual([t.type for t in toks], [T_NOISE], w)
            self.assertFalse(errs)

    def test_word_counts_match_proposal(self):
        self.assertEqual((len(KEYWORDS), len(RESERVED_WORDS), len(NOISE_WORDS)), (18, 12, 3))

    def test_words_are_case_sensitive(self):
        # "Account" starts uppercase, so it is an identifier, not the keyword
        self.assertEqual(kinds("Account")[0], [T_IDENT])
        self.assertEqual(kinds("ACCOUNT")[0], [T_IDENT])

    def test_unknown_lowercase_word_is_error(self):
        types, errs = kinds("cash")
        self.assertEqual(types, [T_ERROR])
        self.assertEqual(len(errs), 1)


class LocalizedPrefix(unittest.TestCase):
    def test_prefixed_keyword(self):
        toks, errs = tokenize("p.vat")
        self.assertEqual((toks[0].type, toks[0].lexeme, toks[0].localized), (T_KEYWORD, "p.vat", True))
        self.assertFalse(errs)

    def test_prefix_on_reserved_word_is_error(self):
        self.assertEqual(kinds("p.money")[0], [T_ERROR])

    def test_prefix_on_noise_word_is_error(self):
        self.assertEqual(kinds("p.to")[0], [T_ERROR])

    def test_mixed_forms_rejected(self):
        _, errs = tokenize("p.account Cash : asset; account Bank : asset;")
        self.assertTrue(any("mixed forms" in e["message"] for e in errs))

    def test_all_localized_ok(self):
        _, errs = tokenize("p.account Cash : asset; p.lock Oct2026;")
        self.assertFalse(errs)

    def test_all_standard_ok(self):
        _, errs = tokenize("account Cash : asset; lock Oct2026;")
        self.assertFalse(errs)


class Identifiers(unittest.TestCase):
    def test_valid(self):
        for ident in ["Cash", "T001", "OutputVAT", "Oct2026", "Draft_Total", "A", "X_", "Ab_c9"]:
            toks, errs = tokenize(ident)
            self.assertEqual([(t.type, t.lexeme) for t in toks], [(T_IDENT, ident)], ident)
            self.assertFalse(errs)

    def test_cannot_start_with_digit_or_underscore(self):
        self.assertEqual(kinds("_Cash")[0], [T_ERROR, T_IDENT])
        self.assertEqual(kinds("9Cash")[0], [T_ERROR])


class Literals(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(kinds("3 1120.00 12% 12.5%")[0], [T_INT, T_DEC, T_RATE, T_RATE])

    def test_date(self):
        toks, _ = tokenize("2026-10-31")
        self.assertEqual([(t.type, t.lexeme) for t in toks], [(T_DATE, "2026-10-31")])

    def test_subtraction_is_not_a_date(self):
        self.assertEqual(kinds("10-3")[0], [T_INT, T_ARITH, T_INT])

    def test_text(self):
        toks, _ = tokenize('"OR-0142"')
        self.assertEqual([(t.type, t.lexeme) for t in toks], [(T_TEXT, '"OR-0142"')])

    def test_unterminated_text(self):
        types, errs = kinds('"abc')
        self.assertEqual(types, [T_ERROR])
        self.assertEqual(len(errs), 1)

    def test_text_may_contain_symbols_and_keywords(self):
        self.assertEqual(kinds('"debit @ # 100"')[0], [T_TEXT])

    def test_malformed_number(self):
        self.assertEqual(kinds("12abc")[0], [T_ERROR])

    def test_trailing_dot_is_error(self):
        self.assertEqual(kinds("12.")[0], [T_INT, T_ERROR])


class Operators(unittest.TestCase):
    def test_arithmetic(self):
        self.assertEqual(kinds("+ - * / ^")[0], [T_ARITH] * 5)

    def test_relational_longest_match(self):
        self.assertEqual(lexemes("< <= > >= == !="), ["<", "<=", ">", ">=", "==", "!="])
        self.assertEqual(kinds("< <= > >= == !=")[0], [T_REL] * 6)

    def test_assignment_vs_equality(self):
        self.assertEqual(kinds("A = B == C")[0], [T_IDENT, T_ASSIGN, T_IDENT, T_REL, T_IDENT])

    def test_lone_bang_is_error(self):
        self.assertEqual(kinds("!")[0], [T_ERROR])

    def test_percent_alone_is_error(self):
        self.assertEqual(kinds("%")[0], [T_ERROR])

    def test_logical_words(self):
        self.assertEqual(kinds("and or not")[0], [T_RESERVED] * 3)


class Delimiters(unittest.TestCase):
    def test_all(self):
        self.assertEqual(kinds("; : [ ] ( )")[0], [T_SEMI, T_COLON, T_LBR, T_RBR, T_LPAR, T_RPAR])


class CommentsAndBlanks(unittest.TestCase):
    def test_single_line_comment_ends_at_newline(self):
        self.assertEqual(kinds("// debit Cash\nCash")[0], [T_IDENT])

    def test_multi_line_comment(self):
        self.assertEqual(kinds("/* a\n b * c / d */ Cash")[0], [T_IDENT])
        self.assertEqual(kinds("/***/ Cash")[0], [T_IDENT])
        self.assertEqual(kinds("/* x **/ Cash")[0], [T_IDENT])

    def test_unterminated_comment(self):
        _, errs = kinds("/* never ends")
        self.assertEqual(len(errs), 1)

    def test_division_is_not_a_comment(self):
        self.assertEqual(kinds("A / B")[0], [T_IDENT, T_ARITH, T_IDENT])

    def test_blanks_are_ignored(self):
        self.assertEqual(lexemes("A\t=\n\n 1 ;"), ["A", "=", "1", ";"])

    def test_no_space_needed_around_symbols(self):
        self.assertEqual(lexemes("A=B+1;"), ["A", "=", "B", "+", "1", ";"])


class IllegalCharacters(unittest.TestCase):
    def test_illegal(self):
        for ch in "@#$&|~{}?,'`\\":
            _, errs = tokenize(ch)
            self.assertEqual(len(errs), 1, ch)


class Positions(unittest.TestCase):
    def test_line_and_column(self):
        toks, _ = tokenize("account Cash\n  : asset;")
        self.assertEqual([(t.lexeme, t.line, t.col) for t in toks],
                         [("account", 1, 1), ("Cash", 1, 9), (":", 2, 3), ("asset", 2, 5), (";", 2, 10)])


class Programs(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(HERE, "samples", name), encoding="utf-8") as f:
            return f.read()

    def test_localized_sample(self):
        toks, errs = tokenize(self.read("sample_localized.ledgr"))
        self.assertFalse(errs)
        self.assertEqual(len(toks), 55)

    def test_standard_sample(self):
        toks, errs = tokenize(self.read("sample_standard.ledgr"))
        self.assertFalse(errs)
        self.assertEqual(len(toks), 67)

    def test_error_sample(self):
        _, errs = tokenize(self.read("sample_errors.ledgr"))
        self.assertEqual(len(errs), 12)

    def test_transaction_statement(self):
        src = 'transaction T001 Oct2026 [ maker "ana"; evidence "OR-1"; debit Cash 1120.00; ]'
        types, errs = kinds(src)
        self.assertFalse(errs)
        self.assertEqual(types, [T_KEYWORD, T_IDENT, T_IDENT, T_LBR, T_KEYWORD, T_TEXT, T_SEMI,
                                 T_KEYWORD, T_TEXT, T_SEMI, T_KEYWORD, T_IDENT, T_DEC, T_SEMI, T_RBR])


if __name__ == "__main__":
    unittest.main(verbosity=1)
