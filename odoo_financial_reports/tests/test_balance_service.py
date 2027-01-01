# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestBalanceService(FinancialReportCase):
    def setUp(self):
        super().setUp()
        self.service = self.env["report.financial.balance"]

    def test_mode_is_derived_from_account_type(self):
        self.assertEqual(self.service.get_mode("asset_cash"), "as_of")
        self.assertEqual(self.service.get_mode("equity"), "as_of")
        self.assertEqual(self.service.get_mode("income"), "movement")
        self.assertEqual(self.service.get_mode("expense"), "movement")
        self.assertFalse(self.service.get_mode("off_balance"))

    def test_as_of_account_reports_opening_movement_closing(self):
        self._post_move(
            date(2025, 12, 31),
            [(self.asset_account, 500, 0, "open"), (self.equity_account, 0, 500, "open")],
        )
        self._post_move(
            date(2026, 2, 1),
            [(self.asset_account, 200, 0, "sale"), (self.income_account, 0, 200, "sale")],
        )
        rows = self._rows_by_account(self._options())
        bank = rows[self.asset_account.id]
        self.assertEqual(bank["mode"], "as_of")
        self.assertEqual(bank["opening"], Decimal("500.00"))
        self.assertEqual(bank["movement"], Decimal("200.00"))
        self.assertEqual(bank["closing"], Decimal("700.00"))

    def test_movement_account_closes_at_period_movement(self):
        self._post_move(
            date(2025, 12, 31),
            [(self.asset_account, 500, 0, "open"), (self.income_account, 0, 500, "prior income")],
        )
        self._post_move(
            date(2026, 2, 1),
            [(self.asset_account, 200, 0, "sale"), (self.income_account, 0, 200, "sale")],
        )
        rows = self._rows_by_account(self._options())
        income = rows[self.income_account.id]
        self.assertEqual(income["mode"], "movement")
        self.assertEqual(income["opening"], Decimal("0"))
        self.assertEqual(income["movement"], Decimal("-200.00"))
        self.assertEqual(income["closing"], Decimal("-200.00"))

    def test_drafts_excluded_by_default_and_included_when_asked(self):
        self._post_move(
            date(2026, 2, 1),
            [(self.asset_account, 100, 0, "draft"), (self.income_account, 0, 100, "draft")],
            post=False,
        )
        rows = self._rows_by_account(self._options())
        self.assertNotIn(self.asset_account.id, rows)
        rows_all = self._rows_by_account(self._options(posted_only=False))
        self.assertEqual(rows_all[self.asset_account.id]["movement"], Decimal("100.00"))

    def test_company_filter_is_applied_at_query_level(self):
        company2 = self.env["res.company"].create({"name": "FR Second Company"})
        self.env.user.write({"company_ids": [(4, company2.id)]})
        journal2 = (
            self.env["account.journal"]
            .with_company(company2)
            .create({"name": "FR Second Journal", "code": "FRT2", "type": "general", "company_id": company2.id})
        )
        Account2 = self.env["account.account"].with_company(company2)
        bank2 = Account2.create({"name": "FR Second Bank", "code": "FRT1000", "account_type": "asset_cash"})
        equity2 = Account2.create({"name": "FR Second Equity", "code": "FRT3000", "account_type": "equity"})
        self._post_move(
            date(2026, 2, 1),
            [(bank2, 900, 0, "c2"), (equity2, 0, 900, "c2")],
            company=company2,
            journal=journal2,
        )

        rows_c1 = self._rows_by_account(self._options())
        self.assertNotIn(bank2.id, rows_c1)
        self.assertNotIn(self.asset_account.id, rows_c1)

        rows_c2 = self._rows_by_account(self._options(company_id=company2.id))
        self.assertIn(bank2.id, rows_c2)
        self.assertNotIn(self.asset_account.id, rows_c2)
        self.assertEqual(rows_c2[bank2.id]["closing"], Decimal("900.00"))

    def test_off_balance_accounts_are_excluded_by_rule(self):
        Account = self.env["account.account"].with_company(self.company)
        off_a = Account.create({"name": "FR Off A", "code": "FRT9001", "account_type": "off_balance"})
        off_b = Account.create({"name": "FR Off B", "code": "FRT9002", "account_type": "off_balance"})
        # a move between off-balance accounts must not appear in the service rows
        move = self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": self.journal.id,
                "date": date(2026, 2, 1),
                "line_ids": [
                    (0, 0, {"account_id": off_a.id, "debit": 100, "credit": 0, "name": "off"}),
                    (0, 0, {"account_id": off_b.id, "debit": 0, "credit": 100, "name": "off"}),
                ],
            }
        )
        move.action_post()
        rows = self._rows_by_account(self._options())
        self.assertNotIn(off_a.id, rows)
        self.assertNotIn(off_b.id, rows)

    def test_row_ordering_is_deterministic(self):
        self._post_move(
            date(2026, 2, 1),
            [(self.asset_account, 500, 0, "sale"), (self.income_account, 0, 500, "sale")],
        )
        first = [(r["account_id"], r["code"]) for r in self.service.get_account_balances(self._options())]
        second = [(r["account_id"], r["code"]) for r in self.service.get_account_balances(self._options())]
        self.assertEqual(first, second)
        codes = [code for _id, code in first]
        self.assertEqual(codes, sorted(codes))

    def test_type_totals_sum_accounts(self):
        self._post_move(
            date(2026, 2, 1),
            [(self.asset_account, 500, 0, "sale"), (self.income_account, 0, 500, "sale")],
        )
        totals = self.service.get_type_totals(self._options())
        self.assertEqual(totals["asset_cash"]["closing"], Decimal("500.00"))
        self.assertEqual(totals["income"]["closing"], Decimal("-500.00"))
