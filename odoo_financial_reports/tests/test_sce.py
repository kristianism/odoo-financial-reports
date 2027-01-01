# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date, timedelta
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestSce(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.cash = Account.create({"name": "SCE Cash", "code": "100000", "account_type": "asset_cash"})
        cls.capital = cls._equity_account("SCE Capital Stock", "300000", "share_capital")
        cls.apic = cls._equity_account("SCE APIC", "300001", "share_premium")
        cls.retained = cls._equity_account("SCE Retained Earnings", "300002", "retained_earnings")
        cls.payable = Account.create(
            {"name": "SCE Payable", "code": "200000", "account_type": "liability_payable", "reconcile": True}
        )
        cls.revenue = Account.create({"name": "SCE Revenue", "code": "400100", "account_type": "income"})
        cls.expense = Account.create({"name": "SCE Expense", "code": "500100", "account_type": "expense"})

    def _wizard(self, **kw):
        vals = {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        vals.update(kw)
        return self.env["report.sce.wizard"].create(vals)

    def _seed(self):
        # opening at 2026-01-01: capital 5000, retained 1000
        self._post_move(date(2025, 2, 1), [(self.cash, 5000, 0, "capital"), (self.capital, 0, 5000, "capital")])
        self._post_move(date(2025, 3, 1), [(self.cash, 1000, 0, "ret"), (self.retained, 0, 1000, "ret")])
        # period: revenue 800, expense 300, dividend 400, prior-period adjustment 200
        self._post_move(date(2026, 2, 1), [(self.cash, 800, 0, "rev"), (self.revenue, 0, 800, "rev")])
        self._post_move(date(2026, 2, 10), [(self.expense, 300, 0, "exp"), (self.cash, 0, 300, "exp")])
        self._post_move(date(2026, 3, 1), [(self.retained, 400, 0, "div"), (self.cash, 0, 400, "div")])
        adjustment = self._post_move(
            date(2026, 3, 15), [(self.retained, 200, 0, "adj"), (self.payable, 0, 200, "adj")]
        )
        self.env["report.prior.period.adjustment"].create(
            {
                "name": "PYA-1",
                "company_id": self.company.id,
                "move_id": adjustment.id,
                "affected_date_from": date(2025, 1, 1),
                "affected_date_to": date(2025, 12, 31),
                "restated_opening": True,
            }
        )
        return adjustment

    def test_rows_and_closing_ties_to_balance_sheet_per_class(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        rows = {line.code: line for line in wizard.line_ids}
        self.assertEqual([line.code for line in wizard.line_ids], [
            "opening_as_reported", "prior_period_adjustment", "restated_opening",
            "net_income", "dividends", "transfers", "closing",
        ])
        self.assertAlmostEqual(rows["opening_as_reported"].share_capital, 5000.0)
        self.assertAlmostEqual(rows["opening_as_reported"].retained_earnings, 1000.0)
        self.assertAlmostEqual(rows["prior_period_adjustment"].retained_earnings, -200.0)
        self.assertAlmostEqual(rows["prior_period_adjustment"].total, -200.0)
        self.assertAlmostEqual(rows["restated_opening"].retained_earnings, 800.0)
        self.assertAlmostEqual(rows["net_income"].retained_earnings, 500.0)
        self.assertAlmostEqual(rows["dividends"].retained_earnings, -400.0)
        self.assertAlmostEqual(rows["transfers"].retained_earnings, 0.0)
        self.assertAlmostEqual(rows["closing"].share_capital, 5000.0)
        self.assertAlmostEqual(rows["closing"].share_premium, 0.0)
        self.assertAlmostEqual(rows["closing"].retained_earnings, 900.0)
        self.assertAlmostEqual(rows["closing"].other_equity, 0.0)
        self.assertAlmostEqual(rows["closing"].total, 5900.0)
        self.assertEqual(len(wizard.assertion_ids), 5)
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
            self.assertEqual(assertion.difference, 0.0)
        retained_assertion = wizard.assertion_ids.filtered(lambda a: "Closing Retained earnings" in a.name)
        self.assertEqual(len(retained_assertion), 1)
        self.assertAlmostEqual(retained_assertion.expected, 900.0)
        self.assertAlmostEqual(retained_assertion.actual, 900.0)

    def test_register_total_equals_restatement_column(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        rows = {line.code: line for line in wizard.line_ids}
        effects, total = self.env["report.prior.period.adjustment"].get_period_effects(
            self.company, date(2026, 1, 1), date(2026, 3, 31)
        )
        self.assertEqual(total, Decimal("-200.00"))
        self.assertEqual(effects["retained_earnings"], Decimal("-200.00"))
        self.assertAlmostEqual(rows["prior_period_adjustment"].total, float(total))
        register_assertion = wizard.assertion_ids.filtered(lambda a: "register total" in a.name)
        self.assertEqual(register_assertion.state, "pass")
        self.assertAlmostEqual(register_assertion.expected, -200.0)
        self.assertAlmostEqual(register_assertion.actual, -200.0)

    def test_opening_equals_prior_year_closing(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        opening_row = wizard.line_ids.filtered(lambda line: line.code == "opening_as_reported")
        prior_closing = wizard._equity_balances(date(2026, 1, 1) - timedelta(days=1))
        for key in ("share_capital", "share_premium", "retained_earnings", "other_equity"):
            self.assertAlmostEqual(getattr(opening_row, key), float(prior_closing[key]))
        self.assertAlmostEqual(opening_row.share_capital, 5000.0)
        self.assertAlmostEqual(opening_row.retained_earnings, 1000.0)

    def test_dividend_entry_moves_the_closing_column(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        before = wizard.line_ids.filtered(lambda line: line.code == "closing")
        self.assertAlmostEqual(before.retained_earnings, 900.0)
        self._post_move(date(2026, 3, 20), [(self.retained, 100, 0, "div2"), (self.cash, 0, 100, "div2")])
        wizard.action_generate()
        after = wizard.line_ids.filtered(lambda line: line.code == "closing")
        self.assertAlmostEqual(after.retained_earnings, 800.0)
        dividends_after = wizard.line_ids.filtered(lambda line: line.code == "dividends")
        self.assertAlmostEqual(dividends_after.retained_earnings, -500.0)
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
