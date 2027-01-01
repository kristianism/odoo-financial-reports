# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestPrepaidAccrual(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.prepaid = Account.create({"name": "PA Prepaid", "code": "119900", "account_type": "asset_prepayments"})
        cls.receivable = Account.create(
            {"name": "PA Receivable", "code": "129900", "account_type": "asset_receivable", "reconcile": True}
        )
        cls.accrued = Account.create({"name": "PA Accrued", "code": "229900", "account_type": "liability_current"})
        cls.expense = Account.create({"name": "PA Expense", "code": "609900", "account_type": "expense"})

    def _register(self, **kw):
        vals = {
            "name": "PRE-1",
            "kind": "prepaid",
            "company_id": self.company.id,
            "gl_account_id": self.prepaid.id,
            "expense_account_id": self.expense.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "total_amount": 1200.0,
            "as_of_date": date(2026, 1, 31),
        }
        vals.update(kw)
        return self.env["report.prepaid.accrual"].create(vals)

    def test_register_balance_equals_gl_account_balance_zero_difference(self):
        source = self._post_move(
            date(2025, 12, 31),
            [(self.prepaid, 1200, 0, "prepaid"), (self.asset_account, 0, 1200, "prepaid")],
        )
        register = self._register(source_move_id=source.id)
        self.assertEqual(register.tie_state, "pass")
        self.assertEqual(register.tie_difference, 0.0)
        self.assertAlmostEqual(register.register_balance, 1200.0)
        self.assertAlmostEqual(register.gl_balance, 1200.0)
        # book the first monthly release (400 on 2026-02-01) and re-test at 2026-02-15
        self._post_move(
            date(2026, 2, 1),
            [(self.expense, 400, 0, "release"), (self.prepaid, 0, 400, "release")],
        )
        register.write({"as_of_date": date(2026, 2, 15)})
        self.assertEqual(register.tie_state, "pass")
        self.assertEqual(register.tie_difference, 0.0)
        self.assertAlmostEqual(register.register_balance, 800.0)
        self.assertAlmostEqual(register.gl_balance, 800.0)

    def test_every_line_has_source_document_id_and_monthly_release(self):
        source = self._post_move(
            date(2025, 12, 31),
            [(self.prepaid, 1200, 0, "prepaid"), (self.asset_account, 0, 1200, "prepaid")],
        )
        register = self._register(source_move_id=source.id)
        self.assertEqual(len(register.line_ids), 3)
        self.assertEqual(register.months, 3)
        self.assertAlmostEqual(register.monthly_amount, 400.0)
        for line in register.line_ids:
            self.assertEqual(line.source_document_id, f"account.move,{source.id}")
            self.assertAlmostEqual(line.amount, 400.0)
            self.assertEqual(line.release_date.day, 1)
        self.assertEqual(
            [line.release_date for line in register.line_ids],
            [date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)],
        )

    def test_residue_at_contract_end_goes_to_expense(self):
        register = self._register(total_amount=1000.0)
        amounts = [line.amount for line in register.line_ids]
        self.assertEqual(len(amounts), 3)
        self.assertAlmostEqual(amounts[0], 333.33)
        self.assertAlmostEqual(amounts[1], 333.33)
        self.assertAlmostEqual(amounts[2], 333.34)
        self.assertTrue(register.line_ids[-1].is_final)
        self.assertAlmostEqual(sum(amounts), 1000.0)
        self.assertAlmostEqual(register.line_ids[-1].amount, 1000.0 - 333.33 * 2)
        self.assertEqual(register.expense_account_id.account_type, "expense")
        self.assertEqual(register.line_ids[-1].release_date, date(2026, 4, 1))

    def test_supplier_advance_is_refused(self):
        with self.assertRaises(ValidationError) as ctx:
            self._register(kind="prepaid", gl_account_id=self.receivable.id)
        self.assertIn("supplier advance", str(ctx.exception).lower())
        with self.assertRaises(ValidationError):
            self._register(kind="accrual", gl_account_id=self.prepaid.id)

    def test_accrued_expense_ties_to_liability_account(self):
        source = self._post_move(
            date(2025, 12, 31),
            [(self.expense, 900, 0, "accrued"), (self.accrued, 0, 900, "accrued")],
        )
        register = self._register(
            kind="accrual",
            gl_account_id=self.accrued.id,
            source_move_id=source.id,
            total_amount=900.0,
            as_of_date=date(2026, 1, 31),
        )
        self.assertEqual(register.tie_state, "pass")
        self.assertEqual(register.tie_difference, 0.0)
        self.assertAlmostEqual(register.register_balance, 900.0)
        self.assertAlmostEqual(register.gl_balance, 900.0)
