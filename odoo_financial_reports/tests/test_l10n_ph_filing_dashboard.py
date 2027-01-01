# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestL10nPhFilingDashboard(FinancialReportCase):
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
            {"name": "VAT Payable Dashboard", "code": "VATDASH", "account_type": "liability_current"}
        )
        cls.wrong_vat = cls.env["account.account"].with_company(cls.company).create(
            {"name": "VAT Payable Dashboard Wrong", "code": "VATWRONG", "account_type": "liability_current"}
        )
        cls.wh_account = cls.env["account.account"].with_company(cls.company).create(
            {"name": "WH Payable Dashboard", "code": "WHDASH", "account_type": "liability_current"}
        )
        cls.customer = cls.env["res.partner"].create(
            {"name": "Synthetic Customer", "is_company": True, "vat": "987654321000"}
        )
        cls.vendor = cls.env["res.partner"].create(
            {"name": "Synthetic Supplier", "is_company": True, "vat": "111222333000"}
        )

        def invoice_lines():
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
            {"name": "12% VAT Sales Dashboard", "amount": 12.0, "amount_type": "percent", "type_tax_use": "sale", "invoice_repartition_line_ids": invoice_lines(), "refund_repartition_line_ids": refund_lines()}
        )
        cls.purchase_tax = cls.env["account.tax"].create(
            {"name": "12% VAT Purchases Dashboard", "amount": 12.0, "amount_type": "percent", "type_tax_use": "purchase", "invoice_repartition_line_ids": invoice_lines(), "refund_repartition_line_ids": refund_lines()}
        )
        cls.wh_tax = cls.env["account.tax"].create(
            {
                "name": "WI010 Dashboard Withholding",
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
            [
                {"tax_id": cls.sale_tax.id, "vat_classification": "taxable"},
                {"tax_id": cls.purchase_tax.id, "vat_classification": "taxable"},
                {"tax_id": cls.wh_tax.id, "vat_classification": "withholding", "atc_code": "WI010", "withholding_account_id": cls.wh_account.id},
            ]
        )
        cls.invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.customer.id,
                "invoice_date": date(2026, 2, 10),
                "invoice_line_ids": [(0, 0, {"name": "Sale", "account_id": cls.income_account.id, "price_unit": 1000.0, "tax_ids": [(6, 0, [cls.sale_tax.id])]})],
            }
        )
        cls.invoice.action_post()
        cls.bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": cls.vendor.id,
                "invoice_date": date(2026, 2, 11),
                "invoice_line_ids": [(0, 0, {"name": "Purchase", "account_id": cls.expense_account.id, "price_unit": 500.0, "tax_ids": [(6, 0, [cls.purchase_tax.id, cls.wh_tax.id])]})],
            }
        )
        cls.bill.action_post()
        cls.env["l10n_ph.slsp.purchase.config"].create(
            {"company_id": cls.company.id, "effective_date": date(2026, 1, 1), "threshold": 100.0, "credit_note_method": "net_current"}
        )

    def _dashboard(self, vat_account=None):
        return self.env["l10n_ph.filing.dashboard"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 3, 31),
                "vat_payable_account_id": (vat_account or self.vat_payable).id,
            }
        )

    def test_dashboard_lists_every_filing_with_control_total_and_state_without_writes(self):
        moves_before = self.env["account.move"].search_count([("company_id", "=", self.company.id)])
        lines_before = self.env["account.move.line"].search_count([("company_id", "=", self.company.id)])
        dashboard = self._dashboard()
        dashboard.action_refresh()
        self.assertEqual(len(dashboard.line_ids), 8)
        for line in dashboard.line_ids:
            self.assertIn(line.assertion_state, ("pass", "fail"))
            self.assertIsNotNone(line.control_total)
        by_type = {line.filing_type: line for line in dashboard.line_ids}
        self.assertEqual(by_type["2550q"].assertion_state, "pass")
        self.assertAlmostEqual(by_type["2550q"].control_total, 120.0)
        self.assertEqual(by_type["slsp_sales"].assertion_state, "pass")
        self.assertAlmostEqual(by_type["slsp_sales"].control_total, 120.0)
        self.assertEqual(by_type["2307"].assertion_state, "pass")
        self.assertAlmostEqual(by_type["2307"].control_total, 50.0)
        self.assertEqual(self.env["account.move"].search_count([("company_id", "=", self.company.id)]), moves_before)
        self.assertEqual(self.env["account.move.line"].search_count([("company_id", "=", self.company.id)]), lines_before)

    def test_failing_control_tie_blocks_and_names_account_and_difference(self):
        dashboard = self._dashboard(vat_account=self.wrong_vat)
        with self.assertRaisesRegex(UserError, r"VATWRONG.*difference 60\.00"):
            dashboard.run_filing("2550q")
        dashboard.action_refresh()
        line = dashboard.line_ids.filtered(lambda row: row.filing_type == "2550q")
        self.assertEqual(line.assertion_state, "fail")
        self.assertIn("VATWRONG", line.assertion_message)
        self.assertIn("difference 60.00", line.assertion_message)

    def test_exception_drills_through_to_causing_documents(self):
        exception = self.env["l10n_ph.export.exception"].create(
            {
                "company_id": self.company.id,
                "severity": "blocking",
                "rule_code": "VAT-001",
                "filing_type": "2550q",
                "partner_id": self.vendor.id,
                "move_id": self.bill.id,
                "document_name": self.bill.name,
                "message": "Synthetic exception for drill-through",
            }
        )
        dashboard = self._dashboard()
        dashboard.action_refresh()
        line = dashboard.line_ids.filtered(lambda row: row.filing_type == "2550q")
        self.assertIn(exception, line.exception_ids)
        action = exception.action_open_documents()
        self.assertEqual(action["res_model"], "account.move")
        self.assertEqual(action["domain"], [("id", "in", [self.bill.id])])
