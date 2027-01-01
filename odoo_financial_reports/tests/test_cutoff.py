# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date, datetime

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestCutoffWizard(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.interim = Account.create(
            {"name": "Cutoff Interim Receiving", "code": "119300", "account_type": "asset_current"}
        )
        cls.vendor = cls.env["res.partner"].create({"name": "Cutoff Vendor"})
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "purchase")], limit=1
        )
        if not journal:
            journal = cls.env["account.journal"].create(
                {"name": "Cutoff Purchases", "code": "CUTP", "type": "purchase", "company_id": cls.company.id}
            )
        cls.purchase_journal = journal
        cls.product = cls.env["product.product"].create(
            {"name": "Cutoff Widget", "type": "service", "purchase_ok": True, "list_price": 100.0}
        )

    def _po(self, qty, price=100.0, planned=date(2026, 1, 5)):
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.vendor.id,
                "date_order": datetime(2026, 1, 1, 9, 0),
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "name": "Cutoff Widget",
                            "product_qty": qty,
                            "price_unit": price,
                            "date_planned": datetime(planned.year, planned.month, planned.day, 12, 0),
                        },
                    )
                ],
            }
        )
        order.button_confirm()
        return order

    def _wizard(self):
        return self.env["report.cutoff.wizard"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
                "interim_account_id": self.interim.id,
            }
        )

    def test_grni_listing_sums_to_interim_account_balance(self):
        order = self._po(5.0)
        line = order.order_line[0]
        line.qty_received_manual = 5.0
        self._post_move(
            date(2026, 1, 5),
            [(self.expense_account, 500.0, 0, "goods received"), (self.interim, 0, 500.0, "GRNI")],
        )
        wizard = self._wizard()
        wizard.action_generate()
        self.assertEqual(len(wizard.grni_line_ids), 1)
        grni = wizard.grni_line_ids[0]
        self.assertEqual(grni.order_name, order.name)
        self.assertAlmostEqual(grni.received_qty, 5.0)
        self.assertAlmostEqual(grni.invoiced_qty, 0.0)
        self.assertAlmostEqual(grni.uninvoiced_qty, 5.0)
        self.assertAlmostEqual(grni.amount, 500.0)
        self.assertEqual(grni.receipt_date, date(2026, 1, 5))
        self.assertAlmostEqual(wizard.grni_total, 500.0)
        self.assertAlmostEqual(wizard.interim_gl_balance, 500.0)
        self.assertEqual(wizard.tie_difference, 0.0)
        self.assertEqual(wizard.tie_state, "pass")
        self.assertEqual(len(wizard.missing_line_ids), 1)
        missing = wizard.missing_line_ids[0]
        self.assertAlmostEqual(missing.amount, 500.0)
        self.assertEqual(missing.receipt_date, date(2026, 1, 5))
        self.assertEqual(missing.age_days, 26)

    def test_grni_tie_with_accrual_entry_named(self):
        order = self._po(5.0)
        order.order_line[0].qty_received_manual = 5.0
        self._post_move(
            date(2026, 1, 5),
            [(self.expense_account, 500.0, 0, "goods received"), (self.interim, 0, 500.0, "GRNI")],
        )
        accrual = self._post_move(
            date(2026, 1, 31),
            [(self.interim, 500.0, 0, "closing accrual"), (self.expense_account, 0, 500.0, "closing accrual")],
        )
        wizard = self._wizard()
        wizard.action_generate()
        self.assertAlmostEqual(wizard.grni_total, 500.0)
        self.assertAlmostEqual(wizard.interim_gl_balance, 0.0)
        self.assertTrue(wizard.accrual_entry_id)
        self.assertEqual(wizard.accrual_entry_id, accrual)
        self.assertEqual(wizard.accrual_entry_name, accrual.name)
        self.assertEqual(wizard.tie_state, "pass")

    def test_backdated_invoice_produces_one_exception_row(self):
        order = self._po(1.0)
        line = order.order_line[0]
        bill = self.env["account.move"].with_company(self.company).create(
            {
                "move_type": "in_invoice",
                "partner_id": self.vendor.id,
                "journal_id": self.purchase_journal.id,
                "invoice_date": date(2025, 12, 20),
                "date": date(2026, 1, 15),
                "invoice_date_due": date(2026, 2, 15),
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "purchase_line_id": line.id,
                            "product_id": self.product.id,
                            "name": "Cutoff Widget",
                            "quantity": 1.0,
                            "price_unit": 100.0,
                            "account_id": self.expense_account.id,
                            "tax_ids": [(6, 0, [])],
                        },
                    )
                ],
            }
        )
        bill.action_post()
        wizard = self._wizard()
        wizard.action_generate()
        self.assertEqual(len(wizard.exception_line_ids), 1)
        row = wizard.exception_line_ids[0]
        self.assertEqual(row.bill_name, bill.name)
        self.assertEqual(row.invoice_date, date(2025, 12, 20))
        self.assertEqual(row.posting_date, date(2026, 1, 15))
        self.assertEqual(row.delivery_date, date(2026, 1, 5))
        self.assertIn("Invoice date", row.reason)
        self.assertEqual(wizard.exception_count, 1)
        self.assertEqual(wizard.open_exception_count, 1)

    def test_exception_requires_explanation_or_reclassification(self):
        order = self._po(1.0)
        line = order.order_line[0]
        bill = self.env["account.move"].with_company(self.company).create(
            {
                "move_type": "in_invoice",
                "partner_id": self.vendor.id,
                "journal_id": self.purchase_journal.id,
                "invoice_date": date(2025, 12, 20),
                "date": date(2026, 1, 15),
                "invoice_date_due": date(2026, 2, 15),
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "purchase_line_id": line.id,
                            "product_id": self.product.id,
                            "name": "Cutoff Widget",
                            "quantity": 1.0,
                            "price_unit": 100.0,
                            "account_id": self.expense_account.id,
                            "tax_ids": [(6, 0, [])],
                        },
                    )
                ],
            }
        )
        bill.action_post()
        wizard = self._wizard()
        wizard.action_generate()
        row = wizard.exception_line_ids[0]
        self.assertEqual(wizard.open_exception_count, 1)
        with self.assertRaises(ValidationError):
            row.write({"state": "explained"})
        with self.assertRaises(ValidationError):
            row.write({"state": "reclassified", "explanation": "Moved to next period"})
        with self.assertRaises(ValidationError):
            row.write({"state": "reclassified", "explanation": "Moved", "reclassification_account_id": False})
        row.write({"state": "explained", "explanation": "Price agreed the prior month"})
        self.assertEqual(wizard.open_exception_count, 0)
        self.assertEqual(wizard.exception_count, 1)
        row.write(
            {
                "state": "reclassified",
                "explanation": "Cut-off to January",
                "reclassification_account_id": self.interim.id,
            }
        )
        self.assertEqual(row.state, "reclassified")
        self.assertEqual(wizard.open_exception_count, 0)
