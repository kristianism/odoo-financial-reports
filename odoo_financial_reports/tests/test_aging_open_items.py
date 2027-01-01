# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestAgingAndOpenItems(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.receivable = Account.create(
            {"name": "FR AR", "code": "FRT1200", "account_type": "asset_receivable", "reconcile": True}
        )
        cls.payable = Account.create(
            {"name": "FR AP", "code": "FRT2100", "account_type": "liability_payable", "reconcile": True}
        )
        cls.sale_journal = cls.env["account.journal"].create(
            {"name": "FR Sales", "code": "FRSL", "type": "sale", "company_id": cls.company.id}
        )
        cls.purchase_journal = cls.env["account.journal"].create(
            {"name": "FR Purchase", "code": "FRPR", "type": "purchase", "company_id": cls.company.id}
        )
        partner_vals = {
            "property_account_receivable_id": cls.receivable.id,
            "property_account_payable_id": cls.payable.id,
        }
        cls.customer = cls.env["res.partner"].create(dict(partner_vals, name="FR Customer"))
        cls.customer2 = cls.env["res.partner"].create(dict(partner_vals, name="FR Customer Two"))
        cls.vendor = cls.env["res.partner"].create(dict(partner_vals, name="FR Vendor"))

    def _invoice(self, move_type, partner, amount, invoice_date, due_date=None):
        if move_type.startswith("out"):
            account = self.income_account
            journal = self.sale_journal
        else:
            account = self.expense_account
            journal = self.purchase_journal
        vals = {
            "move_type": move_type,
            "partner_id": partner.id,
            "journal_id": journal.id,
            "invoice_date": invoice_date,
            "date": invoice_date,
            "invoice_line_ids": [
                (
                    0,
                    0,
                    {
                        "name": "line",
                        "quantity": 1,
                        "price_unit": amount,
                        "account_id": account.id,
                        "tax_ids": [(6, 0, [])],
                    },
                )
            ],
        }
        if due_date:
            vals["invoice_date_due"] = due_date
        move = self.env["account.move"].with_company(self.company).create(vals)
        move.action_post()
        return move

    def _aging(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "account_type": "receivable",
        }
        vals.update(kw)
        return self.env["report.partner.aging"].create(vals)

    def _open_items(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "account_type": "all",
        }
        vals.update(kw)
        return self.env["report.open.items"].create(vals)

    def test_aging_buckets_tie_to_gl_and_partition_items(self):
        self._invoice("out_invoice", self.customer, 1000, date(2025, 11, 15), date(2025, 12, 1))
        self._invoice("out_invoice", self.customer, 500, date(2026, 3, 1), date(2026, 4, 15))
        wizard = self._aging()
        wizard.action_generate()
        self.assertEqual(len(wizard.line_ids), 2)
        buckets = {line.bucket: line for line in wizard.line_ids}
        self.assertEqual(set(buckets), {"90_plus", "current"})
        self.assertAlmostEqual(buckets["90_plus"].amount, 1000.0)
        self.assertAlmostEqual(buckets["current"].amount, 500.0)
        # each document appears once, in exactly one bucket
        service = self.env["report.financial.aging"]
        items = service.get_open_items(wizard, "receivable")
        self.assertEqual(len(items), 2)
        self.assertEqual(len({i["move_line_id"] for i in items}), 2)
        self.assertEqual({i["bucket"] for i in items}, {"90_plus", "current"})
        # assertion ties the bucket total to the GL control account balance
        gl_rows = self.env["report.financial.balance"].get_account_balances(wizard)
        gl_row = next(r for r in gl_rows if r["account_id"] == self.receivable.id)
        self.assertEqual(gl_row["closing"], Decimal("1500.00"))
        ties = wizard.assertion_ids.filtered(lambda a: "FRT1200" in a.name)
        self.assertEqual(len(ties), 1)
        self.assertEqual(ties.state, "pass")
        self.assertEqual(ties.difference, 0.0)
        self.assertAlmostEqual(ties.expected, 1500.0)
        self.assertAlmostEqual(ties.actual, 1500.0)

    def test_overdue_and_current_invoices_land_in_distinct_buckets(self):
        overdue = self._invoice("out_invoice", self.customer, 250, date(2025, 12, 1), date(2026, 1, 15))
        current = self._invoice("out_invoice", self.customer, 400, date(2026, 3, 10), date(2026, 4, 10))
        service = self.env["report.financial.aging"]
        wizard = self._aging()
        items = {i["move_line_id"]: i for i in service.get_open_items(wizard, "receivable")}
        overdue_line = next(line for line in overdue.line_ids if line.account_id == self.receivable)
        current_line = next(line for line in current.line_ids if line.account_id == self.receivable)
        self.assertEqual(items[overdue_line.id]["bucket"], "61_90")
        self.assertEqual(items[current_line.id]["bucket"], "current")
        self.assertNotEqual(items[overdue_line.id]["bucket"], items[current_line.id]["bucket"])

    def test_missing_due_date_gets_its_own_bucket(self):
        move = self._invoice("out_invoice", self.customer, 700, date(2026, 2, 1), date(2026, 2, 15))
        line = next(line for line in move.line_ids if line.account_id == self.receivable)
        self.env.cr.execute("UPDATE account_move_line SET date_maturity = NULL WHERE id = %s", (line.id,))
        wizard = self._aging()
        wizard.action_generate()
        buckets = {pl.bucket: pl for pl in wizard.line_ids}
        self.assertIn("no_due_date", buckets)
        self.assertNotIn("current", buckets)
        self.assertAlmostEqual(buckets["no_due_date"].amount, 700.0)
        # the bucket still ties to the GL
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")

    def test_receivable_credit_balance_is_shown_separately(self):
        self._invoice("out_invoice", self.customer, 1000, date(2026, 2, 1), date(2026, 3, 1))
        self._invoice("out_refund", self.customer2, 400, date(2026, 2, 5), date(2026, 3, 5))
        wizard = self._open_items(account_type="receivable")
        wizard.action_generate()
        by_partner = {line.partner_id: line for line in wizard.line_ids}
        debit_line = by_partner[self.customer]
        credit_line = by_partner[self.customer2]
        self.assertAlmostEqual(debit_line.debit_residual, 1000.0)
        self.assertAlmostEqual(debit_line.credit_residual, 0.0)
        self.assertAlmostEqual(credit_line.debit_residual, 0.0)
        self.assertAlmostEqual(credit_line.credit_residual, 400.0)
        self.assertAlmostEqual(credit_line.net, -400.0)
        # GL closing for the receivable account is the net, and the assertion passes
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
            self.assertEqual(assertion.difference, 0.0)

    def test_payable_debit_balance_is_shown_separately(self):
        self._invoice("in_invoice", self.vendor, 500, date(2026, 2, 10), date(2026, 3, 10))
        self._invoice("in_refund", self.vendor, 200, date(2026, 2, 12), date(2026, 3, 12))
        wizard = self._open_items(account_type="payable")
        wizard.action_generate()
        line = wizard.line_ids.filtered(lambda row: row.partner_id == self.vendor)
        self.assertEqual(len(line), 1)
        self.assertAlmostEqual(line.credit_residual, 500.0)
        self.assertAlmostEqual(line.debit_residual, 200.0)
        self.assertAlmostEqual(line.net, -300.0)
        gl_rows = self.env["report.financial.balance"].get_account_balances(wizard)
        gl_row = next(r for r in gl_rows if r["account_id"] == self.payable.id)
        self.assertEqual(gl_row["closing"], Decimal("-300.00"))
        self.assertEqual(len(wizard.assertion_ids), 1)
        self.assertEqual(wizard.assertion_ids.state, "pass")
        self.assertEqual(wizard.assertion_ids.difference, 0.0)
