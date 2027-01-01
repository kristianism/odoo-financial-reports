# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import json
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase

GOLDEN_QAP = "D123456789|000|ACME TRADING PH CORP|WI010     |000000100.00\n"


@tagged("post_install", "-at_install")
class TestL10nPhQap(FinancialReportCase):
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
            {
                "name": "Synthetic Supplier",
                "is_company": True,
                "vat": "987654321000",
                "street": "45 Supplier Street",
                "city": "Makati City",
                "zip": "1200",
            }
        )
        cls.wh_account = cls.env["account.account"].with_company(cls.company).create(
            {"name": "WH Tax Payable QAP Test", "code": "WHQAPT", "account_type": "liability_current"}
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "WI010 QAP Withholding",
                "amount": -10.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "l10n_ph_atc": "WI010",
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
            {
                "tax_id": cls.tax.id,
                "vat_classification": "withholding",
                "atc_code": "WI010",
                "withholding_account_id": cls.wh_account.id,
            }
        )
        cls.bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": cls.vendor.id,
                "invoice_date": date(2026, 2, 10),
                "date": date(2026, 2, 10),
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Consulting service",
                            "account_id": cls.expense_account.id,
                            "quantity": 1,
                            "price_unit": 1000.0,
                            "tax_ids": [(6, 0, [cls.tax.id])],
                        },
                    )
                ],
            }
        )
        cls.bill.action_post()

    def test_qap_dat_golden_file_and_round_trip(self):
        schema = self.env["l10n_ph.export.schema"].resolve("qap", date(2026, 2, 10))
        self.assertEqual(schema.version, "1.0")
        renderer = self.env["l10n_ph.export.renderer"]
        rows = [
            {
                "record": {
                    "tin": "123456789",
                    "branch": "000",
                    "company_name": "acme trading ph corp",
                    "atc": "WI010",
                    "tax_withheld": "100.00",
                }
            }
        ]
        self.assertEqual(renderer.render(schema, rows), GOLDEN_QAP)
        self.assertTrue(renderer.verify_round_trip(GOLDEN_QAP, schema, rows))

    def test_qap_dat_ties_to_2307_and_withholding_payable_movement(self):
        qap = self.env["l10n_ph.export.qap"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        qap.action_generate_qap()
        self.assertEqual(qap.dataset_count, 1)
        self.assertAlmostEqual(qap.total_withheld, 100.0)
        self.assertEqual(qap.dat_filename, "qap_{}_2026-01-01_2026-03-31.dat".format(self.company.id))
        self.assertEqual(qap.xlsx_filename, "qap_{}_2026-01-01_2026-03-31.xlsx".format(self.company.id))
        dat_text = base64.b64decode(qap.dat_file).decode("utf-8")
        lines = [line for line in dat_text.split("\n") if line]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("D987654321|000|SYNTHETIC SUPPLIER"))
        self.assertIn("WI010", lines[0])
        self.assertTrue(lines[0].endswith("|000000100.00"))
        schema = self.env["l10n_ph.export.schema"].resolve("qap", date(2026, 3, 31))
        dataset_rows = json.loads(qap.dataset_json)
        expected_rows = [
            {
                "record": {
                    "tin": row["tin"],
                    "branch": row["branch"],
                    "company_name": row["company_name"] or row["partner_name"],
                    "atc": row["atc"],
                    "tax_withheld": "{:.2f}".format(row["tax_withheld"]),
                }
            }
            for row in dataset_rows
        ]
        self.assertEqual(dat_text, self.env["l10n_ph.export.renderer"].render(schema, expected_rows))
        wizard = self.env["l10n_ph_2307.wizard"].create(
            {
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 3, 31),
                "moves_to_export": [(6, 0, [self.bill.id])],
            }
        )
        rows_2307, _profile = wizard._build_2307_dataset()
        total_2307 = sum(row["tax_withheld"] for row in rows_2307)
        self.assertAlmostEqual(total_2307, qap.total_withheld)
        self.assertIn("2307 issued total", qap.tie_summary)
        self.assertIn("withholding payable movement", qap.tie_summary)
        self.assertTrue(base64.b64decode(qap.xlsx_file).startswith(b"PK"))
