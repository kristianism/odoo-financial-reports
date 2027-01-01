# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestPriorPeriodAndClosedYears(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.cash = Account.create({"name": "REG Cash", "code": "100000", "account_type": "asset_cash"})
        cls.capital = cls._equity_account("REG Capital Stock", "300000", "share_capital")
        cls.retained = cls._equity_account("REG Retained Earnings", "300002", "retained_earnings")
        cls.revenue = Account.create({"name": "REG Revenue", "code": "400100", "account_type": "income"})

    def _seed_simple(self):
        # opening retained 1000, capital 5000 dated 2025; a 2026 dividend 100 and adjustment 150
        self._post_move(date(2025, 2, 1), [(self.cash, 5000, 0, "capital"), (self.capital, 0, 5000, "capital")])
        self._post_move(date(2025, 3, 1), [(self.cash, 1000, 0, "ret"), (self.retained, 0, 1000, "ret")])
        self._post_move(date(2026, 2, 1), [(self.retained, 100, 0, "div"), (self.cash, 0, 100, "div")])
        adjustment = self._post_move(
            date(2026, 2, 15), [(self.retained, 150, 0, "adj"), (self.cash, 0, 150, "adj")]
        )
        self.env["report.prior.period.adjustment"].create(
            {
                "name": "PYA-2",
                "company_id": self.company.id,
                "move_id": adjustment.id,
                "affected_date_from": date(2025, 1, 1),
                "affected_date_to": date(2025, 12, 31),
                "restated_opening": True,
            }
        )
        return adjustment

    def test_register_total_equals_sce_restatement_column_and_equity_movement(self):
        self._seed_simple()
        effects, total = self.env["report.prior.period.adjustment"].get_period_effects(
            self.company, date(2026, 1, 1), date(2026, 3, 31)
        )
        self.assertEqual(total, Decimal("-150.00"))
        self.assertEqual(effects["retained_earnings"], Decimal("-150.00"))
        wizard = self.env["report.sce.wizard"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        wizard.action_generate()
        adjustment_row = wizard.line_ids.filtered(lambda line: line.code == "prior_period_adjustment")
        self.assertAlmostEqual(adjustment_row.total, -150.0)
        self.assertAlmostEqual(adjustment_row.total, float(total))
        # equity movement not routed through the P&L in the period = adjustment + distribution (-250)
        balances = self.env["report.financial.balance"].get_account_balances(wizard)
        equity_accounts = ("equity", "equity_unaffected")
        equity_movement_display = -sum(
            (row["movement"] for row in balances if row["account_type"] in equity_accounts), Decimal("0")
        )
        self.assertEqual(equity_movement_display, Decimal("-250.00"))
        self.assertEqual(equity_movement_display, Decimal("-150.00") + Decimal("-100.00"))

    def test_two_years_one_closed_computes_retained_earnings_without_double_counting(self):
        self._post_move(date(2024, 5, 1), [(self.cash, 1000, 0, "open"), (self.retained, 0, 1000, "open")])
        self._post_move(date(2025, 6, 1), [(self.retained, 300, 0, "div"), (self.cash, 0, 300, "div")])
        year_2024 = self.env["report.closed.year"].create(
            {
                "name": "FY2024",
                "company_id": self.company.id,
                "date_from": date(2024, 1, 1),
                "date_to": date(2024, 12, 31),
            }
        )
        year_2024.action_close_year()
        self.env["report.closed.year"].create(
            {
                "name": "FY2025",
                "company_id": self.company.id,
                "date_from": date(2025, 1, 1),
                "date_to": date(2025, 12, 31),
            }
        )
        computed = self.env["report.closed.year"].get_retained_earnings(self.company)
        self.assertEqual(computed["date"], date(2024, 12, 31))
        # balance at the closed year end is 1000: the 2025 movement is not added a second time
        self.assertEqual(computed["amount"], Decimal("1000.00"))
        self.assertNotEqual(computed["amount"], Decimal("700.00"))
        self.assertNotEqual(computed["amount"], Decimal("1700.00"))
        # asking as at end of 2025 still resolves the latest closed year (2024)
        computed_2025 = self.env["report.closed.year"].get_retained_earnings(self.company, date(2025, 12, 31))
        self.assertEqual(computed_2025["amount"], Decimal("1000.00"))

    def test_closing_a_year_creates_no_journal_entry(self):
        self._post_move(date(2024, 5, 1), [(self.cash, 1000, 0, "open"), (self.retained, 0, 1000, "open")])
        moves_before = self.env["account.move"].search([])
        before_count = len(moves_before)
        year = self.env["report.closed.year"].create(
            {
                "name": "FY2024",
                "company_id": self.company.id,
                "date_from": date(2024, 1, 1),
                "date_to": date(2024, 12, 31),
            }
        )
        year.action_close_year()
        self.assertEqual(year.state, "closed")
        self.env["report.closed.year"].get_retained_earnings(self.company)
        moves_after = self.env["account.move"].search([])
        self.assertEqual(len(moves_after), before_count)
        self.assertFalse(moves_after - moves_before)
        # no closing entry with a closing reference was created
        self.assertFalse(moves_after.filtered(lambda m: "clos" in (m.ref or "").lower()))

    def test_closed_year_classes_feed_the_sce_opening(self):
        self._seed_simple()
        closed = self.env["report.closed.year"].create(
            {
                "name": "FY2025",
                "company_id": self.company.id,
                "date_from": date(2025, 1, 1),
                "date_to": date(2025, 12, 31),
            }
        )
        closed.action_close_year()
        classes = self.env["report.closed.year"].get_retained_earnings_classes(self.company)["classes"]
        self.assertEqual(classes["share_capital"], Decimal("5000.00"))
        self.assertEqual(classes["retained_earnings"], Decimal("1000.00"))
        wizard = self.env["report.sce.wizard"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        wizard.action_generate()
        opening = wizard.line_ids.filtered(lambda line: line.code == "opening_as_reported")
        self.assertAlmostEqual(opening.share_capital, float(classes["share_capital"]))
        self.assertAlmostEqual(opening.retained_earnings, float(classes["retained_earnings"]))
