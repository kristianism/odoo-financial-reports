# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestL10nPh2550q(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profile = cls.env["l10n_ph.taxpayer.profile"].create(
            {
                "company_id": cls.company.id,
                "tin": "123456789",
                "branch_code": "000",
                "branch_type": "head_office",
                "rdo_code": "039",
                "registered_name": "Sample Trading Corporation",
                "registered_address": "123 Synthetic Avenue, Makati City",
                "taxpayer_type": "corporation",
                "vat_status": "vat",
                "fiscal_year_end_month": "12",
                "fiscal_year_end_day": 31,
            }
        )
        cls.vat_payable = cls.env["account.account"].with_company(cls.company).create(
            {"name": "VAT Payable 2550Q Test", "code": "VAT2550Q", "account_type": "liability_current"}
        )
        cls.customer = cls.env["res.partner"].create(
            {"name": "Synthetic Customer", "is_company": True, "vat": "987654321000"}
        )
        cls.vendor = cls.env["res.partner"].create(
            {"name": "Synthetic Supplier", "is_company": True, "vat": "111222333000"}
        )

        def first_lines():
            return [
                (0, 0, {"document_type": "invoice", "repartition_type": "base", "factor_percent": 100}),
                (0, 0, {"document_type": "invoice", "repartition_type": "tax", "factor_percent": 100, "account_id": cls.vat_payable.id}),
            ]

        def refund_lines():
            return [
                (0, 0, {"document_type": "refund", "repartition_type": "base", "factor_percent": 100}),
                (0, 0, {"document_type": "refund", "repartition_type": "tax", "factor_percent": 100, "account_id": cls.vat_payable.id}),
            ]

        cls.sale_tax = cls.env["account.tax"].create(
            {
                "name": "12% VAT Sales 2550Q",
                "amount": 12.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "invoice_repartition_line_ids": first_lines(),
                "refund_repartition_line_ids": refund_lines(),
            }
        )
        cls.purchase_tax = cls.env["account.tax"].create(
            {
                "name": "12% VAT Purchases 2550Q",
                "amount": 12.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "invoice_repartition_line_ids": first_lines(),
                "refund_repartition_line_ids": refund_lines(),
            }
        )
        cls.env["report.tax.classification"].create(
            [
                {"tax_id": cls.sale_tax.id, "vat_classification": "taxable"},
                {"tax_id": cls.purchase_tax.id, "vat_classification": "taxable"},
            ]
        )
        cls.invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.customer.id,
                "invoice_date": date(2026, 2, 10),
                "date": date(2026, 2, 10),
                "invoice_line_ids": [
                    (0, 0, {"name": "Sale", "account_id": cls.income_account.id, "price_unit": 1000.0, "tax_ids": [(6, 0, [cls.sale_tax.id])]})
                ],
            }
        )
        cls.invoice.action_post()
        cls.bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": cls.vendor.id,
                "invoice_date": date(2026, 2, 11),
                "date": date(2026, 2, 11),
                "invoice_line_ids": [
                    (0, 0, {"name": "Purchase", "account_id": cls.expense_account.id, "price_unit": 500.0, "tax_ids": [(6, 0, [cls.purchase_tax.id])]})
                ],
            }
        )
        cls.bill.action_post()

    def _wizard(self, **extra):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "vat_payable_account_id": self.vat_payable.id,
        }
        vals.update(extra)
        return self.env["l10n_ph.export.vat2550q"].create(vals)

    def test_2550q_lines_tie_to_sales_purchases_vat_payable_and_slsp(self):
        wizard = self._wizard()
        wizard.action_generate_2550q()
        self.assertAlmostEqual(wizard.output_vat, 120.0)
        self.assertAlmostEqual(wizard.input_vat, 60.0)
        self.assertAlmostEqual(wizard.total_available_input, 60.0)
        self.assertAlmostEqual(wizard.net_vat_payable, 60.0)
        self.assertAlmostEqual(wizard.vat_payable_movement, 60.0)
        self.assertAlmostEqual(wizard.difference, 0.0)
        codes = [line.line_code for line in wizard.line_ids.sorted(key=lambda row: row.sequence)]
        self.assertEqual(codes, [str(number) for number in range(1, 16)])
        amounts = {line.line_code: line.amount for line in wizard.line_ids}
        self.assertAlmostEqual(amounts["5"], 120.0)
        self.assertAlmostEqual(amounts["10"], 60.0)
        self.assertAlmostEqual(amounts["13"], 60.0)
        self.assertAlmostEqual(amounts["14"], 60.0)
        self.assertAlmostEqual(amounts["15"], 0.0)
        self.assertIn("SLSP output VAT 120.00", wizard.tie_summary)
        pdf = base64.b64decode(wizard.pdf_file)
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        text = pdf.decode("latin1")
        self.assertIn("BIR FORM NO. 2550Q", text)
        self.assertIn("Output VAT on VATable sales", text)
        self.assertIn("Net VAT payable", text)
        self.assertIn("120.00", text)
        self.assertIn("60.00", text)
        self.assertEqual(wizard.pdf_filename, "2550q_{}_2026-01-01_2026-03-31.pdf".format(self.company.id))

    def test_carry_forward_reduces_net_payable_and_matches_payable_movement(self):
        carry_entry = self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": self.journal.id,
                "date": date(2026, 2, 15),
                "line_ids": [
                    (0, 0, {"account_id": self.vat_payable.id, "debit": 10.0, "credit": 0.0, "name": "Carry-forward input VAT"}),
                    (0, 0, {"account_id": self.expense_account.id, "debit": 0.0, "credit": 10.0, "name": "Carry-forward input VAT"}),
                ],
            }
        )
        carry_entry.action_post()
        wizard = self._wizard(carry_forward_input_vat=10.0)
        wizard.action_generate_2550q()
        self.assertAlmostEqual(wizard.total_available_input, 70.0)
        self.assertAlmostEqual(wizard.net_vat_payable, 50.0)
        self.assertAlmostEqual(wizard.vat_payable_movement, 50.0)
        self.assertAlmostEqual(wizard.difference, 0.0)
        amounts = {line.line_code: line.amount for line in wizard.line_ids}
        self.assertAlmostEqual(amounts["11"], 10.0)
        self.assertAlmostEqual(amounts["12"], 70.0)
        self.assertAlmostEqual(amounts["13"], 50.0)

    def test_unclassified_tax_line_blocks_with_vat_001(self):
        tax = self.env["account.tax"].create(
            {"name": "Unclassified 2550Q Tax", "amount": 12.0, "amount_type": "percent", "type_tax_use": "sale"}
        )
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.customer.id,
                "invoice_date": date(2026, 3, 1),
                "invoice_line_ids": [
                    (0, 0, {"name": "Sale", "account_id": self.income_account.id, "price_unit": 100.0, "tax_ids": [(6, 0, [tax.id])]})
                ],
            }
        )
        invoice.action_post()
        wizard = self._wizard(date_from=date(2026, 3, 1), date_to=date(2026, 3, 31))
        with self.assertRaisesRegex(UserError, "VAT-001"):
            wizard.action_generate_2550q()
