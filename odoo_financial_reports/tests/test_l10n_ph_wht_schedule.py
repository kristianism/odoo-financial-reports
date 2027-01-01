# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import json
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestL10nPhWhtSchedule(FinancialReportCase):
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
            {"name": "WH Tax Payable Schedule Test", "code": "WHSCHT", "account_type": "liability_current"}
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "WI010 Schedule Withholding",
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
        for day in (10, 12):
            month = 2 if day == 10 else 3
            bill = cls.env["account.move"].create(
                {
                    "move_type": "in_invoice",
                    "partner_id": cls.vendor.id,
                    "invoice_date": date(2026, month, day),
                    "date": date(2026, month, day),
                    "invoice_line_ids": [
                        (0, 0, {"name": "Consulting", "account_id": cls.expense_account.id, "price_unit": 1000.0, "tax_ids": [(6, 0, [cls.tax.id])]})
                    ],
                }
            )
            bill.action_post()

    def _wizard(self, start, end):
        return self.env["l10n_ph.export.wht.schedule"].create(
            {"company_id": self.company.id, "date_from": start, "date_to": end}
        )

    def test_month_and_quarter_tie_to_withholding_payable_movement(self):
        month = self._wizard(date(2026, 2, 1), date(2026, 2, 28))
        month.action_generate_0619e()
        self.assertEqual(month.period_type, "month")
        self.assertAlmostEqual(month.total_withheld, 100.0)
        self.assertAlmostEqual(month.total_movement, 100.0)
        self.assertEqual(len(month.line_ids), 1)
        self.assertEqual(month.line_ids.atc_code, "WI010")
        self.assertAlmostEqual(month.line_ids.withholding_amount, 100.0)
        self.assertAlmostEqual(month.line_ids.payable_movement, 100.0)
        self.assertAlmostEqual(month.line_ids.difference, 0.0)
        self.assertEqual(month.line_ids.payable_account_id, self.wh_account)
        self.assertIn("0619-E", month.tie_summary)
        quarter = self._wizard(date(2026, 1, 1), date(2026, 3, 31))
        quarter.action_generate_1601eq()
        self.assertEqual(quarter.period_type, "quarter")
        self.assertAlmostEqual(quarter.total_withheld, 200.0)
        self.assertAlmostEqual(quarter.total_movement, 200.0)
        self.assertAlmostEqual(quarter.line_ids.withholding_amount, 200.0)
        self.assertAlmostEqual(quarter.line_ids.difference, 0.0)
        self.assertIn("1601-EQ", quarter.tie_summary)

    def test_both_views_read_the_same_dataset(self):
        monthly_view = self._wizard(date(2026, 1, 1), date(2026, 3, 31))
        quarterly_view = self._wizard(date(2026, 1, 1), date(2026, 3, 31))
        monthly_view.action_generate_0619e()
        quarterly_view.action_generate_1601eq()
        self.assertEqual(json.loads(monthly_view.dataset_json), json.loads(quarterly_view.dataset_json))
        self.assertAlmostEqual(monthly_view.total_withheld, quarterly_view.total_withheld)
        self.assertAlmostEqual(monthly_view.line_ids.withholding_amount, quarterly_view.line_ids.withholding_amount)
        self.assertEqual(monthly_view.period_type, "month")
        self.assertEqual(quarterly_view.period_type, "quarter")
