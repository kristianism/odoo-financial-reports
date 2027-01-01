# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import json
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase

GOLDEN_PURCHASES = (
    "D123456789|000|ACME TRADING PH CORP|000001000.00|000000000.00|000000000.00|000000120.00|NONE        \n"
)


@tagged("post_install", "-at_install")
class TestL10nPhSlspPurchases(FinancialReportCase):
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
            {"name": "Synthetic Supplier", "is_company": True, "vat": "987654321000", "street": "45 Supplier Street", "city": "Makati City", "zip": "1200"}
        )
        cls.vat_tax = cls.env["account.tax"].create(
            {"name": "12% VAT Purchases Test", "amount": 12.0, "amount_type": "percent", "type_tax_use": "purchase"}
        )
        cls.env["report.tax.classification"].create({"tax_id": cls.vat_tax.id, "vat_classification": "taxable"})
        cls.bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": cls.vendor.id,
                "invoice_date": date(2026, 2, 10),
                "date": date(2026, 2, 10),
                "invoice_line_ids": [
                    (0, 0, {"name": "Inventory purchase", "account_id": cls.expense_account.id, "quantity": 1, "price_unit": 1000.0, "tax_ids": [(6, 0, [cls.vat_tax.id])]})
                ],
            }
        )
        cls.bill.action_post()
        cls.config = cls.env["l10n_ph.slsp.purchase.config"].create(
            {
                "company_id": cls.company.id,
                "effective_date": date(2026, 1, 1),
                "threshold": 500.0,
                "credit_note_method": "net_current",
            }
        )

    def _export(self, date_from, date_to):
        return self.env["l10n_ph.export.slsp.purchases"].create(
            {"company_id": self.company.id, "date_from": date_from, "date_to": date_to}
        )

    def test_slsp_purchases_dat_golden_file_and_round_trip(self):
        schema = self.env["l10n_ph.export.schema"].resolve("slsp_purchases", date(2026, 2, 10))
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
                    "netting": "none",
                }
            }
        ]
        self.assertEqual(renderer.render(schema, rows), GOLDEN_PURCHASES)
        self.assertTrue(renderer.verify_round_trip(GOLDEN_PURCHASES, schema, rows))

    def test_purchases_tie_threshold_configuration_and_round_trip(self):
        export = self._export(date(2026, 1, 1), date(2026, 3, 31))
        export.action_generate_slsp_purchases()
        self.assertEqual(export.dataset_count, 1)
        self.assertTrue(export.threshold_met)
        self.assertAlmostEqual(export.threshold_applied, 500.0)
        self.assertAlmostEqual(export.total_vatable, 1000.0)
        self.assertAlmostEqual(export.total_vat, 120.0)
        dat_text = base64.b64decode(export.dat_file).decode("utf-8")
        self.assertTrue(dat_text.startswith("D987654321|000|SYNTHETIC SUPPLIER"))
        self.assertTrue(dat_text.endswith("|000000120.00|NONE        \n"))
        schema = self.env["l10n_ph.export.schema"].resolve("slsp_purchases", date(2026, 3, 31))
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
                    "netting": row["netting"],
                }
            }
            for row in json.loads(export.dataset_json)
        ]
        self.assertEqual(dat_text, self.env["l10n_ph.export.renderer"].render(schema, expected))
        self.assertIn("purchase tax lines", export.tie_summary)
        self.assertIn("input VAT 120.00", export.tie_summary)
        self.assertIn("threshold 500.0", export.tie_summary)
        self.assertTrue(base64.b64decode(export.xlsx_file).startswith(b"PK"))
        self.config.threshold = 2000.0
        blocked = self._export(date(2026, 1, 1), date(2026, 3, 31))
        with self.assertRaisesRegex(UserError, "not offered.*2000"):
            blocked.action_generate_slsp_purchases()

    def test_prior_quarter_credit_note_needs_method_cn_001_and_appears_line_by_line(self):
        original = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.vendor.id,
                "invoice_date": date(2025, 12, 15),
                "date": date(2025, 12, 15),
                "invoice_line_ids": [
                    (0, 0, {"name": "Old purchase", "account_id": self.expense_account.id, "price_unit": 300.0, "tax_ids": [(6, 0, [self.vat_tax.id])]})
                ],
            }
        )
        original.action_post()
        credit = self.env["account.move"].create(
            {
                "move_type": "in_refund",
                "partner_id": self.vendor.id,
                "reversed_entry_id": original.id,
                "invoice_date": date(2026, 2, 15),
                "date": date(2026, 2, 15),
                "invoice_line_ids": [
                    (0, 0, {"name": "Credit", "account_id": self.expense_account.id, "price_unit": 100.0, "tax_ids": [(6, 0, [self.vat_tax.id])]})
                ],
            }
        )
        credit.action_post()
        self.env["l10n_ph.slsp.purchase.config"].create(
            {
                "company_id": self.company.id,
                "effective_date": date(2026, 2, 1),
                "threshold": -500.0,
                "credit_note_method": False,
            }
        )
        export = self._export(date(2026, 2, 10), date(2026, 2, 20))
        with self.assertRaisesRegex(UserError, "CN-001"):
            export.action_generate_slsp_purchases()
        latest = self.env["l10n_ph.slsp.purchase.config"].resolve(self.company, date(2026, 2, 20))
        latest.credit_note_method = "prior_line"
        export.action_generate_slsp_purchases()
        rows = json.loads(export.dataset_json)
        credit_rows = [row for row in rows if row["credit_note"]]
        self.assertEqual(len(credit_rows), 1)
        self.assertEqual(credit_rows[0]["netting"], "PRIOR_LINE")
        self.assertAlmostEqual(credit_rows[0]["vatable"], -100.0)
        self.assertIn("PRIOR_LINE", base64.b64decode(export.dat_file).decode("utf-8"))
