# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestAllowanceWorksheet(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.receivable = Account.create(
            {"name": "DAW Receivable", "code": "129700", "account_type": "asset_receivable", "reconcile": True}
        )
        cls.partner1 = cls.env["res.partner"].create(
            {"name": "DAW Customer One", "property_account_receivable_id": cls.receivable.id}
        )
        cls.partner2 = cls.env["res.partner"].create(
            {"name": "DAW Customer Two", "property_account_receivable_id": cls.receivable.id}
        )
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
        )
        if not journal:
            journal = cls.env["account.journal"].create(
                {"name": "DAW Sales", "code": "DAWS", "type": "sale", "company_id": cls.company.id}
            )
        cls.sale_journal = journal
        cls.rate_table = cls.env["report.allowance.rate.table"].create(
            {
                "version": "2026.1",
                "company_id": cls.company.id,
                "effective_date": date(2026, 1, 1),
                "line_ids": [
                    (0, 0, {"bucket": "current", "rate": 2.0}),
                    (0, 0, {"bucket": "1_30", "rate": 5.0}),
                    (0, 0, {"bucket": "31_60", "rate": 10.0}),
                    (0, 0, {"bucket": "61_90", "rate": 25.0}),
                    (0, 0, {"bucket": "90_plus", "rate": 50.0}),
                    (0, 0, {"bucket": "no_due_date", "rate": 100.0}),
                ],
            }
        )

    def _invoice(self, partner, amount, invoice_date, due_date):
        move = (
            self.env["account.move"]
            .with_company(self.company)
            .create(
                {
                    "move_type": "out_invoice",
                    "partner_id": partner.id,
                    "journal_id": self.sale_journal.id,
                    "invoice_date": invoice_date,
                    "date": invoice_date,
                    "invoice_date_due": due_date,
                    "invoice_line_ids": [
                        (
                            0,
                            0,
                            {
                                "name": "services",
                                "quantity": 1,
                                "price_unit": amount,
                                "account_id": self.income_account.id,
                                "tax_ids": [(6, 0, [])],
                            },
                        )
                    ],
                }
            )
        )
        move.action_post()
        return move

    def _seed(self):
        self._invoice(self.partner1, 1000.0, date(2025, 12, 1), date(2025, 12, 1))
        self._invoice(self.partner2, 400.0, date(2026, 3, 10), date(2026, 4, 10))

    def _worksheet(self, **kw):
        vals = {
            "name": "DAW-1",
            "company_id": self.company.id,
            "rate_table_id": self.rate_table.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
        }
        vals.update(kw)
        return self.env["report.allowance.worksheet"].create(vals)

    def test_worksheet_total_equals_proposed_allowance(self):
        self._seed()
        worksheet = self._worksheet()
        worksheet.action_generate()
        lines = {line.bucket: line for line in worksheet.line_ids}
        self.assertAlmostEqual(lines["current"].base_amount, 400.0)
        self.assertAlmostEqual(lines["current"].provision_amount, 8.0)
        self.assertAlmostEqual(lines["90_plus"].base_amount, 1000.0)
        self.assertAlmostEqual(lines["90_plus"].provision_amount, 500.0)
        self.assertAlmostEqual(worksheet.total_base, 1400.0)
        self.assertAlmostEqual(worksheet.proposed_allowance, 508.0)
        self.assertAlmostEqual(
            worksheet.proposed_allowance,
            sum(line.provision_amount for line in worksheet.line_ids),
        )

    def test_rate_table_version_and_overrides_print_on_worksheet(self):
        self._seed()
        worksheet = self._worksheet()
        worksheet.write(
            {
                "override_ids": [
                    (
                        0,
                        0,
                        {
                            "partner_id": self.partner1.id,
                            "bucket": "90_plus",
                            "override_rate": 25.0,
                            "reason": "Payment arrangement agreed",
                            "approver_id": self.env.user.id,
                        },
                    )
                ]
            }
        )
        worksheet.action_generate()
        lines = {line.bucket: line for line in worksheet.line_ids}
        self.assertAlmostEqual(lines["90_plus"].provision_amount, 250.0)
        self.assertAlmostEqual(worksheet.proposed_allowance, 258.0)
        self.assertEqual(worksheet.rate_table_version, "2026.1")
        approver = self.env.user.display_name
        self.assertIn("2026.1", worksheet.override_summary)
        self.assertIn("Payment arrangement agreed", worksheet.override_summary)
        self.assertIn(approver, worksheet.override_summary)
        self.assertIn("2026.1", worksheet.worksheet_text)
        self.assertIn("Payment arrangement agreed", worksheet.worksheet_text)
        self.assertIn(approver, worksheet.worksheet_text)
        self.assertIn("Proposed allowance: 258.00", worksheet.worksheet_text)

    def test_override_without_reason_or_approver_is_rejected(self):
        worksheet = self._worksheet()
        with self.assertRaises(ValidationError):
            worksheet.write(
                {
                    "override_ids": [
                        (
                            0,
                            0,
                            {
                                "partner_id": self.partner1.id,
                                "override_rate": 25.0,
                                "approver_id": self.env.user.id,
                            },
                        )
                    ]
                }
            )
        with self.assertRaises(ValidationError):
            worksheet.write(
                {
                    "override_ids": [
                        (
                            0,
                            0,
                            {
                                "partner_id": self.partner1.id,
                                "override_rate": 25.0,
                                "reason": "   ",
                                "approver_id": self.env.user.id,
                            },
                        )
                    ]
                }
            )
        with self.assertRaises(ValidationError):
            worksheet.write(
                {
                    "override_ids": [
                        (
                            0,
                            0,
                            {
                                "partner_id": self.partner1.id,
                                "override_rate": 25.0,
                                "reason": "Reason without approver",
                            },
                        )
                    ]
                }
            )
