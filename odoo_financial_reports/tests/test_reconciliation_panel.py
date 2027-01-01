# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReconciliationPanel(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.suspense = Account.create(
            {"name": "RP Suspense", "code": "119250", "account_type": "asset_current"}
        )
        cls.liquidity = Account.create(
            {"name": "RP Bank", "code": "101900", "account_type": "asset_cash"}
        )
        cls.receivable = Account.create(
            {"name": "RP Receivable", "code": "129600", "account_type": "asset_receivable", "reconcile": True}
        )
        cls.payable = Account.create(
            {"name": "RP Payable", "code": "229600", "account_type": "liability_payable", "reconcile": True}
        )
        cls.bank_journal = cls.env["account.journal"].create(
            {
                "name": "Panel Bank",
                "code": "PNLB",
                "type": "bank",
                "company_id": cls.company.id,
                "default_account_id": cls.liquidity.id,
                "suspense_account_id": cls.suspense.id,
            }
        )
        cls.statement = cls.env["account.bank.statement"].create(
            {
                "name": "PNL-ST-1",
                "journal_id": cls.bank_journal.id,
                "balance_start": 0.0,
                "date": date(2026, 1, 31),
            }
        )
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
        )
        cls.sale_journal = journal or cls.env["account.journal"].create(
            {"name": "RP Sales", "code": "RPSS", "type": "sale", "company_id": cls.company.id}
        )
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "purchase")], limit=1
        )
        cls.purchase_journal = journal or cls.env["account.journal"].create(
            {"name": "RP Purchases", "code": "RPPU", "type": "purchase", "company_id": cls.company.id}
        )

    def _line(self, name, day, amount, counterpart=None, partner=None):
        vals = {
            "journal_id": self.bank_journal.id,
            "statement_id": self.statement.id,
            "date": day,
            "payment_ref": name,
            "amount": amount,
        }
        if counterpart:
            vals["counterpart_account_id"] = counterpart.id
        if partner:
            vals["partner_id"] = partner.id
        return self.env["account.bank.statement.line"].create(vals)

    def _wizard(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2025, 12, 1),
            "date_to": date(2026, 1, 31),
        }
        vals.update(kw)
        return self.env["report.reconciliation.panel.wizard"].create(vals)

    def test_gl_liquidity_equals_statement_balance_end_real(self):
        self._line("Deposit 1", date(2026, 1, 15), 100.0)
        wizard = self._wizard()
        wizard.action_generate()
        status = wizard.bank_line_ids.filtered(lambda line: line.journal_id == self.bank_journal)
        self.assertEqual(len(status), 1)
        self.assertAlmostEqual(status.gl_balance, 100.0)
        self.assertAlmostEqual(status.statement_balance_end_real, 100.0)
        self.assertEqual(status.difference, 0.0)
        self.assertEqual(status.tie_state, "pass")
        self.assertEqual(wizard.bank_difference, 0.0)
        self.assertEqual(wizard.bank_state, "pass")

    def test_suspense_balance_assertion_fails_with_unreconciled_line(self):
        self._line("Unreconciled item", date(2026, 1, 15), 100.0)
        wizard = self._wizard()
        wizard.action_generate()
        self.assertAlmostEqual(wizard.suspense_balance, -100.0)
        self.assertEqual(wizard.suspense_state, "fail")
        self.assertEqual(len(wizard.residual_line_ids), 1)
        self.assertEqual(wizard.residual_line_ids[0].name, "Unreconciled item")

    def test_suspense_balance_zero_when_statement_line_has_counterpart(self):
        self._line("Paid expense", date(2026, 1, 15), 75.0, counterpart=self.expense_account)
        wizard = self._wizard()
        wizard.action_generate()
        self.assertEqual(wizard.suspense_balance, 0.0)
        self.assertEqual(wizard.suspense_state, "pass")
        self.assertEqual(len(wizard.residual_line_ids), 0)
        status = wizard.bank_line_ids.filtered(lambda line: line.journal_id == self.bank_journal)
        self.assertAlmostEqual(status.gl_balance, 75.0)
        self.assertAlmostEqual(status.statement_balance_end_real, 75.0)
        self.assertEqual(status.difference, 0.0)

    def test_residual_items_older_than_30_days_listed_with_name_and_age(self):
        partner = self.env["res.partner"].create({"name": "RP Customer"})
        self._line("Cheque #1042", date(2025, 12, 20), 100.0, partner=partner)
        self._line("Card settlement", date(2026, 1, 25), -20.0)
        wizard = self._wizard()
        wizard.action_generate()
        aged = wizard.residual_line_ids.filtered(lambda line: line.over_30)
        self.assertEqual(len(aged), 1)
        self.assertEqual(aged.name, "Cheque #1042")
        self.assertEqual(aged.age_days, 42)
        self.assertEqual(aged.owner_name, "RP Customer")
        self.assertEqual(wizard.aged_over_30_count, 1)
        recent = wizard.residual_line_ids - aged
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent.name, "Card settlement")
        self.assertEqual(recent.age_days, 6)
        self.assertFalse(recent.over_30)

    def test_residual_sum_per_partner_equals_gl_control_balance(self):
        partner_a = self.env["res.partner"].create(
            {"name": "RP Debtor A", "property_account_receivable_id": self.receivable.id,
             "property_account_payable_id": self.payable.id}
        )
        partner_b = self.env["res.partner"].create(
            {"name": "RP Debtor B", "property_account_receivable_id": self.receivable.id,
             "property_account_payable_id": self.payable.id}
        )
        for partner, amount in ((partner_a, 1000.0), (partner_b, 400.0)):
            invoice = self.env["account.move"].with_company(self.company).create(
                {
                    "move_type": "out_invoice",
                    "partner_id": partner.id,
                    "journal_id": self.sale_journal.id,
                    "invoice_date": date(2026, 1, 10),
                    "date": date(2026, 1, 10),
                    "invoice_date_due": date(2026, 2, 10),
                    "invoice_line_ids": [
                        (0, 0, {
                            "name": "services",
                            "quantity": 1,
                            "price_unit": amount,
                            "account_id": self.income_account.id,
                            "tax_ids": [(6, 0, [])],
                        })
                    ],
                }
            )
            invoice.action_post()
        bill = self.env["account.move"].with_company(self.company).create(
            {
                "move_type": "in_invoice",
                "partner_id": partner_a.id,
                "journal_id": self.purchase_journal.id,
                "invoice_date": date(2026, 1, 12),
                "date": date(2026, 1, 12),
                "invoice_date_due": date(2026, 2, 12),
                "invoice_line_ids": [
                    (0, 0, {
                        "name": "supplies",
                        "quantity": 1,
                        "price_unit": 300.0,
                        "account_id": self.expense_account.id,
                        "tax_ids": [(6, 0, [])],
                    })
                ],
            }
        )
        bill.action_post()
        wizard = self._wizard()
        wizard.action_generate()
        receivable_lines = wizard.subledger_line_ids.filtered(lambda line: line.side == "receivable")
        self.assertAlmostEqual(sum(receivable_lines.mapped("residual_amount")), 1400.0)
        self.assertAlmostEqual(wizard.receivable_residual_total, 1400.0)
        self.assertAlmostEqual(wizard.receivable_gl_balance, 1400.0)
        self.assertEqual(wizard.receivable_difference, 0.0)
        self.assertEqual(wizard.receivable_state, "pass")
        payable_lines = wizard.subledger_line_ids.filtered(lambda line: line.side == "payable")
        self.assertAlmostEqual(sum(payable_lines.mapped("residual_amount")), -300.0)
        self.assertAlmostEqual(wizard.payable_residual_total, -300.0)
        self.assertAlmostEqual(wizard.payable_gl_balance, -300.0)
        self.assertEqual(wizard.payable_difference, 0.0)
        self.assertEqual(wizard.payable_state, "pass")
