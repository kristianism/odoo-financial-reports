# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestBalanceSheet(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        # synthetic chart with chart-like codes so the equity split prefixes match
        cls.cash = Account.create({"name": "BS Cash", "code": "100100", "account_type": "asset_cash"})
        cls.payable = Account.create(
            {"name": "BS Payable", "code": "200100", "account_type": "liability_payable", "reconcile": True}
        )
        cls.capital = cls._equity_account("BS Capital Stock", "300000", "share_capital")
        cls.apic = cls._equity_account("BS APIC", "300001", "share_premium")
        cls.retained = cls._equity_account("BS Retained Earnings", "300002", "retained_earnings")
        cls.revenue = Account.create({"name": "BS Revenue", "code": "400100", "account_type": "income"})
        cls.expense = Account.create({"name": "BS Expense", "code": "500100", "account_type": "expense"})
        cls.bs_definition = cls.env.ref("odoo_financial_reports.statement_definition_balance_sheet")

    def _wizard(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 3, 1),
            "date_to": date(2026, 3, 31),
            "definition_id": self.bs_definition.id,
        }
        vals.update(kw)
        return self.env["report.statement.wizard"].create(vals)

    def _seed(self):
        # prior-year balances as at 2025-03-31: capital 5000, retained 1000, cash 6000
        self._post_move(date(2025, 2, 1), [(self.cash, 5000, 0, "capital"), (self.capital, 0, 5000, "capital")])
        self._post_move(date(2025, 2, 1), [(self.cash, 1000, 0, "retained"), (self.retained, 0, 1000, "retained")])
        # current period: revenue 800, cash expense 300, expense on account 200
        self._post_move(date(2026, 3, 10), [(self.cash, 800, 0, "rev"), (self.revenue, 0, 800, "rev")])
        self._post_move(date(2026, 3, 15), [(self.expense, 300, 0, "exp"), (self.cash, 0, 300, "exp")])
        self._post_move(date(2026, 3, 20), [(self.expense, 200, 0, "bill"), (self.payable, 0, 200, "bill")])

    def test_balance_sheet_definition_loaded(self):
        self.assertEqual(self.bs_definition.statement_type, "balance_sheet")
        self.assertTrue(self.bs_definition.is_statutory)
        codes = {row.code for row in self.bs_definition.line_ids}
        for expected in (
            "share_capital",
            "additional_paid_in_capital",
            "retained_earnings",
            "other_equity",
            "current_year_result",
            "total_equity",
        ):
            self.assertIn(expected, codes)

    def test_columns_as_of_and_prior_year(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        rows = {line.code: line for line in wizard.line_ids}
        self.assertAlmostEqual(rows["cash"].mtd, 6500.0)
        self.assertAlmostEqual(rows["cash"].prior_mtd, 6000.0)
        self.assertAlmostEqual(rows["total_assets"].mtd, 6500.0)
        self.assertAlmostEqual(rows["total_assets"].prior_mtd, 6000.0)
        self.assertAlmostEqual(rows["total_liabilities"].mtd, 200.0)
        self.assertAlmostEqual(rows["total_liabilities"].prior_mtd, 0.0)
        self.assertAlmostEqual(rows["share_capital"].mtd, 5000.0)
        self.assertAlmostEqual(rows["additional_paid_in_capital"].mtd, 0.0)
        self.assertAlmostEqual(rows["retained_earnings"].mtd, 1000.0)
        self.assertAlmostEqual(rows["other_equity"].mtd, 0.0)
        self.assertAlmostEqual(rows["current_year_result"].mtd, 300.0)
        self.assertAlmostEqual(rows["current_year_result"].prior_mtd, 0.0)
        self.assertAlmostEqual(rows["total_equity"].mtd, 6300.0)
        self.assertAlmostEqual(rows["total_equity"].prior_mtd, 6000.0)
        self.assertAlmostEqual(rows["total_liabilities_and_equity"].mtd, 6500.0)

    def test_a_equals_l_plus_e_assertion_passes_at_every_column_date(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        self.assertEqual(len(wizard.assertion_ids), 2)
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
            self.assertEqual(assertion.difference, 0.0)
        current = wizard.assertion_ids.filtered(lambda a: "2026-03-31" in a.name)
        prior = wizard.assertion_ids.filtered(lambda a: "2025-03-31" in a.name)
        self.assertAlmostEqual(current.expected, 6500.0)
        self.assertAlmostEqual(current.actual, 6500.0)
        self.assertAlmostEqual(prior.expected, 6000.0)
        self.assertAlmostEqual(prior.actual, 6000.0)

    def test_current_year_result_is_computed_from_income_and_expense_accounts(self):
        self._seed()
        # an equity-only decision (dividend) moves capital and cash but must not move the current-year result
        self._post_move(date(2026, 3, 25), [(self.capital, 500, 0, "div"), (self.cash, 0, 500, "div")])
        wizard = self._wizard()
        wizard.action_generate()
        rows = {line.code: line for line in wizard.line_ids}
        self.assertAlmostEqual(rows["current_year_result"].mtd, 300.0)
        self.assertAlmostEqual(rows["share_capital"].mtd, 4500.0)
        self.assertAlmostEqual(rows["total_equity"].mtd, 5800.0)
        result_row = self.bs_definition.line_ids.filtered(lambda r: r.code == "current_year_result")
        self.assertEqual(result_row.line_type, "computed")
        self.assertIn("income_ledger", result_row.formula)
        self.assertIn("expense_ledger", result_row.formula)
        hidden = self.bs_definition.line_ids.filtered(lambda r: r.code in ("income_ledger", "expense_ledger"))
        self.assertEqual({r.code for r in hidden}, {"income_ledger", "expense_ledger"})
        self.assertTrue(all(r.hidden for r in hidden))
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")

    def test_lines_trace_to_account_types_not_hardcoded_codes(self):
        split_codes = {"share_capital", "additional_paid_in_capital", "retained_earnings"}
        for row in self.bs_definition.line_ids.filtered(lambda r: r.line_type == "account_type"):
            self.assertTrue(row.account_types.strip(), row.code)
            self.assertFalse(row.account_prefixes, row.code)
            if row.code in split_codes:
                self.assertTrue(row.equity_class, row.code)
        self.assertNotIn("account_id", self.env["report.statement.definition.line"]._fields)

    def test_broken_account_type_mapping_makes_the_assertion_fail(self):
        self._seed()
        # break the chart mapping: the cash row stops selecting asset_cash accounts
        cash_row = self.bs_definition.line_ids.filtered(lambda r: r.code == "cash")
        cash_row.account_types = "asset_current"
        wizard = self._wizard()
        wizard.action_generate()
        failed = wizard.assertion_ids.filtered(lambda a: a.state == "fail")
        self.assertTrue(failed)
        current = failed.filtered(lambda a: "2026-03-31" in a.name)
        self.assertAlmostEqual(abs(current.difference), 6500.0)
