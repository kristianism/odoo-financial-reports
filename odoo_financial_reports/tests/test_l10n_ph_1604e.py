# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import json
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase

GOLDEN_1604E = "D123456789|000|ACME TRADING PH CORP|WC010     |000000100.00\n"


@tagged("post_install", "-at_install")
class TestL10nPh1604e(FinancialReportCase):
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
        cls.vendor = cls.env["res.partner"].create(
            {"name": "Synthetic Supplier", "is_company": True, "vat": "987654321000"}
        )
        cls.wh_account = cls.env["account.account"].with_company(cls.company).create(
            {"name": "Final WHT Payable 1604E Test", "code": "WH1604ET", "account_type": "liability_current"}
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "WC010 Final Withholding",
                "amount": -10.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "l10n_ph_atc": "WC010",
                "invoice_repartition_line_ids": [
                    (0, 0, {"document_type": "invoice", "repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"document_type": "invoice", "repartition_type": "tax", "factor_percent": 100, "account_id": cls.wh_account.id}),
                ],
                "refund_repartition_line_ids": [
                    (0, 0, {"document_type": "refund", "repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"document_type": "refund", "repartition_type": "tax", "factor_percent": 100, "account_id": cls.wh_account.id}),
                ],
            }
        )
        cls.env["report.tax.classification"].create(
            {"tax_id": cls.tax.id, "vat_classification": "withholding", "atc_code": "WC010", "withholding_account_id": cls.wh_account.id}
        )
        cls.bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": cls.vendor.id,
                "invoice_date": date(2026, 2, 10),
                "date": date(2026, 2, 10),
                "invoice_line_ids": [
                    (0, 0, {"name": "Final withholding service", "account_id": cls.expense_account.id, "price_unit": 1000.0, "tax_ids": [(6, 0, [cls.tax.id])]})
                ],
            }
        )
        cls.bill.action_post()

    def test_1604e_dat_golden_file_and_round_trip(self):
        schema = self.env["l10n_ph.export.schema"].resolve("alphalist_1604e", date(2026, 12, 31))
        self.assertEqual(schema.version, "1.0")
        renderer = self.env["l10n_ph.export.renderer"]
        rows = [
            {
                "record": {
                    "tin": "123456789",
                    "branch": "000",
                    "company_name": "acme trading ph corp",
                    "atc": "WC010",
                    "tax_withheld": "100.00",
                }
            }
        ]
        self.assertEqual(renderer.render(schema, rows), GOLDEN_1604E)
        self.assertTrue(renderer.verify_round_trip(GOLDEN_1604E, schema, rows))

    def test_1604e_ties_to_1601eq_and_payable_movement_and_round_trips(self):
        export = self.env["l10n_ph.export.alphalist1604e"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 12, 31)}
        )
        export.action_generate_1604e()
        self.assertEqual(export.dataset_count, 1)
        self.assertAlmostEqual(export.total_withheld, 100.0)
        self.assertEqual(export.dat_filename, "1604e_{}_2026-01-01_2026-12-31.dat".format(self.company.id))
        dat_text = base64.b64decode(export.dat_file).decode("utf-8")
        self.assertTrue(dat_text.startswith("D987654321|000|SYNTHETIC SUPPLIER"))
        self.assertTrue(dat_text.endswith("|WC010     |000000100.00\n"))
        schema = self.env["l10n_ph.export.schema"].resolve("alphalist_1604e", date(2026, 12, 31))
        expected = [
            {
                "record": {
                    "tin": row["tin"],
                    "branch": row["branch"],
                    "company_name": row["company_name"],
                    "atc": row["atc"],
                    "tax_withheld": "{:.2f}".format(row["tax_withheld"]),
                }
            }
            for row in json.loads(export.dataset_json)
        ]
        self.assertEqual(dat_text, self.env["l10n_ph.export.renderer"].render(schema, expected))
        self.assertIn("1604-E annual total", export.tie_summary)
        self.assertIn("1601-EQ", export.tie_summary)
        self.assertIn("withholding payable movement", export.tie_summary)
        self.assertTrue(base64.b64decode(export.xlsx_file).startswith(b"PK"))
