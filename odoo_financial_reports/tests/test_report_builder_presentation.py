# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderPresentation(FinancialReportCase):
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
        Account = cls.env["account.account"].with_company(cls.company)
        cls.rev = Account.create({"name": "Presentation Revenue", "code": "PRESREV", "account_type": "income"})
        cls.exp1 = Account.create({"name": "Presentation Expense 1", "code": "PRESEXP1", "account_type": "expense"})
        cls.exp2 = Account.create({"name": "Presentation Expense 2", "code": "PRESEXP2", "account_type": "expense"})
        cls.zero_hidden = Account.create({"name": "Presentation Zero Hidden", "code": "PRESZERO", "account_type": "expense"})
        cls.zero_ref = Account.create({"name": "Presentation Zero Referenced", "code": "PRESZREF", "account_type": "expense"})
        cls.zero_note = Account.create({"name": "Presentation Zero Note", "code": "PRESZNOTE", "account_type": "expense"})
        cls.move_zero = Account.create({"name": "Presentation Net Zero Movement", "code": "PRESZMOVE", "account_type": "expense"})
        cls.asset = Account.create({"name": "Presentation Asset", "code": "PRESASSET", "account_type": "asset_current"})
        cls._post_class_move(date(2026, 1, 10), [(cls.asset, 1000.0, 0.0, "sale"), (cls.rev, 0.0, 1000.0, "sale")])
        cls._post_class_move(date(2026, 1, 11), [(cls.exp1, 0.40, 0.0, "expense 1"), (cls.asset, 0.0, 0.40, "expense 1")])
        cls._post_class_move(date(2026, 1, 12), [(cls.exp2, 0.40, 0.0, "expense 2"), (cls.asset, 0.0, 0.40, "expense 2")])
        cls._post_class_move(date(2026, 1, 13), [(cls.move_zero, 100.0, 0.0, "movement in"), (cls.asset, 0.0, 100.0, "movement in")])
        cls._post_class_move(date(2026, 1, 14), [(cls.asset, 100.0, 0.0, "movement out"), (cls.move_zero, 0.0, 100.0, "movement out")])

    def _definition(self, rows, **extra):
        values = {
            "company_id": self.company.id,
            "name": "Presentation test",
            "owner_id": self.env.user.id,
            "hide_zero_rows": True,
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
                "label": "Current year",
                "column_type": "movement",
                "date_mode": "relative",
                "shift_years": 0,
            }
        )
        return definition

    def _complete_rows(self):
        return [
            {"key": "revenue", "label": "Revenue", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.rev.id])]},
            {"key": "exp1", "label": "Expense 1", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.exp1.id])]},
            {"key": "exp2", "label": "Expense 2", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.exp2.id])]},
            {"key": "total_expenses", "label": "Total expenses", "section": "expense", "display_sign": "normal", "row_type": "subtotal", "subtotal_keys": "exp1,exp2"},
            {"key": "zero_hidden", "label": "Zero hidden", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.zero_hidden.id])]},
            {"key": "zero_ref", "label": "Zero referenced", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.zero_ref.id])]},
            {"key": "total_ref", "label": "Total referencing zero", "section": "expense", "display_sign": "normal", "row_type": "subtotal", "subtotal_keys": "zero_ref,revenue"},
            {"key": "zero_note", "label": "Zero noted", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.zero_note.id])], "note": "See note"},
            {"key": "move_zero", "label": "Net zero with movement", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.move_zero.id])]},
            {"key": "assets", "label": "Assets", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.asset.id])]},
        ]

    def test_row_hidden_only_when_zero_no_movement_unreferenced_no_note_and_tie_out_keeps_it(self):
        definition = self._definition(self._complete_rows())
        preview = definition.preview_data(self.company, date(2026, 1, 31), rounding=2)
        self.assertEqual(preview["hidden_keys"], ["zero_hidden"])
        rows = {row["key"] for row in preview["columns"][0]["rows"]}
        self.assertNotIn("zero_hidden", rows)
        self.assertIn("zero_ref", rows)
        self.assertIn("zero_note", rows)
        self.assertIn("move_zero", rows)
        self.assertIn("total_expenses", rows)
        tie = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertTrue(tie["passed"])
        completeness = [guard for guard in tie["guards"] if guard["code"] == "completeness"]
        self.assertTrue(completeness[0]["passed"])
        self.assertIn("zero_hidden", tie["matrix"]["matrix"][0]["values"])

    def test_whole_peso_sums_unrounded_rounds_display_with_note_and_half_centavo_threshold(self):
        definition = self._definition(self._complete_rows())
        preview = definition.preview_data(self.company, date(2026, 1, 31), rounding=0)
        values = {row["key"]: row["display"] for row in preview["columns"][0]["rows"]}
        self.assertAlmostEqual(values["exp1"], 0.0)
        self.assertAlmostEqual(values["exp2"], 0.0)
        self.assertAlmostEqual(values["total_expenses"], 1.0)
        self.assertIn("rounded only at display", preview["rounding_note"])
        self.assertTrue(any("rounded only at display" in line for line in preview["header"]))
        self.assertTrue(definition._effectively_zero(0.0000001))
        self.assertFalse(definition._effectively_zero(0.01))
        self.assertAlmostEqual(definition.present_amount(0.0000001, 2), 0.0)
        self.assertAlmostEqual(definition.present_amount(0.01, 2), 0.01)
        centavos = definition.preview_data(self.company, date(2026, 1, 31), rounding=2)
        cent_values = {row["key"]: row["display"] for row in centavos["columns"][0]["rows"]}
        self.assertAlmostEqual(cent_values["exp1"], 0.40)
        self.assertAlmostEqual(cent_values["total_expenses"], 0.80)

    def test_no_balancing_plug_row_is_ever_created(self):
        definition = self._definition(
            [
                {"key": "revenue", "label": "Revenue", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.rev.id])]},
            ]
        )
        preview = definition.preview_data(self.company, date(2026, 1, 31))
        rows = preview["columns"][0]["rows"]
        self.assertEqual([row["key"] for row in rows], ["revenue"])
        self.assertNotIn("plug", {row["key"].lower() for row in rows})
        self.assertNotIn("balancing", {row["key"].lower() for row in rows})
        tie = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertFalse(tie["passed"])
