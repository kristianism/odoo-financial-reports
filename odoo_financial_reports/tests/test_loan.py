# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestLoanRegister(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.loan_account = Account.create(
            {"name": "LN Loan Liability", "code": "249900", "account_type": "liability_non_current"}
        )
        cls.interest_account = Account.create(
            {"name": "LN Interest Expense", "code": "649900", "account_type": "expense"}
        )

    def _loan(self, **kw):
        vals = {
            "name": "LOAN-1",
            "company_id": self.company.id,
            "gl_account_id": self.loan_account.id,
            "interest_account_id": self.interest_account.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "principal": 1200.0,
            "interest_rate": 12.0,
            "as_of_date": date(2026, 1, 31),
        }
        vals.update(kw)
        return self.env["report.loan"].create(vals)

    def _disburse(self):
        source = self._post_move(
            date(2025, 12, 31),
            [(self.asset_account, 1200, 0, "loan draw"), (self.loan_account, 0, 1200, "loan draw")],
        )
        return self._loan(source_move_id=source.id)

    def _pay_first_instalment(self):
        # principal 400 and interest 12 for the first period, paid on the scheduled date 2026-02-01
        self._post_move(
            date(2026, 2, 1),
            [
                (self.loan_account, 400, 0, "principal"),
                (self.interest_account, 12, 0, "interest"),
                (self.asset_account, 0, 412, "payment"),
            ],
        )

    def test_schedule_and_source_document_reference(self):
        loan = self._disburse()
        self.assertEqual(loan.months, 3)
        self.assertAlmostEqual(loan.monthly_principal, 400.0)
        self.assertEqual(
            [line.payment_date for line in loan.line_ids],
            [date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)],
        )
        first, second, third = loan.line_ids
        self.assertAlmostEqual(first.opening_principal, 1200.0)
        self.assertAlmostEqual(first.principal_amount, 400.0)
        self.assertAlmostEqual(first.closing_principal, 800.0)
        self.assertAlmostEqual(first.interest_amount, 12.0)
        self.assertAlmostEqual(second.interest_amount, 8.0)
        self.assertAlmostEqual(third.interest_amount, 4.0)
        self.assertAlmostEqual(third.closing_principal, 0.0)
        self.assertTrue(third.is_final)
        self.assertEqual(first.source_document_id, f"account.move,{loan.source_move_id.id}")

    def test_accrued_interest_per_schedule_equals_posted_interest_expense_for_period(self):
        loan = self._disburse()
        self.assertAlmostEqual(loan.interest_accrued, 0.0)
        self.assertAlmostEqual(loan.interest_posted, 0.0)
        self.assertEqual(loan.interest_difference, 0.0)
        self._pay_first_instalment()
        loan.write({"as_of_date": date(2026, 2, 15)})
        self.assertAlmostEqual(loan.interest_accrued, 12.0)
        self.assertAlmostEqual(loan.interest_posted, 12.0)
        self.assertEqual(loan.interest_difference, 0.0)

    def test_liability_movement_equals_principal_repaid(self):
        loan = self._disburse()
        self._pay_first_instalment()
        loan.write({"as_of_date": date(2026, 2, 15)})
        self.assertAlmostEqual(loan.principal_repaid, 400.0)
        self.assertAlmostEqual(loan.liability_movement, 400.0)
        self.assertEqual(loan.principal_difference, 0.0)

    def test_closing_balance_equals_gl_balance_zero_difference(self):
        loan = self._disburse()
        self.assertEqual(loan.tie_state, "pass")
        self.assertEqual(loan.tie_difference, 0.0)
        self.assertAlmostEqual(loan.closing_balance, 1200.0)
        self.assertAlmostEqual(loan.gl_balance, 1200.0)
        self._pay_first_instalment()
        loan.write({"as_of_date": date(2026, 2, 15)})
        self.assertEqual(loan.tie_state, "pass")
        self.assertEqual(loan.tie_difference, 0.0)
        self.assertAlmostEqual(loan.closing_balance, 800.0)
        self.assertAlmostEqual(loan.gl_balance, 800.0)

    def test_loan_account_constraints(self):
        with self.assertRaises(ValidationError):
            self._loan(gl_account_id=self.asset_account.id)
        with self.assertRaises(ValidationError):
            self._loan(interest_account_id=self.income_account.id)
