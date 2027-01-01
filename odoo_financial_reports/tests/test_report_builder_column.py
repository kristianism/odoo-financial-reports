# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderColumn(FinancialReportCase):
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
            date(2025, 6, 10),
            [(cls.asset_account, 500.0, 0.0, "prior sale"), (cls.income_account, 0.0, 500.0, "prior sale")],
        )
        cls._post_class_move(
            date(2026, 1, 10),
            [(cls.asset_account, 1000.0, 0.0, "sale"), (cls.income_account, 0.0, 1000.0, "sale")],
        )
        cls._post_class_move(
            date(2026, 1, 12),
            [(cls.expense_account, 400.0, 0.0, "expense"), (cls.asset_account, 0.0, 400.0, "expense")],
        )

    def _definition(self, company=None, with_row=True):
        definition = self.env["report.definition"].create(
            {
                "company_id": (company or self.company).id,
                "name": "Column test definition",
                "owner_id": self.env.user.id,
            }
        )
        if with_row:
            self.env["report.definition.row"].create(
                {
                    "definition_id": definition.id,
                    "key": "revenue",
                    "label": "Revenue",
                    "section": "income",
                    "display_sign": "inverted",
                    "account_types": "income",
                }
            )
        return definition

    def _column(self, definition, key, **extra):
        values = {
            "definition_id": definition.id,
            "key": key,
            "label": key,
            "column_type": "movement",
            "date_mode": "relative",
        }
        values.update(extra)
        return self.env["report.definition.column"].create(values)

    def test_literal_date_range_start_after_end_is_refused(self):
        definition = self._definition()
        with self.assertRaisesRegex(ValidationError, "literal date range start .* is after end"):
            with self.env.cr.savepoint():
                self._column(
                    definition,
                    "bad_literal",
                    date_mode="explicit",
                    date_from=date(2026, 2, 1),
                    date_to=date(2026, 1, 31),
                )
        with self.assertRaisesRegex(ValidationError, "requires both a start date and an end date"):
            with self.env.cr.savepoint():
                self._column(definition, "missing_end", date_mode="explicit", date_from=date(2026, 1, 1))

    def test_anchor_from_company_fiscal_year_non_calendar_and_prior_year_no_data(self):
        synthetic = self.env["res.company"].create(
            {
                "name": "Short Fiscal Year Synthetic",
                "fiscalyear_last_month": "3",
                "fiscalyear_last_day": 31,
            }
        )
        definition = self._definition(company=synthetic)
        self._column(definition, "current", column_type="movement", date_mode="relative", shift_years=0)
        self._column(definition, "prior", column_type="movement", date_mode="relative", shift_years=-1)
        info = definition.resolve_columns(synthetic, date(2026, 2, 15))
        self.assertEqual(info["anchor_period"], {"date_from": "2025-04-01", "date_to": "2026-03-31"})
        columns = {col["key"]: col for col in info["columns"]}
        self.assertEqual(columns["current"]["exact_dates"], "2025-04-01 to 2026-03-31")
        self.assertEqual(columns["prior"]["exact_dates"], "2024-04-01 to 2025-03-31")
        self.assertTrue(columns["prior"]["is_prior_year"])
        self.assertTrue(columns["prior"]["no_data"])
        self.assertIn("No data for source period", columns["prior"]["flag"])
        matrix = definition.resolve_matrix(synthetic, date(2026, 2, 15))
        prior_entry = next(item for item in matrix["matrix"] if item["column"]["key"] == "prior")
        self.assertIsNone(prior_entry["values"])
        self.assertTrue(prior_entry["column"]["no_data"])
        self.assertNotEqual(prior_entry["column"]["flag"], "")

    def test_prior_year_column_derived_with_exact_dates_and_values(self):
        definition = self._definition()
        self._column(definition, "current", column_type="movement", date_mode="relative", shift_years=0)
        self._column(definition, "prior", column_type="movement", date_mode="relative", shift_years=-1)
        matrix = definition.resolve_matrix(self.company, date(2026, 2, 15))
        columns = {col["key"]: col for col in matrix["columns"]}
        self.assertEqual(columns["current"]["exact_dates"], "2026-01-01 to 2026-12-31")
        self.assertEqual(columns["prior"]["exact_dates"], "2025-01-01 to 2025-12-31")
        self.assertTrue(columns["prior"]["is_prior_year"])
        self.assertFalse(columns["prior"]["no_data"])
        current_entry = next(item for item in matrix["matrix"] if item["column"]["key"] == "current")
        prior_entry = next(item for item in matrix["matrix"] if item["column"]["key"] == "prior")
        self.assertAlmostEqual(current_entry["values"]["revenue"]["raw"], -1000.0)
        self.assertAlmostEqual(prior_entry["values"]["revenue"]["raw"], -500.0)
        self.assertAlmostEqual(current_entry["values"]["revenue"]["display"], 1000.0)
        self.assertAlmostEqual(prior_entry["values"]["revenue"]["display"], 500.0)

    def test_as_of_and_movement_do_not_sum_and_semantics_are_per_column(self):
        definition = self._definition()
        self._column(definition, "as_of_col", column_type="as_of", date_mode="relative", shift_years=0)
        self._column(definition, "movement_col", column_type="movement", date_mode="relative", shift_years=0)
        with self.assertRaisesRegex(ValidationError, "Cannot sum as_of and movement"):
            definition.column_additive_total(self.company, date(2026, 1, 31))
        with self.assertRaisesRegex(ValidationError, "Cannot sum as_of and movement"):
            definition.resolve_matrix(self.company, date(2026, 1, 31), additive=True)
        matrix = definition.resolve_matrix(self.company, date(2026, 1, 31), additive=False)
        self.assertTrue(matrix["mixed_types"])
        self.assertFalse(matrix["additive_total_allowed"])
        columns = {col["key"]: col for col in matrix["columns"]}
        self.assertEqual(columns["as_of_col"]["exact_dates"], "as of 2026-01-31")
        self.assertEqual(columns["movement_col"]["exact_dates"], "2026-01-01 to 2026-12-31")
        as_of_entry = next(item for item in matrix["matrix"] if item["column"]["key"] == "as_of_col")
        movement_entry = next(item for item in matrix["matrix"] if item["column"]["key"] == "movement_col")
        self.assertAlmostEqual(as_of_entry["values"]["revenue"]["raw"], -1500.0)
        self.assertAlmostEqual(movement_entry["values"]["revenue"]["raw"], -1000.0)
