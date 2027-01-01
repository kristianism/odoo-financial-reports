# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderTieout(FinancialReportCase):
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
        cls.liability_account = cls.env["account.account"].with_company(cls.company).create(
            {"name": "Gate Liability Test", "code": "GATELIAB", "account_type": "liability_current"}
        )
        cls._post_class_move(
            date(2026, 1, 5),
            [(cls.asset_account, 1000.0, 0.0, "capital"), (cls.liability_account, 0.0, 1000.0, "capital")],
        )
        cls._post_class_move(
            date(2026, 1, 10),
            [(cls.asset_account, 1000.0, 0.0, "sale"), (cls.income_account, 0.0, 1000.0, "sale")],
        )
        cls._post_class_move(
            date(2026, 1, 12),
            [(cls.expense_account, 400.0, 0.0, "expense"), (cls.asset_account, 0.0, 400.0, "expense")],
        )

    def _definition(self, rows, **extra):
        values = {
            "company_id": self.company.id,
            "name": "Tie-out gate test",
            "owner_id": self.env.user.id,
            "visibility": "private",
        }
        values.update(extra)
        definition = self.env["report.definition"].create(values)
        for row in rows:
            row.setdefault("definition_id", definition.id)
            self.env["report.definition.row"].create(row)
        self.env["report.definition.column"].create(
            {
                "definition_id": definition.id,
                "key": "current",
                "label": "Current period",
                "column_type": "movement",
                "date_mode": "relative",
                "shift_years": 0,
            }
        )
        return definition

    def _complete_rows(self):
        return [
            {"key": "assets", "label": "Assets", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.asset_account.id])]},
            {"key": "liabilities", "label": "Liabilities", "section": "liability", "display_sign": "inverted", "account_ids": [(6, 0, [self.liability_account.id])]},
            {"key": "income", "label": "Income", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.income_account.id])]},
            {"key": "expenses", "label": "Expenses", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.expense_account.id])]},
        ]

    def _incomplete_rows(self):
        return [
            {"key": "income", "label": "Income", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.income_account.id])]},
            {"key": "expenses", "label": "Expenses", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.expense_account.id])]},
        ]

    def test_gate_passes_when_rows_tie_and_report_is_stable(self):
        definition = self._definition(self._complete_rows())
        result = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertTrue(result["passed"])
        completeness = [guard for guard in result["guards"] if guard["code"] == "completeness"]
        self.assertEqual(len(completeness), 1)
        self.assertTrue(completeness[0]["passed"])
        unassigned = [guard for guard in result["guards"] if guard["code"] == "unassigned"]
        self.assertEqual(len(unassigned), 1)
        self.assertTrue(unassigned[0]["passed"])
        self.assertTrue(definition.preview_as_final(self.company, date(2026, 1, 31))["passed"])
        self.assertTrue(definition.export_pdf(self.company, date(2026, 1, 31))["passed"])
        self.assertTrue(definition.export_xlsx(self.company, date(2026, 1, 31))["passed"])

    def test_missing_account_blocks_preview_and_both_exports_naming_account_and_amount(self):
        definition = self._definition(self._incomplete_rows())
        result = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertFalse(result["passed"])
        with self.assertRaisesRegex(UserError, self.asset_account.code):
            definition.preview_as_final(self.company, date(2026, 1, 31))
        with self.assertRaisesRegex(UserError, r"PDF export.*difference 600\.00"):
            definition.export_pdf(self.company, date(2026, 1, 31))
        with self.assertRaisesRegex(UserError, r"XLSX export"):
            definition.export_xlsx(self.company, date(2026, 1, 31))

    def test_non_empty_unassigned_blocks_statutory_and_standard_exports(self):
        statutory = self._definition(self._incomplete_rows(), name="Statutory gate test", is_statutory=True)
        result = statutory.run_tie_out(self.company, date(2026, 1, 31))
        unassigned = [guard for guard in result["guards"] if guard["code"] == "unassigned"]
        self.assertTrue(unassigned)
        self.assertTrue(unassigned[0]["blocking"])
        self.assertFalse(unassigned[0]["passed"])
        self.assertIn(self.asset_account.code, unassigned[0]["message"])
        with self.assertRaisesRegex(UserError, "Unassigned accounts"):
            statutory.export_pdf(self.company, date(2026, 1, 31))
        standard = self._definition(self._incomplete_rows(), name="Standard gate test", visibility="standard")
        result = standard.run_tie_out(self.company, date(2026, 1, 31))
        unassigned = [guard for guard in result["guards"] if guard["code"] == "unassigned"]
        self.assertTrue(unassigned[0]["blocking"])

    def test_accepted_gate_exception_names_user_and_is_stored(self):
        definition = self._definition(self._incomplete_rows())
        exception = self.env["report.gate.exception"].create(
            {
                "definition_id": definition.id,
                "guard_code": "completeness",
                "column_key": "current",
                "account_label": "{} {}".format(self.asset_account.code, self.asset_account.name),
                "amount": 600.0,
                "message": "Assets intentionally omitted from this custom definition.",
            }
        )
        exception.action_accept("Accepted by synthetic finance lead")
        self.assertEqual(exception.accepted_by_id, self.env.user)
        self.assertTrue(exception.accepted_at)
        result = definition.run_tie_out(self.company, date(2026, 1, 31))
        completeness = [guard for guard in result["guards"] if guard["code"] == "completeness"][0]
        self.assertEqual(completeness["accepted_exception_id"], exception.id)
        self.assertTrue(result["passed"])
        self.assertTrue(definition.preview_as_final(self.company, date(2026, 1, 31))["passed"])
        self.assertEqual(exception.accepted_by_id, self.env.user)

    def test_formula_validation_undeclared_circular_and_division_refused(self):
        definition = self._definition([])
        Row = self.env["report.definition.row"]
        Row.create(
            {"definition_id": definition.id, "key": "revenue", "label": "Revenue", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.income_account.id])]}
        )
        Row.create(
            {"definition_id": definition.id, "key": "expenses", "label": "Expenses", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.expense_account.id])]}
        )
        with self.assertRaisesRegex(ValidationError, "Row bad_ref formula references undeclared row key 'missing'"):
            with self.env.cr.savepoint():
                Row.create(
                    {"definition_id": definition.id, "key": "bad_ref", "label": "Bad ref", "row_type": "formula", "formula": "revenue + missing", "section": "income", "display_sign": "inverted"}
                )
        with self.assertRaisesRegex(ValidationError, "Row bad_div: Division by a possibly-zero denominator"):
            with self.env.cr.savepoint():
                Row.create(
                    {"definition_id": definition.id, "key": "bad_div", "label": "Bad div", "row_type": "formula", "formula": "revenue / expenses", "section": "income", "display_sign": "inverted"}
                )
        Row.create(
            {"definition_id": definition.id, "key": "half_revenue", "label": "Half revenue", "row_type": "formula", "formula": "revenue / 2", "section": "income", "display_sign": "inverted"}
        )
        row_b = Row.create(
            {"definition_id": definition.id, "key": "b", "label": "B", "row_type": "formula", "formula": "revenue", "section": "income", "display_sign": "inverted"}
        )
        Row.create(
            {"definition_id": definition.id, "key": "a", "label": "A", "row_type": "formula", "formula": "b", "section": "income", "display_sign": "inverted"}
        )
        with self.assertRaisesRegex(ValidationError, "circular"):
            with self.env.cr.savepoint():
                row_b.write({"formula": "a"})
        result = definition.resolve_rows(self.company, date(2026, 1, 1), date(2026, 1, 31), amount_field="movement")
        rows = {row["key"]: row for row in result["rows"]}
        self.assertAlmostEqual(rows["half_revenue"]["raw"], -500.0)

    def test_articulation_checks_run_where_defined(self):
        bs_definition = self._definition(
            [
                {"key": "assets", "label": "Assets", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.asset_account.id])], "articulation_role": "assets"},
                {"key": "liabilities", "label": "Liabilities", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.liability_account.id])], "articulation_role": "liabilities"},
                {"key": "equity", "label": "Equity", "section": "asset", "display_sign": "normal", "account_types": "income,expense", "articulation_role": "equity"},
            ],
            name="BS articulation test",
        )
        result = bs_definition.run_tie_out(self.company, date(2026, 1, 31))
        bs = [guard for guard in result["guards"] if guard["code"] == "articulation_bs"]
        self.assertTrue(bs)
        self.assertTrue(bs[0]["passed"])
        ni_definition = self._definition(
            [
                {"key": "net_income", "label": "Net income", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.income_account.id])], "articulation_role": "net_income"},
                {"key": "retained", "label": "Retained movement", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.expense_account.id])], "articulation_role": "retained_earnings_movement"},
                {"key": "dividends", "label": "Dividends", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.asset_account.id])], "articulation_role": "dividends"},
            ],
            name="Net income articulation test",
        )
        result = ni_definition.run_tie_out(self.company, date(2026, 1, 31))
        ni = [guard for guard in result["guards"] if guard["code"] == "articulation_net_income"]
        self.assertTrue(ni)
        self.assertFalse(ni[0]["passed"])
        self.assertTrue(ni[0]["blocking"])
        self.assertIn("difference", ni[0]["message"])
