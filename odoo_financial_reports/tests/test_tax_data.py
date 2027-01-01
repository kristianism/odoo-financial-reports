# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestTaxData(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.output_vat_account = Account.create(
            {"name": "TD Output VAT", "code": "219310", "account_type": "liability_current"}
        )
        cls.input_vat_account = Account.create(
            {"name": "TD Input VAT", "code": "119310", "account_type": "asset_current"}
        )
        cls.withholding_account = Account.create(
            {"name": "TD Withholding Payable", "code": "219320", "account_type": "liability_current"}
        )
        cls.payable_account = Account.create(
            {"name": "TD Payable", "code": "229310", "account_type": "liability_payable", "reconcile": True}
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "TD Customer", "vat": "123-456-789-000"}
        )
        tax_group = cls.env["account.tax.group"].create(
            {"name": "TD VAT 12", "country_id": cls.company.country_id.id}
        )
        cls.sale_tax = cls._make_tax("TD Output VAT 12", "sale", 12.0, cls.output_vat_account, tax_group)
        cls.purchase_tax = cls._make_tax("TD Input VAT 12", "purchase", 12.0, cls.input_vat_account, tax_group)
        cls.withholding_tax = cls._make_tax(
            "TD CWT 10", "purchase", -10.0, cls.withholding_account, tax_group
        )
        cls.env["report.tax.classification"].create(
            {
                "tax_id": cls.sale_tax.id,
                "vat_classification": "taxable",
                "description": "Output VAT 12%",
            }
        )
        cls.env["report.tax.classification"].create(
            {
                "tax_id": cls.purchase_tax.id,
                "vat_classification": "taxable",
                "description": "Input VAT 12%",
            }
        )
        cls.env["report.tax.classification"].create(
            {
                "tax_id": cls.withholding_tax.id,
                "vat_classification": "withholding",
                "atc_code": "WC190",
                "withholding_account_id": cls.withholding_account.id,
            }
        )
        cls.sale_journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
        ) or cls.env["account.journal"].create(
            {"name": "TD Sales", "code": "TDSS", "type": "sale", "company_id": cls.company.id}
        )
        cls.purchase_journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "purchase")], limit=1
        ) or cls.env["account.journal"].create(
            {"name": "TD Purchases", "code": "TDPU", "type": "purchase", "company_id": cls.company.id}
        )

    @classmethod
    def _make_tax(cls, name, tax_use, amount, account, tax_group):
        return cls.env["account.tax"].create(
            {
                "name": name,
                "amount": amount,
                "amount_type": "percent",
                "type_tax_use": tax_use,
                "company_id": cls.company.id,
                "tax_group_id": tax_group.id,
                "invoice_repartition_line_ids": [
                    (0, 0, {"repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"repartition_type": "tax", "factor_percent": 100, "account_id": account.id}),
                ],
                "refund_repartition_line_ids": [
                    (0, 0, {"repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"repartition_type": "tax", "factor_percent": 100, "account_id": account.id}),
                ],
            }
        )

    def _move(self, move_type, journal, amount, tax_ids, name=None):
        vals = {
            "move_type": move_type,
            "partner_id": self.partner.id,
            "journal_id": journal.id,
            "invoice_date": date(2026, 1, 10),
            "date": date(2026, 1, 10),
            "invoice_date_due": date(2026, 2, 10),
            "invoice_line_ids": [
                (
                    0,
                    0,
                    {
                        "name": "TD services",
                        "quantity": 1,
                        "price_unit": amount,
                        "account_id": self.income_account.id,
                        "tax_ids": [(6, 0, tax_ids)],
                    },
                )
            ],
        }
        if move_type == "in_invoice":
            vals["invoice_line_ids"][0][2]["account_id"] = self.expense_account.id
        if name:
            vals["name"] = name
        move = self.env["account.move"].with_company(self.company).create(vals)
        move.action_post()
        return move

    def _vat_wizard(self):
        wizard = self.env["report.vat.wizard"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        wizard.action_generate()
        return wizard

    def test_output_and_input_vat_tie_to_posted_tax_lines_and_oca(self):
        self._move("out_invoice", self.sale_journal, 1000.0, [self.sale_tax.id])
        self._move("in_invoice", self.purchase_journal, 500.0, [self.purchase_tax.id])
        wizard = self._vat_wizard()
        self.assertEqual(len(wizard.vat_line_ids), 2)
        for line in wizard.vat_line_ids:
            self.assertEqual(line.move_line_id.parent_state, "posted")
            expected = -line.move_line_id.balance if line.direction == "output" else line.move_line_id.balance
            self.assertAlmostEqual(line.tax_amount, expected)
            self.assertEqual(line.classification, "taxable")
        self.assertAlmostEqual(wizard.output_vat_total, 120.0)
        self.assertAlmostEqual(wizard.input_vat_total, 60.0)
        self.assertAlmostEqual(wizard.oca_output_total, 120.0)
        self.assertAlmostEqual(wizard.oca_input_total, 60.0)
        self.assertEqual(wizard.output_difference, 0.0)
        self.assertEqual(wizard.input_difference, 0.0)
        self.assertEqual(wizard.output_state, "pass")
        self.assertEqual(wizard.input_state, "pass")
        self.assertEqual(wizard.unclassified_count, 0)
        self.assertAlmostEqual(wizard.output_taxable, 120.0)
        self.assertAlmostEqual(wizard.input_taxable, 60.0)

    def test_unclassified_tax_line_is_reported_not_defaulted(self):
        tax_group = self.env["account.tax.group"].create(
            {"name": "TD VAT 5", "country_id": self.company.country_id.id}
        )
        unclassified_tax = self._make_tax(
            "TD Unclassified 5", "sale", 5.0, self.output_vat_account, tax_group
        )
        self._move("out_invoice", self.sale_journal, 1000.0, [unclassified_tax.id])
        wizard = self._vat_wizard()
        self.assertEqual(len(wizard.vat_line_ids), 1)
        line = wizard.vat_line_ids[0]
        self.assertFalse(line.classification)
        self.assertEqual(wizard.unclassified_count, 1)
        self.assertEqual(wizard.output_taxable, 0.0)
        self.assertNotEqual(wizard.output_state, "pass")

    def test_withholding_by_atc_and_partner_ties(self):
        # a vendor bill with the withholding tax: 1000 base, 100 withheld, 900 payable
        self._move("in_invoice", self.purchase_journal, 1000.0, [self.withholding_tax.id])
        wizard = self._vat_wizard()
        self.assertEqual(len(wizard.withholding_line_ids), 1)
        line = wizard.withholding_line_ids[0]
        self.assertEqual(line.atc_code, "WC190")
        self.assertEqual(line.partner_id, self.partner)
        self.assertAlmostEqual(line.withholding_amount, 100.0)
        self.assertAlmostEqual(line.payable_movement, 100.0)
        self.assertEqual(line.difference, 0.0)
        self.assertAlmostEqual(wizard.withholding_total, 100.0)
        self.assertAlmostEqual(wizard.withholding_movement, 100.0)
        self.assertEqual(wizard.withholding_difference, 0.0)
        self.assertEqual(wizard.withholding_state, "pass")
        self.assertEqual(wizard.input_vat_total, 0.0)

    def test_document_books_extract_and_series_gaps(self):
        first = self._move(
            "out_invoice", self.sale_journal, 100.0, [], name="INV/2026/00001"
        )
        third = self._move(
            "out_invoice", self.sale_journal, 300.0, [], name="INV/2026/00003"
        )
        self._move("in_invoice", self.purchase_journal, 200.0, [])
        wizard = self.env["report.document.book.wizard"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        wizard.action_generate()
        self.assertEqual(wizard.sales_line_count, 2)
        self.assertEqual(wizard.purchase_line_count, 1)
        sales = wizard.book_line_ids.filtered(lambda line: line.book_type == "sales")
        self.assertEqual({line.document_name for line in sales}, {first.name, third.name})
        for line in sales:
            self.assertEqual(line.partner_tin, "123-456-789-000")
            self.assertEqual(line.series_prefix, "INV/2026/")
        self.assertEqual(wizard.gap_count, 1)
        gap = wizard.gap_line_ids[0]
        self.assertEqual(gap.series_prefix, "INV/2026/")
        self.assertEqual(gap.missing_number, 2)
        self.assertFalse(gap.explanation)
        self.assertEqual(wizard.unexplained_gap_count, 1)
        gap.write({"explanation": "Sequence 00002 voided and filed"})
        self.assertEqual(wizard.unexplained_gap_count, 0)
