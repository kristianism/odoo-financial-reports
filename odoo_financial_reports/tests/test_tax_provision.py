# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestTaxProvision(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.output_vat_account = Account.create(
            {"name": "TP Output VAT", "code": "219330", "account_type": "liability_current"}
        )
        cls.partner = cls.env["res.partner"].create({"name": "TP Customer", "vat": "987-654-321-000"})
        cls.sale_journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
        ) or cls.env["account.journal"].create(
            {"name": "TP Sales", "code": "TPSS", "type": "sale", "company_id": cls.company.id}
        )

    def _register(self, loss_year, original, carryforward=3):
        return self.env["report.nolco.register"].create(
            {
                "company_id": self.company.id,
                "loss_year": loss_year,
                "original_amount": original,
                "carryforward_years": carryforward,
            }
        )

    def _wizard(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 12, 31),
        }
        vals.update(kw)
        return self.env["report.book.tax.wizard"].create(vals)

    def test_accounting_profit_plus_differences_minus_nolco_equals_taxable_income(self):
        self._post_move(
            date(2026, 3, 1),
            [(self.asset_account, 1000.0, 0, "sale"), (self.income_account, 0, 1000.0, "sale")],
        )
        self._post_move(
            date(2026, 3, 2),
            [(self.expense_account, 400.0, 0, "expense"), (self.asset_account, 0, 400.0, "expense")],
        )
        register = self._register(2023, 500.0)
        self.env["report.nolco.usage"].create(
            {"nolco_id": register.id, "usage_year": 2026, "amount": 200.0}
        )
        wizard = self._wizard(
            tax_rate=25.0,
            permanent_line_ids=[(0, 0, {"name": "Non-deductible fine", "amount": 100.0})],
        )
        wizard.action_generate()
        self.assertAlmostEqual(wizard.accounting_profit, 600.0)
        self.assertAlmostEqual(wizard.permanent_total, 100.0)
        self.assertAlmostEqual(wizard.nolco_used, 200.0)
        self.assertAlmostEqual(wizard.taxable_income, 500.0)
        self.assertAlmostEqual(wizard.tax_provision, 125.0)
        text = wizard.reconciliation_text
        self.assertIn("Accounting profit: 600.00", text)
        self.assertIn("Permanent differences: 100.00", text)
        self.assertIn("NOLCO used: 200.00", text)
        self.assertIn("Taxable income (1 + 2 - 3): 500.00", text)
        schedule = wizard.nolco_line_ids.filtered(lambda line: line.nolco_id == register)
        self.assertEqual(len(schedule), 1)
        self.assertAlmostEqual(schedule.used_in_year, 200.0)
        self.assertAlmostEqual(schedule.remaining_amount, 300.0)
        self.assertEqual(schedule.expiry_year, 2026)
        self.assertEqual(schedule.expiry_flag, "expiring")
        self.assertEqual(wizard.nolco_expiring_count, 1)

    def test_nolco_schedule_flags_expiry_within_the_year(self):
        expired = self._register(2022, 100.0)
        expiring = self._register(2023, 500.0)
        open_register = self._register(2024, 300.0)
        wizard = self._wizard()
        wizard.action_generate()
        lines = {line.nolco_id: line for line in wizard.nolco_line_ids}
        self.assertEqual(lines[expired].expiry_flag, "expired")
        self.assertEqual(lines[expiring].expiry_flag, "expiring")
        self.assertEqual(lines[open_register].expiry_flag, "ok")
        self.assertEqual(wizard.nolco_expired_count, 1)
        self.assertEqual(wizard.nolco_expiring_count, 1)

    def test_unresolved_tax_classification_is_an_exception_not_a_zero(self):
        tax_group = self.env["account.tax.group"].create(
            {"name": "TP VAT 12", "country_id": self.company.country_id.id}
        )
        tax = self.env["account.tax"].create(
            {
                "name": "TP Unclassified Output VAT",
                "amount": 12.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "company_id": self.company.id,
                "tax_group_id": tax_group.id,
                "invoice_repartition_line_ids": [
                    (0, 0, {"repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"repartition_type": "tax", "factor_percent": 100, "account_id": self.output_vat_account.id}),
                ],
                "refund_repartition_line_ids": [
                    (0, 0, {"repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"repartition_type": "tax", "factor_percent": 100, "account_id": self.output_vat_account.id}),
                ],
            }
        )
        invoice = self.env["account.move"].with_company(self.company).create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "journal_id": self.sale_journal.id,
                "invoice_date": date(2026, 1, 10),
                "date": date(2026, 1, 10),
                "invoice_date_due": date(2026, 2, 10),
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "TP services",
                            "quantity": 1,
                            "price_unit": 1000.0,
                            "account_id": self.income_account.id,
                            "tax_ids": [(6, 0, [tax.id])],
                        },
                    )
                ],
            }
        )
        invoice.action_post()
        wizard = self._wizard(date_from=date(2026, 1, 1), date_to=date(2026, 1, 31))
        wizard.action_generate()
        self.assertEqual(wizard.tax_exception_count, 1)
        exception = wizard.tax_exception_line_ids[0]
        self.assertEqual(exception.tax_id, tax)
        self.assertEqual(exception.reason, "Tax line has no VAT classification")
        self.assertAlmostEqual(exception.amount, 120.0)
        self.assertNotEqual(wizard.unclassified_tax_amount, 0.0)
        self.assertAlmostEqual(wizard.unclassified_tax_amount, 120.0)
