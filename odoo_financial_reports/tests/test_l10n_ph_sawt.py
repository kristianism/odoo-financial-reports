# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import json
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase

GOLDEN_SAWT = "D123456789|000|ACME TRADING PH CORP|WC010     |000001000.00|000000100.00\n"


@tagged("post_install", "-at_install")
class TestL10nPhSawt(FinancialReportCase):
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
            {
                "name": "Synthetic Customer",
                "is_company": True,
                "vat": "987654321000",
                "street": "10 Customer Road",
                "city": "Makati City",
                "zip": "1200",
            }
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "WC010 Customer Withholding",
                "amount": -10.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "l10n_ph_atc": "WC010",
            }
        )
        cls.env["report.tax.classification"].create(
            {"tax_id": cls.tax.id, "vat_classification": "withholding", "atc_code": "WC010"}
        )
        cls.invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.customer.id,
                "invoice_date": date(2026, 2, 10),
                "date": date(2026, 2, 10),
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Consulting service",
                            "account_id": cls.income_account.id,
                            "quantity": 1,
                            "price_unit": 1000.0,
                            "tax_ids": [(6, 0, [cls.tax.id])],
                        },
                    )
                ],
            }
        )
        cls.invoice.action_post()

    def test_sawt_dat_golden_file_and_round_trip(self):
        schema = self.env["l10n_ph.export.schema"].resolve("sawt", date(2026, 2, 10))
        self.assertEqual(schema.version, "1.0")
        renderer = self.env["l10n_ph.export.renderer"]
        rows = [
            {
                "record": {
                    "tin": "123456789",
                    "branch": "000",
                    "company_name": "acme trading ph corp",
                    "atc": "WC010",
                    "income_payment": "1000.00",
                    "tax_withheld": "100.00",
                }
            }
        ]
        self.assertEqual(renderer.render(schema, rows), GOLDEN_SAWT)
        self.assertTrue(renderer.verify_round_trip(GOLDEN_SAWT, schema, rows))

    def test_sawt_total_equals_customer_invoice_withholding_and_round_trip(self):
        sawt = self.env["l10n_ph.export.sawt"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        sawt.action_generate_sawt()
        self.assertEqual(sawt.dataset_count, 1)
        self.assertAlmostEqual(sawt.total_withheld, 100.0)
        self.assertEqual(sawt.dat_filename, "sawt_{}_2026-01-01_2026-03-31.dat".format(self.company.id))
        self.assertEqual(sawt.xlsx_filename, "sawt_{}_2026-01-01_2026-03-31.xlsx".format(self.company.id))
        dat_text = base64.b64decode(sawt.dat_file).decode("utf-8")
        self.assertEqual(len([line for line in dat_text.split("\n") if line]), 1)
        self.assertTrue(dat_text.startswith("D987654321|000|SYNTHETIC CUSTOMER"))
        self.assertTrue(dat_text.endswith("|000001000.00|000000100.00\n"))
        schema = self.env["l10n_ph.export.schema"].resolve("sawt", date(2026, 3, 31))
        expected = [
            {
                "record": {
                    "tin": row["tin"],
                    "branch": row["branch"],
                    "company_name": row["company_name"] or row["partner_name"],
                    "atc": row["atc"],
                    "income_payment": "{:.2f}".format(row["income_payment"]),
                    "tax_withheld": "{:.2f}".format(row["tax_withheld"]),
                }
            }
            for row in json.loads(sawt.dataset_json)
        ]
        self.assertEqual(dat_text, self.env["l10n_ph.export.renderer"].render(schema, expected))
        self.assertIn("customer invoice withholding lines", sawt.tie_summary)
        self.assertTrue(base64.b64decode(sawt.xlsx_file).startswith(b"PK"))

    def test_missing_tin_blocks_export_tin_001(self):
        bad = self.env["res.partner"].create({"name": "Bad Customer", "vat": "123"})
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": bad.id,
                "invoice_date": date(2026, 2, 11),
                "invoice_line_ids": [
                    (0, 0, {"name": "Service", "account_id": self.income_account.id, "price_unit": 500.0, "tax_ids": [(6, 0, [self.tax.id])]})
                ],
            }
        )
        invoice.action_post()
        sawt = self.env["l10n_ph.export.sawt"].create(
            {"company_id": self.company.id, "date_from": date(2026, 2, 10), "date_to": date(2026, 2, 11)}
        )
        with self.assertRaisesRegex(UserError, "TIN-001"):
            sawt.action_generate_sawt()

    def test_unmapped_customer_withholding_blocks_export(self):
        tax = self.env["account.tax"].create(
            {"name": "Unmapped Customer WHT", "amount": -5.0, "amount_type": "percent", "type_tax_use": "sale"}
        )
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.customer.id,
                "invoice_date": date(2026, 2, 12),
                "invoice_date_due": date(2026, 3, 14),
                "invoice_line_ids": [
                    (0, 0, {"name": "Service", "account_id": self.income_account.id, "price_unit": 400.0, "tax_ids": [(6, 0, [tax.id])]})
                ],
            }
        )
        invoice.action_post()
        sawt = self.env["l10n_ph.export.sawt"].create(
            {"company_id": self.company.id, "date_from": date(2026, 2, 12), "date_to": date(2026, 2, 12)}
        )
        with self.assertRaisesRegex(UserError, "WHT-001"):
            sawt.action_generate_sawt()
