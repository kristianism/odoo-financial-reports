# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderStatutory(FinancialReportCase):
    @classmethod
    def _post_class_move(cls, day, lines):
        move = cls.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": cls.journal.id,
                "date": day,
                "line_ids": [
                    (0, 0, {"account_id": account.id, "debit": debit, "credit": credit, "name": label})
                    for account, debit, credit, label in lines
                ],
            }
        )
        move.action_post()
        return move

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({"fiscalyear_last_month": "12", "fiscalyear_last_day": 31})
        cls._post_class_move(
            date(2026, 1, 10),
            [(cls.asset_account, 1000.0, 0.0, "sale"), (cls.income_account, 0.0, 1000.0, "sale")],
        )
        cls._post_class_move(
            date(2026, 1, 12),
            [(cls.expense_account, 400.0, 0.0, "expense"), (cls.asset_account, 0.0, 400.0, "expense")],
        )
        cls.statutory = cls.env.ref("odoo_financial_reports.report_definition_statutory_income_statement")
        cls.balance_statutory = cls.env.ref("odoo_financial_reports.report_definition_statutory_balance_sheet")

    def test_statutory_definitions_loaded_from_module_data_and_read_only(self):
        self.assertTrue(self.statutory.is_statutory)
        self.assertEqual(self.statutory.statement_code, "income_statement")
        self.assertEqual(self.statutory.file_basename, "income_statement")
        self.assertTrue(self.statutory.row_ids)
        self.assertEqual({row.key for row in self.statutory.row_ids}, {"revenue", "expenses", "net_income"})
        self.assertEqual({col.key for col in self.statutory.column_ids}, {"current", "prior"})
        self.assertTrue(self.balance_statutory.is_statutory)
        self.assertEqual(self.balance_statutory.statement_code, "balance_sheet")
        self.assertEqual(
            {row.key for row in self.balance_statutory.row_ids},
            {"assets", "liabilities", "equity", "total_liabilities_equity"},
        )
        with self.assertRaisesRegex(UserError, "Statutory definitions are read-only"):
            self.statutory.write({"name": "Tampered statutory"})
        self.statutory.with_context(install_mode=True).write({"name": "Statement of Comprehensive Income (Statutory)"})
        with self.assertRaisesRegex(UserError, "Statutory definitions are read-only"):
            self.statutory.write({"name": "Tampered statutory"})
        form_arch = self.env["report.definition"].get_view(view_type="form")["arch"]
        self.assertIn("Statutory definition: read-only", form_arch)

    def test_clone_marker_banner_file_name_and_editable_account_selection(self):
        action = self.statutory.action_clone_custom()
        clone = self.env["report.definition"].browse(action["res_id"])
        self.assertFalse(clone.is_statutory)
        self.assertFalse(clone.statement_code)
        self.assertNotEqual(clone.file_basename, self.statutory.file_basename)
        self.assertTrue(clone.file_basename.startswith("custom_"))
        self.assertEqual(clone.custom_marker, "CUSTOM")
        self.assertIn("Management report - CUSTOM", clone.header_banner)
        self.assertEqual(clone.source_statutory_id, self.statutory)
        self.assertEqual(len(clone.row_ids), len(self.statutory.row_ids))
        for row in self.statutory.row_ids:
            clone_row = clone.row_ids.filtered(lambda item: item.key == row.key)
            self.assertEqual(clone_row.account_types, row.account_types)
            self.assertEqual(clone_row.subtotal_keys, row.subtotal_keys)
        self.assertEqual({col.key for col in clone.column_ids}, {"current", "prior"})
        clone.write({"name": "Custom management P&L"})
        self.assertEqual(clone.current_version, 2)
        with self.assertRaisesRegex(ValidationError, "cannot reuse a statutory statement code"):
            with self.env.cr.savepoint():
                clone.write({"statement_code": "income_statement"})
        custom_source = self.env["report.definition"].create(
            {"company_id": self.company.id, "name": "Account selected custom", "owner_id": self.env.user.id}
        )
        self.env["report.definition.row"].create(
            {
                "definition_id": custom_source.id,
                "key": "income",
                "label": "Income",
                "section": "income",
                "display_sign": "inverted",
                "account_ids": [(6, 0, [self.income_account.id])],
            }
        )
        copied = self.env["report.definition"].browse(custom_source.action_clone_custom()["res_id"])
        self.assertEqual(copied.row_ids.account_ids, self.income_account)
        self.assertFalse(copied.is_statutory)
        self.assertEqual(copied.custom_marker, "CUSTOM")

    def test_compare_with_statutory_lists_line_and_amount_differences(self):
        clone = self.env["report.definition"].browse(self.statutory.action_clone_custom()["res_id"])
        expenses_row = clone.row_ids.filtered(lambda row: row.key == "expenses")
        expenses_row.write({"account_types": "expense_direct_cost", "label": "Operating costs"})
        comparison = clone.compare_with_statutory(self.company, date(2026, 1, 31))
        fields = {(item["key"], item["field"]) for item in comparison["line_differences"]}
        self.assertIn(("expenses", "account_types"), fields)
        self.assertIn(("expenses", "label"), fields)
        amounts = {(item["key"], item["column"]): item for item in comparison["amount_differences"]}
        self.assertIn(("expenses", "current"), amounts)
        self.assertAlmostEqual(amounts[("expenses", "current")]["statutory"], 400.0)
        self.assertAlmostEqual(amounts[("expenses", "current")]["clone"], 0.0)
        self.assertAlmostEqual(amounts[("expenses", "current")]["delta"], -400.0)
        self.assertIn("line differences", comparison["summary"])
        self.assertIn("amount differences", comparison["summary"])
