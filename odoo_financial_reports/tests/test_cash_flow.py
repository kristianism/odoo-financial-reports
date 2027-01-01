# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestCashFlow(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.bank1 = Account.create({"name": "CF Bank 1", "code": "100000", "account_type": "asset_cash"})
        cls.bank2 = Account.create({"name": "CF Bank 2", "code": "100001", "account_type": "asset_cash"})
        cls.ppe = Account.create({"name": "CF PPE", "code": "160000", "account_type": "asset_fixed"})
        cls.depreciation = Account.create(
            {"name": "CF Depreciation", "code": "510000", "account_type": "expense_depreciation"}
        )
        cls.loan = Account.create({"name": "CF Loan", "code": "250000", "account_type": "liability_non_current"})
        cls.config = cls.env["report.cash.flow.config"].create(
            {
                "company_id": cls.company.id,
                "account_ids": [(6, 0, [cls.bank1.id, cls.bank2.id])],
            }
        )

    def _wizard(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "config_id": self.config.id,
        }
        vals.update(kw)
        return self.env["report.cash.flow.wizard"].create(vals)

    def _seed_opening(self):
        self._post_move(
            date(2025, 12, 1),
            [(self.bank1, 5000, 0, "capital"), (self.equity_account, 0, 5000, "capital")],
        )

    def _seed_period(self):
        self._post_move(
            date(2026, 2, 1),
            [(self.bank1, 800, 0, "sales"), (self.income_account, 0, 800, "sales")],
        )
        self._post_move(
            date(2026, 2, 10),
            [(self.expense_account, 300, 0, "rent"), (self.bank1, 0, 300, "rent")],
        )
        self._post_move(
            date(2026, 2, 15),
            [(self.ppe, 1000, 0, "purchase"), (self.bank1, 0, 1000, "purchase")],
        )
        self._post_move(
            date(2026, 2, 20),
            [(self.bank1, 2000, 0, "loan"), (self.loan, 0, 2000, "loan")],
        )
        self._post_move(
            date(2026, 2, 28),
            [(self.depreciation, 200, 0, "dep"), (self.ppe, 0, 200, "dep")],
        )

    def test_every_liquidity_line_is_allocated_once_and_sums_to_line_amount(self):
        self._seed_opening()
        self._seed_period()
        engine = self.env["report.cash.flow.engine"]
        wizard = self._wizard()
        data = engine.allocate(wizard, self.config)
        allocations = data["allocations"]
        by_line = {}
        for allocation in allocations:
            key = allocation["liquidity_line_id"]
            by_line[key] = by_line.get(key, Decimal("0")) + allocation["amount"]
        liquidity_ids = data["liquidity_line_ids"]
        self.assertEqual(set(by_line), set(liquidity_ids))
        self.env.cr.execute("SELECT id, balance FROM account_move_line WHERE id = ANY(%s)", (liquidity_ids,))
        for line_id, balance in self.env.cr.fetchall():
            expected = Decimal(str(balance)).quantize(Decimal("0.01"))
            self.assertEqual(by_line[line_id], expected)
            self.assertEqual(by_line[line_id], Decimal(str(balance)).quantize(Decimal("0.01")))

    def test_net_change_equals_closing_less_opening_with_zero_difference(self):
        self._seed_opening()
        self._seed_period()
        engine = self.env["report.cash.flow.engine"]
        wizard = self._wizard()
        cash = engine.get_cash_balances(wizard, self.config)
        self.assertEqual(cash["opening"], Decimal("5000.00"))
        self.assertEqual(cash["closing"], Decimal("6500.00"))
        wizard.action_generate()
        rows = wizard.line_ids.filtered(lambda line: line.view == "indirect")
        summary = {line.code: line for line in rows if line.section == "summary"}
        self.assertAlmostEqual(summary["net_change_cash"].amount, 1500.0)
        self.assertAlmostEqual(summary["opening_cash"].amount, 5000.0)
        self.assertAlmostEqual(summary["closing_cash"].amount, 6500.0)
        self.assertAlmostEqual(summary["net_change_cash"].amount, summary["closing_cash"].amount - summary["opening_cash"].amount)
        self.assertEqual(len(wizard.assertion_ids), 2)
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
            self.assertEqual(assertion.difference, 0.0)
            self.assertAlmostEqual(assertion.expected, 1500.0)
            self.assertAlmostEqual(assertion.actual, 1500.0)
        # direct validation view exists too
        self.assertTrue(any(line.view == "direct" for line in wizard.line_ids))

    def test_investing_shows_gross_additions_not_net_movement(self):
        self._seed_opening()
        self._seed_period()
        engine = self.env["report.cash.flow.engine"]
        wizard = self._wizard()
        data = engine.allocate(wizard, self.config)
        investing = [a for a in data["allocations"] if a["category"] == "investing"]
        self.assertEqual(len(investing), 1)
        self.assertEqual(investing[0]["counterpart_account_id"], self.ppe.id)
        self.assertEqual(investing[0]["amount"], Decimal("-1000.00"))
        investing_total = sum((a["amount"] for a in investing), Decimal("0"))
        self.assertEqual(investing_total, Decimal("-1000.00"))
        # the net movement of the fixed asset account includes depreciation (800), which is not a cash flow
        balances = self.env["report.financial.balance"].get_account_balances(wizard)
        ppe_row = next(row for row in balances if row["account_id"] == self.ppe.id)
        self.assertEqual(ppe_row["movement"], Decimal("800.00"))
        self.assertNotEqual(abs(investing_total), ppe_row["movement"])
        self.assertFalse(any(a["counterpart_account_id"] == self.depreciation.id for a in data["allocations"]))
        wizard.action_generate()
        indirect = wizard.line_ids.filtered(lambda line: line.view == "indirect")
        investing_subtotal = indirect.filtered(lambda line: line.section == "investing" and line.subtotal)
        self.assertEqual(len(investing_subtotal), 1)
        self.assertAlmostEqual(investing_subtotal.amount, -1000.0)

    def test_inter_account_transfer_is_not_counted_twice(self):
        self._seed_opening()
        self._post_move(
            date(2026, 2, 5),
            [(self.bank2, 700, 0, "transfer"), (self.bank1, 0, 700, "transfer")],
        )
        engine = self.env["report.cash.flow.engine"]
        wizard = self._wizard()
        data = engine.allocate(wizard, self.config)
        self.assertTrue(all(a["category"] == "transfer" for a in data["allocations"]))
        self.assertEqual(sum((a["amount"] for a in data["allocations"]), Decimal("0")), Decimal("0"))
        cash = engine.get_cash_balances(wizard, self.config)
        self.assertEqual(cash["closing"], cash["opening"])
        wizard.action_generate()
        indirect = wizard.line_ids.filtered(lambda line: line.view == "indirect")
        summary = {line.code: line for line in indirect if line.section == "summary"}
        self.assertAlmostEqual(summary["net_change_cash"].amount, 0.0)
        self.assertEqual(len(wizard.assertion_ids), 2)
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
            self.assertEqual(assertion.difference, 0.0)

    def test_unallocated_liquidity_line_raises_an_exception(self):
        engine = self.env["report.cash.flow.engine"]
        malformed = [
            {
                "id": 1,
                "move_id": 1,
                "account_id": self.bank1.id,
                "account_type": "asset_cash",
                "balance": Decimal("100.00"),
            }
        ]
        with self.assertRaises(UserError):
            engine._allocate_lines(malformed, {self.bank1.id}, lambda account_id, account_type: "operating")
