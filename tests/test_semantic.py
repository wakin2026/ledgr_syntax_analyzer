import unittest

from ledgr_semantic import analyze

SETUP = '''currency USD;
account Cash : asset;
account Sales : income;
account OutputVAT : liability;
period Oct2026 2026-10-01 2026-10-31;
period Nov2026 2026-11-01 2026-11-30;
'''
T001 = '''transaction T001 Oct2026 [
  maker "ana";
  evidence "INV-0142";
  debit Cash 1120.00;
  credit Sales 1000.00;
  vat OutputVAT 12% 1000.00;
]
'''


def codes(source):
    """[(line, code)] of every error, e.g. [(7, 'E04')]."""
    _, _, errors, _ = analyze(source)
    return [(e["line"], e["message"].split()[0]) for e in errors]


class ValidPrograms(unittest.TestCase):
    """The programs from the proposal must pass every rule."""

    def assert_valid(self, source):
        _, _, errors, syntax_ok = analyze(source)
        self.assertTrue(syntax_ok)
        self.assertEqual(errors, [])

    def test_standard_form_program(self):
        self.assert_valid(SETUP + T001 + 'approve T001 checker "ben";\nreverse T001 Nov2026;\nlock Oct2026;')

    def test_localized_form_program(self):
        self.assert_valid('''p.account Cash : asset;
p.account Sales : income;
p.account OutputVAT : liability;
p.period for Oct2026 2026-10-01 2026-10-31;
p.transaction T001 Oct2026 [
  p.maker "ana";
  p.evidence for "OR-0142";
  p.debit to Cash 1120.00;
  p.credit from Sales 1000.00;
  p.vat OutputVAT 1000.00;
]
p.approve T001 p.checker "ben";
p.lock Oct2026;''')

    def test_expressions_conditions_and_loops(self):
        self.assert_valid('''money Base = 1000.00;
money Factor = 2.00;
money Total;
Total = (Base + 3.00) * Factor / 24.00;
money Amount = 1500.00;
money Discount;
when Amount >= 5000.00 [ Discount = Amount * 0.10; ]
otherwise when Amount >= 1000.00 [ Discount = Amount * 0.05; ]
otherwise [ Discount = 0.00; ]
repeat Month 1 2 [ repeat Week 1 3 [ show Month * 10 + Week; ] ]
date Due = 2026-10-31;
text Owner = "ana";
when Due < 2026-11-01 and Owner == "ana" [ show not (Due < 2026-10-01); ]
read Amount;''')

    def test_block_variables_may_reuse_a_name_in_another_block(self):
        self.assert_valid('money A = 1.00;\nwhen A > 0.00 [ money X = 1.00; ] otherwise [ money X = 2.00; ]')


class Rules(unittest.TestCase):
    def test_E01_unbalanced(self):
        self.assertEqual(codes(SETUP + 'transaction T2 Oct2026 [ maker "a"; evidence "e"; '
                               'debit Cash 1000.00; credit Sales 900.00; ]'), [(7, "E01")])

    def test_E01_counts_vat_as_a_credit(self):
        self.assertEqual(codes(SETUP + 'transaction T2 Oct2026 [ maker "a"; evidence "e"; '
                               'debit Cash 1000.00; credit Sales 1000.00; vat OutputVAT 12% 1000.00; ]'),
                         [(7, "E01")])

    def test_E02_checker_is_maker(self):
        self.assertEqual(codes(SETUP + T001 + 'approve T001 checker "ana";'), [(14, "E02")])

    def test_E03_posting_after_lock(self):
        self.assertEqual(codes(SETUP + 'lock Oct2026;\n' + T001), [(8, "E03")])

    def test_E03_reverse_into_locked_period(self):
        self.assertEqual(codes(SETUP + T001 + 'lock Nov2026;\nreverse T001 Nov2026;'), [(15, "E03")])

    def test_E03_conditional_lock_is_not_certain(self):
        self.assertEqual(codes(SETUP + 'money A = 1.00;\nwhen A > 0.00 [ lock Oct2026; ]\n' + T001), [])

    def test_E04_no_evidence(self):
        self.assertEqual(codes(SETUP + 'transaction T2 Oct2026 [ maker "a"; debit Cash 1.00; credit Sales 1.00; ]'),
                         [(7, "E04")])

    def test_E06_unknown_account(self):
        self.assertEqual(codes(SETUP + 'transaction T2 Oct2026 [ maker "a"; evidence "e"; '
                               'debit Bank 1.00; credit Sales 1.00; ]'), [(7, "E06")])

    def test_E07_standard_form_needs_currency(self):
        self.assertEqual(codes('account Cash : asset;'), [(1, "E07")])
        self.assertEqual(codes('p.account Cash : asset;'), [])
        self.assertEqual(codes('money A = 1.00;\nshow A;'), [])

    def test_E08_unknown_period(self):
        self.assertEqual(codes('currency USD;\nlock Dec2026;'), [(2, "E08")])

    def test_E09_unknown_transaction(self):
        self.assertEqual(codes(SETUP + 'approve T404 checker "ben";'), [(7, "E09")])

    def test_E10_unknown_variable(self):
        self.assertEqual(codes('show Base;\nTotal = 1;\nread Amount;\nrepeat I 1 2 [ ]\nshow I;'),
                         [(1, "E10"), (2, "E10"), (3, "E10"), (5, "E10")])

    def test_E11_declared_twice(self):
        self.assertEqual(codes('money Fee;\nmoney Fee;\ncurrency USD;\ncurrency PHP;'), [(2, "E11"), (4, "E11")])

    def test_E12_maker_line(self):
        self.assertEqual(codes(SETUP + 'transaction T2 Oct2026 [ evidence "e"; debit Cash 1.00; credit Sales 1.00; ]'),
                         [(7, "E12")])

    def test_E13_dates(self):
        self.assertEqual(codes('currency USD;\nperiod P 2026-02-01 2026-02-30;\nperiod Q 2026-10-31 2026-10-01;'),
                         [(2, "E13"), (3, "E13")])

    def test_E14_type_mismatch(self):
        self.assertEqual(codes('money Total = "abc";\ncount Qty = 1.50;\nwhen Total [ ]\nshow "a" + 1;'),
                         [(1, "E14"), (2, "E14"), (3, "E14"), (4, "E14")])
        self.assertEqual(codes('money M = 5;\nmoney N = (1000 + 120.50) * 2 ^ 2 / 4 - 10;'), [])

    def test_names_in_broken_statements_are_not_reported_as_unknown(self):
        # The period line has a syntax error, so Oct2026 must not also be "unknown".
        _, _, errors, _ = analyze('currency USD;\naccount Cash : asset;\nperiod Oct2026 2026-10-01 to 2026-10-31;\n'
                                  'transaction T1 Oct2026 [ maker "a"; evidence "e"; debit Cash 1.00; credit Cash 1.00; ]')
        self.assertEqual([e["line"] for e in errors], [3])


if __name__ == "__main__":
    unittest.main()
