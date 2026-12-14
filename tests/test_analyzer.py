import os
import unittest

from ledgr_analyzer import format_errors, report
from ledgr_derivation import format_derivations, format_parse_trees
from ledgr_lexer import tokenize
from ledgr_parser_statement import parse

EXAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")


def derivation_blocks(text):
    """(leftmost, rightmost) derivation lines of the first example in the output."""
    left = text.split("Leftmost derivation:\n", 1)[1].split("\n\nRightmost derivation:", 1)[0]
    right = text.split("Rightmost derivation:\n", 1)[1].split("\n\n", 1)[0]
    return left.splitlines(), right.splitlines()


class AnalyzerTests(unittest.TestCase):
    def assert_both_derivations_reach_source(self, source):
        tree, errors = parse(source)
        self.assertEqual(errors, [])
        tokens, _ = tokenize(source)
        target = " ".join(token.lexeme for token in tokens)
        derivations = format_derivations(tree, tokens)
        for derivation in derivation_blocks(derivations):
            final = derivation[-1].split("    [", 1)[0]
            self.assertEqual(final.removeprefix("=> "), target)
        self.assertIn("build the same parse tree", derivations)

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
        derivations = format_derivations(tree, tokens)
        self.assertIn("OptCode ::= ε", derivations)
        # A short program also gets a derivation from <Program> (overall structure).
        self.assertIn("<Program>\n=> <StmtList>    [Program ::= StmtList]", derivations)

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
        self.assert_both_derivations_reach_source('show -(2.00 + 3.00) * 4.00 ^ 2;')

    def test_operators_go_through_their_own_nonterminal(self):
        tree, _ = parse('show Amount > 1000.00;')
        tokens, _ = tokenize('show Amount > 1000.00;')
        derivations = format_derivations(tree, tokens)
        self.assertIn("[RelExpr ::= RelExpr RelOp AddExpr]", derivations)
        self.assertIn("[RelOp ::= >]", derivations)
        self.assertIn("<RelExpr> <RelOp> <AddExpr>", derivations)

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

    def test_parse_tree_is_drawn(self):
        tree, _ = parse('count Line = 1;')
        tokens, _ = tokenize('count Line = 1;')
        drawn = format_parse_trees(tree, tokens)
        self.assertIn("<VarDecl>", drawn)
        self.assertIn("<COUNT_LITERAL>", drawn)
        self.assertTrue(drawn.rstrip().endswith("└─ ;"))

    def test_missing_semicolon_reports_line_and_column(self):
        source = 'money Total = 1000.00\nshow Total;'
        _, errors = parse(source)
        self.assertEqual(errors[0]["line"], 1)
        self.assertEqual(errors[0]["message"], "missing ';' after declaration")
        report_text = format_errors(errors, source)
        self.assertIn("Line 1, col 22: missing ';' after declaration", report_text)
        self.assertIn("money Total = 1000.00\n     |                      ^", report_text)

    def test_transaction_amount_must_be_a_money_literal(self):
        _, errors = parse('transaction T Oct2026 [ debit Cash 1 + 2; ]')
        self.assertTrue(any("money literal" in error["message"] for error in errors))

    def test_repeat_bounds_must_be_whole_number_literals(self):
        _, errors = parse('repeat I Start 5 [ show I; ]')
        self.assertTrue(any("whole-number literal" in error["message"] for error in errors))

    def test_standard_vat_needs_a_rate(self):
        _, errors = parse('transaction T Oct2026 [ vat OutputVAT 1000.00; ]')
        self.assertEqual(len(errors), 1)
        self.assertIn("VAT rate", errors[0]["message"])
        self.assertEqual((errors[0]["line"], errors[0]["col"]), (1, 39))
        _, errors = parse('p.transaction T Oct2026 [ p.vat OutputVAT 1000.00; ]')
        self.assertEqual(errors, [])


class RecoveryTests(unittest.TestCase):
    """After an error the analyzer must neither invent errors nor hide later ones."""

    def errors(self, source):
        return [(e["line"], e["col"], e["message"]) for e in parse(source)[1]]

    def test_unterminated_text_does_not_blame_the_next_line(self):
        errors = self.errors('Memo = "unterminated;\nCost = 5;')
        self.assertEqual(errors, [(1, 8, "unterminated text literal")])

    def test_next_line_is_still_checked_after_a_lexical_error(self):
        errors = self.errors('Memo = "abc;\nCost = 5 3;')
        self.assertEqual([e[:2] for e in errors], [(1, 8), (2, 10)])

    def test_bad_when_header_skips_its_otherwise_branches(self):
        errors = self.errors('when A = 1 [ show "x"; ]\notherwise [ show "y"; ]\nshow Q Q;')
        self.assertEqual([e[:2] for e in errors], [(1, 8), (3, 8)])

    def test_missing_value_points_at_the_end_of_the_line(self):
        errors = self.errors('money Total =\nshow Total;')
        self.assertEqual(errors, [(1, 14, "missing value after '=' (nothing follows it on line 1)")])

    def test_broken_statement_does_not_swallow_the_next_one(self):
        errors = self.errors('x ! y\nshow 1 1;')
        self.assertIn((2, 8, "missing operator between '1' and '1'"), errors)


class ExampleFileTests(unittest.TestCase):
    def analyze_file(self, name):
        with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
            source = f.read()
        return report(source)

    def test_full_program_is_completely_valid(self):
        status, errors, derivations, trees = self.analyze_file("full_program.ledgr")
        self.assertTrue(status.startswith("Valid program"), errors)

    def test_error_examples_report_every_problem(self):
        expected = {
            "errorexample1.ledgr": ["Line 2, col 27", "Line 13, col 20", "Line 20, col 3",
                                    "Line 21, col 15", "Line 23, col 25", "Line 25, col 11"],
            "errorexample2.ledgr": ["Line 2, col 29", "Line 5, col 1: E04", "Line 10, col 13"],
            "errorexample3.ledgr": ["Line 1, col 1: E07", "Line 3, col 1", "Line 4, col 1",
                                    "Line 5, col 1", "Line 6, col 7", "Line 7, col 10",
                                    "Line 8, col 6", "Line 8, col 11", "Line 9, col 7",
                                    "Line 10, col 8", "Line 11, col 10", "Line 11, col 14",
                                    "Line 12, col 1", "Line 13, col 1"],
        }
        totals = {"errorexample1.ledgr": 6, "errorexample2.ledgr": 3, "errorexample3.ledgr": 15}
        for name, positions in expected.items():
            status, errors, _, _ = self.analyze_file(name)
            self.assertIn("%d errors found." % totals[name], errors)
            reported = [line for line in errors.splitlines() if line.startswith("Line ")]
            for position in positions:
                self.assertTrue(any(line.startswith(position) for line in reported), (name, position))
            self.assertFalse(any(line.startswith("Line 11, col 6") for line in reported), name)


if __name__ == "__main__":
    unittest.main()
