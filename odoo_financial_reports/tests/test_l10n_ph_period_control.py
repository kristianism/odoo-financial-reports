# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import json
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestL10nPhPeriodControl(FinancialReportCase):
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
        cls.customer = cls.env["res.partner"].create({"name": "Synthetic Customer", "is_company": True, "vat": "987654321000"})
        cls.vendor = cls.env["res.partner"].create({"name": "Synthetic Supplier", "is_company": True, "vat": "111222333000"})
        cls.sale_tax = cls.env["account.tax"].create({"name": "12% VAT Sales PC", "amount": 12.0, "amount_type": "percent", "type_tax_use": "sale"})
        cls.purchase_tax = cls.env["account.tax"].create({"name": "12% VAT Purchases PC", "amount": 12.0, "amount_type": "percent", "type_tax_use": "purchase"})
        cls.env["report.tax.classification"].create(
            [
                {"tax_id": cls.sale_tax.id, "vat_classification": "taxable"},
                {"tax_id": cls.purchase_tax.id, "vat_classification": "taxable"},
            ]
        )
        invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.customer.id,
                "invoice_date": date(2026, 2, 10),
                "invoice_line_ids": [(0, 0, {"name": "Sale", "account_id": cls.income_account.id, "price_unit": 1000.0, "tax_ids": [(6, 0, [cls.sale_tax.id])]})],
            }
        )
        invoice.action_post()
        bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": cls.vendor.id,
                "invoice_date": date(2026, 2, 11),
                "invoice_line_ids": [(0, 0, {"name": "Purchase", "account_id": cls.expense_account.id, "price_unit": 2000.0, "tax_ids": [(6, 0, [cls.purchase_tax.id])]})],
            }
        )
        bill.action_post()

    def test_carry_forward_computed_from_posted_data_and_ties_to_control(self):
        q1 = self.env["l10n_ph.period.control"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        q1.action_compute()
        self.assertTrue(q1.tie_check())
        q2 = self.env["l10n_ph.period.control"].create(
            {"company_id": self.company.id, "date_from": date(2026, 4, 1), "date_to": date(2026, 6, 30)}
        )
        q2.action_compute()
        # Q1 output VAT 120.00 and input VAT 240.00 -> excess input VAT carried into Q2 is 120.00
        self.assertAlmostEqual(q2.excess_input_vat_carried, 120.0)
        self.assertTrue(q2.tie_check())
        q2.excess_input_vat_carried = 1.0
        with self.assertRaisesRegex(UserError, "Period control tie failed"):
            q2.tie_check()
        q2.action_compute()
        self.assertAlmostEqual(q2.excess_input_vat_carried, 120.0)

    def test_prior_version_comparison_shows_delta_and_documents(self):
        period = {"company": self.company, "filing_type": "slsp_sales", "schema_version": "1.0", "period_start": date(2026, 1, 1), "period_end": date(2026, 3, 31)}
        prior_content = json.dumps(
            [
                {"document": "BILL/2026/0001", "vatable": 1000.0, "vat": 120.0},
                {"document": "BILL/2026/0002", "vatable": 500.0, "vat": 60.0},
            ]
        ).encode()
        current_content = json.dumps(
            [
                {"document": "BILL/2026/0001", "vatable": 1100.0, "vat": 132.0},
                {"document": "BILL/2026/0003", "vatable": 300.0, "vat": 36.0},
            ]
        ).encode()
        prior = self.env["l10n_ph.export.run"].register(**period, content=prior_content)
        current = self.env["l10n_ph.export.run"].register(**period, content=current_content)
        compare = self.env["l10n_ph.export.version.compare"].create(
            {"company_id": self.company.id, "filing_type": "slsp_sales", "period_start": date(2026, 1, 1), "period_end": date(2026, 3, 31)}
        )
        compare.action_compare()
        self.assertEqual(compare.prior_run_id, prior)
        self.assertEqual(compare.current_run_id, current)
        lines = {(line.document, line.field_name): line for line in compare.line_ids}
        self.assertIn(("BILL/2026/0001", "vatable"), lines)
        self.assertAlmostEqual(lines[("BILL/2026/0001", "vatable")].delta, 100.0)
        self.assertAlmostEqual(lines[("BILL/2026/0001", "vat")].delta, 12.0)
        self.assertAlmostEqual(lines[("BILL/2026/0002", "vatable")].delta, -500.0)
        self.assertAlmostEqual(lines[("BILL/2026/0003", "vat")].delta, 36.0)
        self.assertIn("BILL/2026/0002", compare.tie_summary)
        self.assertIn("version 1 against version 2", compare.tie_summary)
        self.assertIn("BILL/2026/0003", compare.tie_summary)

    def test_reopening_prior_quarter_recomputes_without_mutating_stored_run(self):
        run = self.env["l10n_ph.export.run"].register(
            company=self.company,
            filing_type="2550q",
            schema_version="1.0",
            period_start=date(2026, 1, 1),
            period_end=date(2026, 3, 31),
            content=b"original 2550q content",
        )
        q1 = self.env["l10n_ph.period.control"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 3, 31)}
        )
        q1.action_compute()
        self.assertEqual(q1.prior_version_filed, 1)
        q2 = self.env["l10n_ph.period.control"].create(
            {"company_id": self.company.id, "date_from": date(2026, 4, 1), "date_to": date(2026, 6, 30)}
        )
        q2.action_compute()
        self.assertAlmostEqual(q2.excess_input_vat_carried, 120.0)
        stored_hash = run.file_hash
        stored_snapshot = run.content_snapshot
        extra_bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.vendor.id,
                "invoice_date": date(2026, 3, 10),
                "invoice_line_ids": [(0, 0, {"name": "Late purchase", "account_id": self.expense_account.id, "price_unit": 1000.0, "tax_ids": [(6, 0, [self.purchase_tax.id])]})],
            }
        )
        extra_bill.action_post()
        q1.action_reopen()
        q2.action_compute()
        self.assertEqual(run.version, 1)
        self.assertEqual(run.file_hash, stored_hash)
        self.assertEqual(run.content_snapshot, stored_snapshot)
        self.assertTrue(run.verify_content(b"original 2550q content"))
        self.assertAlmostEqual(q2.excess_input_vat_carried, 240.0)
        self.assertEqual(q1.prior_version_filed, 1)
        self.assertTrue(q1.tie_check())
        self.assertTrue(q2.tie_check())
