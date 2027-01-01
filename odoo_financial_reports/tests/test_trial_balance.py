# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestTrialBalance(FinancialReportCase):
    def _wizard(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
        }
        vals.update(kw)
        return self.env["report.trial.balance"].create(vals)

    def _seed(self):
        # Prior-year capital (inside the prior-year comparative window) plus period revenue and expense.
        self._post_move(
            date(2025, 2, 1),
            [(self.asset_account, 1000, 0, "capital"), (self.equity_account, 0, 1000, "capital")],
        )
        self._post_move(
            date(2026, 2, 1),
            [(self.asset_account, 300, 0, "sales"), (self.income_account, 0, 300, "sales")],
        )
        self._post_move(
            date(2026, 2, 2),
            [(self.expense_account, 120, 0, "rent"), (self.asset_account, 0, 120, "rent")],
        )

    def _line(self, wizard, account):
        return wizard.line_ids.filtered(lambda line: line.account_id == account)[:1]

    def test_generate_creates_lines_with_prior_year_columns(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        self.assertTrue(wizard.line_ids)
        bank = self._line(wizard, self.asset_account)
        self.assertEqual(bank.mode, "as_of")
        self.assertAlmostEqual(bank.opening, 1000.0)
        self.assertAlmostEqual(bank.movement_debit, 300.0)
        self.assertAlmostEqual(bank.movement_credit, 120.0)
        self.assertAlmostEqual(bank.closing, 1180.0)
        self.assertAlmostEqual(bank.prior_closing, 1000.0)
        self.assertAlmostEqual(bank.change, 180.0)
        revenue = self._line(wizard, self.income_account)
        self.assertEqual(revenue.mode, "movement")
        self.assertAlmostEqual(revenue.closing, -300.0)
        self.assertAlmostEqual(revenue.prior_closing, 0.0)
        self.assertAlmostEqual(revenue.change, -300.0)

    def test_assertions_are_attached_and_pass(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        self.assertEqual(len(wizard.assertion_ids), 2)
        names = {a.name for a in wizard.assertion_ids}
        self.assertIn("Total debits equal total credits", names)
        self.assertIn("Assets equal liabilities plus equity plus income less expense", names)
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
            self.assertEqual(assertion.difference, 0.0)

    def test_debits_equal_credits_and_equation_differences_zero(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        self.assertAlmostEqual(wizard.total_movement_debit, 420.0)
        self.assertAlmostEqual(wizard.total_movement_credit, 420.0)
        self.assertAlmostEqual(wizard.total_movement_debit - wizard.total_movement_credit, 0.0)
        equation = wizard.assertion_ids.filtered(
            lambda a: a.name == "Assets equal liabilities plus equity plus income less expense"
        )
        self.assertAlmostEqual(equation.expected, equation.actual)
        self.assertEqual(equation.difference, 0.0)

    def test_certification_hash_reproduces_on_rerun(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_certify()
        first = self.env["report.certification"].search(
            [("report_type", "=", "trial_balance")], order="id desc", limit=1
        )
        wizard.action_certify()
        second = self.env["report.certification"].search(
            [("report_type", "=", "trial_balance")], order="id desc", limit=1
        )
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(first.content_hash, second.content_hash)
        self.assertEqual(len(first.content_hash), 64)

    def test_hash_changes_when_one_posted_line_is_added(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_certify()
        before = self.env["report.certification"].search(
            [("report_type", "=", "trial_balance")], order="id desc", limit=1
        )
        self._post_move(
            date(2026, 2, 5),
            [(self.expense_account, 25, 0, "extra"), (self.asset_account, 0, 25, "extra")],
        )
        wizard.action_certify()
        after = self.env["report.certification"].search(
            [("report_type", "=", "trial_balance")], order="id desc", limit=1
        )
        self.assertNotEqual(before.content_hash, after.content_hash)

    def test_gl_and_journal_movement_tie_to_trial_balance(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        tb_debit = Decimal(str(wizard.total_movement_debit)).quantize(Decimal("0.01"))
        tb_credit = Decimal(str(wizard.total_movement_credit)).quantize(Decimal("0.01"))
        options = self.env["report.financial.options"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        gl_cert = self.env["report.certification"].certify_general_ledger(options)
        journal_cert = self.env["report.certification"].certify_journal_ledger(options)
        self.assertEqual(Decimal(str(gl_cert.total_debit)).quantize(Decimal("0.01")), tb_debit)
        self.assertEqual(Decimal(str(gl_cert.total_credit)).quantize(Decimal("0.01")), tb_credit)
        self.assertEqual(Decimal(str(journal_cert.total_debit)).quantize(Decimal("0.01")), tb_debit)
        self.assertEqual(Decimal(str(journal_cert.total_credit)).quantize(Decimal("0.01")), tb_credit)
        self.assertNotEqual(gl_cert.content_hash, journal_cert.content_hash)
        # the difference between the ties is zero
        self.assertEqual(tb_debit - Decimal(str(journal_cert.total_debit)).quantize(Decimal("0.01")), Decimal("0.00"))

    def test_menus_exist_under_financial_reports(self):
        root = self.env.ref("odoo_financial_reports.menu_financial_reports_root")
        self.assertEqual(root.name, "Financial Reports")
        tb_menu = self.env.ref("odoo_financial_reports.menu_report_trial_balance")
        self.assertEqual(tb_menu.parent_id, self.env.ref("odoo_financial_reports.menu_financial_reports_accounting"))
