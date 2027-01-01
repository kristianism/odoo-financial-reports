# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderRow(FinancialReportCase):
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
        cls._post_class_move(
            date(2026, 1, 10),
            [(cls.asset_account, 1000.0, 0.0, "sale"), (cls.income_account, 0.0, 1000.0, "sale")],
        )
        cls._post_class_move(
            date(2026, 1, 12),
            [(cls.expense_account, 400.0, 0.0, "expense"), (cls.asset_account, 0.0, 400.0, "expense")],
        )
        cls.definition = cls.env["report.definition"].create(
            {
                "company_id": cls.company.id,
                "name": "Management P&L rows test",
                "owner_id": cls.env.user.id,
                "visibility": "private",
            }
        )
        Row = cls.env["report.definition.row"]
        cls.revenue_row = Row.create(
            {
                "definition_id": cls.definition.id,
                "key": "revenue",
                "label": "Revenue",
                "sequence": 10,
                "row_type": "data",
                "section": "income",
                "display_sign": "inverted",
                "account_types": "income",
            }
        )
        cls.expense_row = Row.create(
            {
                "definition_id": cls.definition.id,
                "key": "expenses",
                "label": "Expenses",
                "sequence": 20,
                "row_type": "data",
                "section": "expense",
                "display_sign": "normal",
                "account_types": "expense",
            }
        )
        cls.profit_row = Row.create(
            {
                "definition_id": cls.definition.id,
                "key": "profit",
                "label": "Profit before tax",
                "sequence": 30,
                "row_type": "subtotal",
                "section": "income",
                "display_sign": "inverted",
                "subtotal_keys": "revenue,expenses",
            }
        )

    def test_resolver_amounts_unassigned_set_and_raw_tie_out(self):
        result = self.definition.resolve_rows(self.company, date(2026, 1, 1), date(2026, 1, 31))
        rows = {row["key"]: row for row in result["rows"]}
        self.assertAlmostEqual(rows["revenue"]["raw"], -1000.0)
        self.assertAlmostEqual(rows["revenue"]["display"], 1000.0)
        self.assertAlmostEqual(rows["expenses"]["raw"], 400.0)
        self.assertAlmostEqual(rows["expenses"]["display"], 400.0)
        self.assertAlmostEqual(rows["profit"]["raw"], -600.0)
        self.assertAlmostEqual(rows["profit"]["display"], 600.0)
        unassigned = {item["code"]: item for item in result["unassigned"]}
        self.assertIn(self.asset_account.code, unassigned)
        self.assertEqual(unassigned[self.asset_account.code]["name"], self.asset_account.name)
        self.assertNotEqual(unassigned[self.asset_account.code]["amount"], 0.0)
        self.assertAlmostEqual(result["selected_raw"], -600.0)
        tie = self.definition.tie_out_raw(self.company, date(2026, 1, 1), date(2026, 1, 31))
        self.assertAlmostEqual(tie["selected_raw"], -600.0)

    def test_duplicate_account_assignment_is_refused_and_named(self):
        with self.assertRaisesRegex(ValidationError, self.income_account.code):
            with self.env.cr.savepoint():
                self.env["report.definition.row"].create(
                    {
                        "definition_id": self.definition.id,
                        "key": "revenue_duplicate",
                        "label": "Duplicate revenue",
                        "sequence": 15,
                        "row_type": "data",
                        "section": "income",
                        "display_sign": "inverted",
                        "account_ids": [(6, 0, [self.income_account.id])],
                    }
                )

    def test_rows_bind_to_account_ids_after_chart_renumbering(self):
        definition = self.env["report.definition"].create(
            {"company_id": self.company.id, "name": "ID binding test", "owner_id": self.env.user.id}
        )
        self.env["report.definition.row"].create(
            {
                "definition_id": definition.id,
                "key": "income_by_id",
                "label": "Income by id",
                "section": "income",
                "display_sign": "inverted",
                "account_ids": [(6, 0, [self.income_account.id])],
            }
        )
        self.income_account.with_company(self.company).write({"code": "ZZ9999"})
        result = definition.resolve_rows(self.company, date(2026, 1, 1), date(2026, 1, 31))
        row = result["rows"][0]
        self.assertAlmostEqual(row["raw"], -1000.0)
        self.assertNotIn("ZZ9999", {item["code"] for item in result["unassigned"]})

    def test_subtotal_references_only_declared_data_row_keys(self):
        with self.assertRaisesRegex(ValidationError, "missing_key"):
            with self.env.cr.savepoint():
                self.env["report.definition.row"].create(
                    {
                        "definition_id": self.definition.id,
                        "key": "bad_subtotal",
                        "label": "Bad subtotal",
                        "section": "income",
                        "display_sign": "inverted",
                        "row_type": "subtotal",
                        "subtotal_keys": "revenue,missing_key",
                    }
                )
        with self.assertRaisesRegex(ValidationError, "must reference declared data row keys"):
            with self.env.cr.savepoint():
                self.env["report.definition.row"].create(
                    {
                        "definition_id": self.definition.id,
                        "key": "empty_subtotal",
                        "label": "Empty subtotal",
                        "section": "income",
                        "display_sign": "inverted",
                        "row_type": "subtotal",
                        "subtotal_keys": "",
                    }
                )
        with self.assertRaisesRegex(ValidationError, "'profit' which is not a declared data row key"):
            with self.env.cr.savepoint():
                self.env["report.definition.row"].create(
                    {
                        "definition_id": self.definition.id,
                        "key": "nested_subtotal",
                        "label": "Nested subtotal",
                        "section": "income",
                        "display_sign": "inverted",
                        "row_type": "subtotal",
                        "subtotal_keys": "profit",
                    }
                )

    def test_display_sign_is_section_level_and_statutory_no_account_groups(self):
        with self.assertRaisesRegex(ValidationError, "section-level"):
            with self.env.cr.savepoint():
                self.env["report.definition.row"].create(
                    {
                        "definition_id": self.definition.id,
                        "key": "income_normal_sign",
                        "label": "Wrong sign",
                        "section": "income",
                        "display_sign": "normal",
                        "row_type": "header",
                    }
                )
        statutory = self.env["report.definition"].create(
            {
                "company_id": self.company.id,
                "name": "Statutory rows test",
                "owner_id": self.env.user.id,
                "is_statutory": True,
            }
        )
        group = self.env["account.group"].create(
            {"name": "Statutory Group Test", "code_prefix_start": "88", "code_prefix_end": "88"}
        )
        with self.assertRaisesRegex(ValidationError, "management subtotals only"):
            with self.env.cr.savepoint():
                self.env["report.definition.row"].create(
                    {
                        "definition_id": statutory.id,
                        "key": "by_group",
                        "label": "By group",
                        "section": "expense",
                        "account_group_ids": [(6, 0, [group.id])],
                    }
                )
        Row = self.env["report.definition.row"]
        Row.create(
            {
                "definition_id": statutory.id,
                "key": "stat_income",
                "label": "Statutory income",
                "section": "income",
                "display_sign": "inverted",
                "account_types": "income",
            }
        )
        result = statutory.resolve_rows(self.company, date(2026, 1, 1), date(2026, 1, 31))
        self.assertAlmostEqual(result["rows"][0]["raw"], -1000.0)
        management = self.env["report.definition"].create(
            {"company_id": self.company.id, "name": "Management group rows", "owner_id": self.env.user.id}
        )
        Row.create(
            {
                "definition_id": management.id,
                "key": "management_group",
                "label": "Management subtotal group",
                "section": "expense",
                "account_group_ids": [(6, 0, [group.id])],
            }
        )
