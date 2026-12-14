import unittest

from ledgr_analyzer import format_errors
from ledgr_derivation import format_derivations
from ledgr_lexer import tokenize
from ledgr_parser_statement import parse


class AnalyzerTests(unittest.TestCase):
    def assert_both_derivations_reach_source(self, source):
        tree, errors = parse(source)
        self.assertEqual(errors, [])
        tokens, _ = tokenize(source)
        target = " ".join(token.lexeme for token in tokens if token.type != "ERROR")
        derivations = format_derivations(tree, tokens)
        left = derivations.split("Leftmost derivation:\n", 1)[1].split("\n\nRightmost derivation:", 1)[0]
        right = derivations.split("Rightmost derivation:\n", 1)[1]
        for derivation in (left, right):
            final = derivation.splitlines()[-1].split("    [", 1)[0]
            self.assertEqual(final.removeprefix("=> "), target)

    def test_full_language_example_is_valid(self):
        source = '''currency USD;
money Base = 1000.00;
account Cash : asset;
period Oct2026 2026-10-01 2026-10-31;
transaction T001 Oct2026 [
maker "ana";
evidence for "INV-0142";
debit to Cash 1120.00;
credit from Sales 1000.00;
vat OutputVAT 12% 1000.00;
]
when Base > 1000.00 and not Base == 0.00 [ show "large"; ] otherwise [ read Base; ]
repeat I 1 3 [ show I; ]
approve T001 checker "ben";
reverse T001 Oct2026;
lock Oct2026;
'''
        _, errors = parse(source)
        self.assertEqual(errors, [])
        tree, _ = parse(source)
        tokens, _ = tokenize(source)
        derivations = format_derivations(tree, tokens)
        self.assertIn("Example 10: Lock", derivations)

    def test_localized_currency_can_omit_code(self):
        source = 'p.currency;\np.show "Hello";'
        tree, errors = parse(source)
        self.assertEqual(errors, [])
        tokens, _ = tokenize(source)
        self.assertIn("OptCode ::= epsilon", format_derivations(tree, tokens))

    def test_expression_precedence_and_associativity_are_encoded(self):
        tree, errors = parse('show 1.00 + 2.00 * 3.00; show 10.00 - 3.00 - 2.00;')
        self.assertEqual(errors, [])
        first, second = tree.data["statements"]
        addition = first.data["value"].data["tree"]
        self.assertEqual(addition.data["op"], "+")
        self.assertEqual(addition.data["right"].data["op"], "*")
        subtraction = second.data["value"].data["tree"]
        self.assertEqual(subtraction.data["op"], "-")
        self.assertEqual(subtraction.data["left"].data["op"], "-")

    def test_derivations_end_at_the_exact_lexical_example(self):
        source = 'show -(2.00 + 3.00) * 4.00 ^ 2;'
        self.assert_both_derivations_reach_source(source)

    def test_derivations_cover_transaction_and_optional_when_branches(self):
        transaction = '''transaction T001 Oct2026 [
maker "ana";
evidence for "INV-1";
debit to Cash 12.00;
credit from Sales 10.00;
vat OutputVAT 12% 10.00;
]'''
        conditional = '''when Amount > 100.00 [ show "large"; ]
otherwise when Amount > 0.00 [ read Amount; ]
otherwise [ show "zero"; ]'''
        self.assert_both_derivations_reach_source(transaction)
        self.assert_both_derivations_reach_source(conditional)

    def test_missing_semicolon_reports_line_and_column(self):
        source = 'money Total = 1000.00\nshow Total;'
        _, errors = parse(source)
        self.assertEqual(errors[0]["line"], 1)
        self.assertEqual(errors[0]["message"], "missing ';' after declaration")
        report = format_errors(errors, source)
        self.assertIn("Line 1, col 22: missing ';' after declaration", report)
        self.assertIn("money Total = 1000.00\n     |                      ^", report)

    def test_transaction_amount_must_be_a_money_literal(self):
        _, errors = parse('transaction T Oct2026 [ debit Cash 1 + 2; ]')
        self.assertTrue(any("money literal" in error["message"] for error in errors))

    def test_repeat_bounds_must_be_whole_number_literals(self):
        _, errors = parse('repeat I Start 5 [ show I; ]')
        self.assertTrue(any("whole-number literal" in error["message"] for error in errors))

if __name__ == "__main__":
    unittest.main()
