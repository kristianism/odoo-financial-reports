# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import json
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase

GOLDEN_SLSP = "D123456789|000|ACME TRADING PH CORP|000001000.00|000000000.00|000000000.00|000000120.00\n"


@tagged("post_install", "-at_install")
class TestL10nPhSlspSales(FinancialReportCase):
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
        cls.customer = cls.env["res.partner"].create(
            {"name": "Synthetic Customer", "is_company": True, "vat": "987654321000", "street": "10 Customer Road", "city": "Makati City", "zip": "1200"}
        )
        cls.vat_tax = cls.env["account.tax"].create(
            {"name": "12% VAT Sales Test", "amount": 12.0, "amount_type": "percent", "type_tax_use": "sale"}
        )
        cls.env["report.tax.classification"].create(
            {"tax_id": cls.vat_tax.id, "vat_classification": "taxable"}
        )
        cls.invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.customer.id,
                "invoice_date": date(2026, 2, 10),
                "date": date(2026, 2, 10),
                "invoice_line_ids": [
                    (0, 0, {"name": "Jewelry", "account_id": cls.income_account.id, "quantity": 1, "price_unit": 1000.0, "tax_ids": [(6, 0, [cls.vat_tax.id])]})
                ],
            }
        )
        cls.invoice.action_post()

    def test_slsp_sales_dat_golden_file_and_round_trip(self):
        schema = self.env["l10n_ph.export.schema"].resolve("slsp_sales", date(2026, 2, 10))
        renderer = self.env["l10n_ph.export.renderer"]
        rows = [
            {
                "record": {
                    "tin": "123456789",
                    "branch": "000",
                    "company_name": "acme trading ph corp",
                    "vatable": "1000.00",
                    "zero_rated": "0.00",
                    "exempt": "0.00",
                    "vat_amount": "120.00",
                }
            }
        ]
        self.assertEqual(renderer.render(schema, rows), GOLDEN_SLSP)
        self.assertTrue(renderer.verify_round_trip(GOLDEN_SLSP, schema, rows))

    def test_slsp_sales_ties_to_sales_tax_lines_and_round_trips(self):
        export = self.env["l10n_ph.export.slsp.sales"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        export.action_generate_slsp_sales()
        self.assertEqual(export.dataset_count, 1)
        self.assertAlmostEqual(export.total_vatable, 1000.0)
        self.assertAlmostEqual(export.total_vat, 120.0)
        self.assertEqual(export.dat_filename, "slsp_sales_{}_2026-01-01_2026-03-31.dat".format(self.company.id))
        dat_text = base64.b64decode(export.dat_file).decode("utf-8")
        self.assertTrue(dat_text.startswith("D987654321|000|SYNTHETIC CUSTOMER"))
        self.assertTrue(dat_text.endswith("|000001000.00|000000000.00|000000000.00|000000120.00\n"))
        schema = self.env["l10n_ph.export.schema"].resolve("slsp_sales", date(2026, 3, 31))
        expected = [
            {
                "record": {
                    "tin": row["tin"],
                    "branch": row["branch"],
                    "company_name": row["company_name"],
                    "vatable": "{:.2f}".format(row["vatable"]),
                    "zero_rated": "{:.2f}".format(row["zero_rated"]),
                    "exempt": "{:.2f}".format(row["exempt"]),
                    "vat_amount": "{:.2f}".format(row["vat_amount"]),
                }
            }
            for row in json.loads(export.dataset_json)
        ]
        self.assertEqual(dat_text, self.env["l10n_ph.export.renderer"].render(schema, expected))
        self.assertIn("output VAT 120.00", export.tie_summary)
        self.assertTrue(base64.b64decode(export.xlsx_file).startswith(b"PK"))

    def test_unclassified_tax_line_blocks_with_vat_001(self):
        tax = self.env["account.tax"].create(
            {"name": "Unclassified Sales Tax", "amount": 12.0, "amount_type": "percent", "type_tax_use": "sale"}
        )
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.customer.id,
                "invoice_date": date(2026, 2, 12),
                "invoice_line_ids": [
                    (0, 0, {"name": "Item", "account_id": self.income_account.id, "price_unit": 500.0, "tax_ids": [(6, 0, [tax.id])]})
                ],
            }
        )
        invoice.action_post()
        export = self.env["l10n_ph.export.slsp.sales"].create(
            {"company_id": self.company.id, "date_from": date(2026, 2, 12), "date_to": date(2026, 2, 12)}
        )
        with self.assertRaisesRegex(UserError, "VAT-001"):
            export.action_generate_slsp_sales()
