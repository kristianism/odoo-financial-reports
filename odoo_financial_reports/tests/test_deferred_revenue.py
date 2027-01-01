# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestDeferredRevenue(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.deferred = Account.create(
            {"name": "DR Contract Liability", "code": "239900", "account_type": "liability_current"}
        )

    def _register(self, **kw):
        vals = {
            "name": "DEF-1",
            "company_id": self.company.id,
            "gl_account_id": self.deferred.id,
            "revenue_account_id": self.income_account.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "total_amount": 1200.0,
            "as_of_date": date(2026, 1, 31),
        }
        vals.update(kw)
        return self.env["report.deferred.revenue"].create(vals)

    def test_register_balance_equals_contract_liability_gl_zero_difference(self):
        source = self._post_move(
            date(2025, 12, 31),
            [(self.asset_account, 1200, 0, "advance"), (self.deferred, 0, 1200, "advance")],
        )
        register = self._register(source_move_id=source.id)
        self.assertEqual(register.tie_state, "pass")
        self.assertEqual(register.tie_difference, 0.0)
        self.assertAlmostEqual(register.register_balance, 1200.0)
        self.assertAlmostEqual(register.gl_balance, 1200.0)
        self.assertEqual(register.line_ids[0].source_document_id, f"account.move,{source.id}")
        # book the first monthly release (400 on 2026-02-01) and re-test at 2026-02-15
        self._post_move(
            date(2026, 2, 1),
            [(self.deferred, 400, 0, "release"), (self.income_account, 0, 400, "release")],
        )
        register.write({"as_of_date": date(2026, 2, 15)})
        self.assertEqual(register.tie_state, "pass")
        self.assertEqual(register.tie_difference, 0.0)
        self.assertAlmostEqual(register.register_balance, 800.0)
        self.assertAlmostEqual(register.gl_balance, 800.0)

    def test_releases_equal_revenue_recognised_from_deferral_for_the_period(self):
        source = self._post_move(
            date(2025, 12, 31),
            [(self.asset_account, 1200, 0, "advance"), (self.deferred, 0, 1200, "advance")],
        )
        register = self._register(source_move_id=source.id)
        self._post_move(
            date(2026, 2, 1),
            [(self.deferred, 400, 0, "release"), (self.income_account, 0, 400, "release")],
        )
        releases_feb = register.get_release_total(date(2026, 2, 1), date(2026, 2, 28))
        self.assertEqual(releases_feb, Decimal("400.00"))
        options = self.env["report.financial.options"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 2, 1),
                "date_to": date(2026, 2, 28),
            }
        )
        rows = self.env["report.financial.balance"].get_account_balances(options)
        revenue_row = next(row for row in rows if row["account_id"] == self.income_account.id)
        recognised_from_deferral = -revenue_row["movement"]
        self.assertEqual(recognised_from_deferral, Decimal("400.00"))
        self.assertEqual(releases_feb - recognised_from_deferral, Decimal("0.00"))
        # all releases equal the contract amount
        self.assertEqual(
            register.get_release_total(date(2026, 1, 1), date(2026, 12, 31)), Decimal("1200.00")
        )

    def test_mid_period_start_first_release_lands_in_the_correct_month(self):
        register = self._register(date_from=date(2026, 1, 15), date_to=date(2026, 3, 31), total_amount=1200.0)
        self.assertEqual(len(register.line_ids), 3)
        first = register.line_ids[0]
        self.assertEqual(first.period_start, date(2026, 1, 15))
        self.assertEqual(first.period_end, date(2026, 1, 31))
        self.assertEqual(first.release_date, date(2026, 2, 1))
        self.assertEqual(first.release_date.month, 2)
        self.assertAlmostEqual(first.amount, 400.0)
        self.assertEqual(
            [line.release_date for line in register.line_ids],
            [date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)],
        )
        for line in register.line_ids:
            self.assertEqual(line.release_date.day, 1)

    def test_register_refuses_non_liability_gl_and_non_income_revenue_account(self):
        with self.assertRaises(ValidationError):
            self._register(gl_account_id=self.asset_account.id)
        with self.assertRaises(ValidationError):
            self._register(revenue_account_id=self.expense_account.id)
