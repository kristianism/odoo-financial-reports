# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


class _V15Base(FinancialReportCase):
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

    def _definition(self, rows, columns, **extra):
        values = {
            "company_id": self.company.id,
            "name": "V15 test",
            "owner_id": self.env.user.id,
        }
        values.update(extra)
        definition = self.env["report.definition"].create(values)
        for row in rows:
            row_values = dict(row)
            row_values.setdefault("definition_id", definition.id)
            self.env["report.definition.row"].create(row_values)
        for column in columns:
            column_values = dict(column)
            column_values.setdefault("definition_id", definition.id)
            self.env["report.definition.column"].create(column_values)
        return definition


@tagged("post_install", "-at_install")
class TestReportBuilderSCEAndCashFlow(_V15Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({"fiscalyear_last_month": "12", "fiscalyear_last_day": 31})
        Account = cls.env["account.account"].with_company(cls.company)
        cls.share_capital = Account.create({"name": "V15 Share Capital", "code": "V15SHARE", "account_type": "equity"})
        cls.retained = Account.create({"name": "V15 Retained", "code": "V15RETAIN", "account_type": "equity_unaffected"})
        cls.bank = Account.create({"name": "V15 Bank", "code": "V15ASSET", "account_type": "asset_current"})
        cls._post_class_move(
            date(2026, 1, 5),
            [
                (cls.bank, 1000.0, 0.0, "capital"),
                (cls.share_capital, 0.0, 500.0, "capital"),
                (cls.retained, 0.0, 500.0, "capital"),
            ],
        )
        cls.cash_a = Account.create({"name": "V15 CF Cash A", "code": "V15CFA", "account_type": "asset_current"})
        cls.cash_b = Account.create({"name": "V15 CF Cash B", "code": "V15CFB", "account_type": "asset_current"})
        cls.liability = Account.create({"name": "V15 CF Liability", "code": "V15CFL", "account_type": "liability_current"})
        cls._post_class_move(
            date(2026, 1, 6),
            [(cls.cash_a, 1600.0, 0.0, "funding"), (cls.liability, 0.0, 1600.0, "funding")],
        )
        cls._post_class_move(
            date(2026, 1, 7),
            [(cls.cash_b, 1600.0, 0.0, "funding b"), (cls.liability, 0.0, 1600.0, "funding b")],
        )

    def _all_rows(self):
        return [
            {"key": "assets", "label": "Assets", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.bank.id])]},
            {"key": "share_capital", "label": "Share capital", "section": "equity", "display_sign": "inverted", "account_ids": [(6, 0, [self.share_capital.id])], "articulation_role": "sce_closing"},
            {"key": "retained", "label": "Retained earnings", "section": "equity", "display_sign": "inverted", "account_ids": [(6, 0, [self.retained.id])], "articulation_role": "bs_equity"},
            {"key": "cash_closing", "label": "Closing cash", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.cash_a.id])], "articulation_role": "cf_closing_cash"},
            {"key": "bs_cash", "label": "Balance sheet cash", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.cash_b.id])], "articulation_role": "bs_cash"},
            {"key": "financing", "label": "Financing", "section": "liability", "display_sign": "inverted", "account_ids": [(6, 0, [self.liability.id])], "articulation_role": "cf_financing"},
            {"key": "operating", "label": "Operating", "section": "income", "display_sign": "inverted", "row_type": "data", "articulation_role": "cf_operating"},
            {"key": "investing", "label": "Investing", "section": "income", "display_sign": "inverted", "row_type": "data", "articulation_role": "cf_investing"},
            {"key": "net_change", "label": "Net change", "section": "income", "display_sign": "inverted", "row_type": "subtotal", "subtotal_keys": "operating,investing,financing", "articulation_role": "cf_net_change"},
        ]

    def test_sce_opening_movement_closing_columns_and_closing_ties_bs_equity(self):
        definition = self._definition(
            self._all_rows(),
            [
                {"key": "opening", "label": "Opening", "column_type": "opening", "date_mode": "relative", "shift_years": 0},
                {"key": "movement", "label": "Movement", "column_type": "movement", "date_mode": "relative", "shift_years": 0},
                {"key": "closing", "label": "Closing", "column_type": "closing", "date_mode": "relative", "shift_years": 0},
            ],
        )
        preview = definition.preview_data(self.company, date(2026, 1, 31))
        self.assertEqual([col["key"] for col in preview["columns"]], ["opening", "movement", "closing"])
        self.assertEqual([col["exact_dates"] for col in preview["columns"]], ["opening at 2025-12-31", "2026-01-01 to 2026-12-31", "closing at 2026-12-31"])
        values = {col["key"]: {row["key"]: row["display"] for row in col["rows"]} for col in preview["columns"]}
        self.assertAlmostEqual(values["opening"]["share_capital"], 0.0)
        self.assertAlmostEqual(values["movement"]["share_capital"], 500.0)
        self.assertAlmostEqual(values["closing"]["share_capital"], 500.0)
        self.assertAlmostEqual(values["closing"]["retained"], 500.0)
        tie = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertTrue(tie["passed"])
        articulations = [guard for guard in tie["guards"] if guard["code"] == "articulation_sce_bs"]
        self.assertTrue(articulations)
        self.assertTrue(articulations[0]["passed"])
        pdf = definition.render_pdf(self.company, date(2026, 1, 31), preview=preview)
        self.assertIn("opening at 2025-12-31", pdf["content"].decode("latin1"))

    def test_indirect_cash_flow_reconciliation_and_closing_cash_tie_blocks_export(self):
        cf_rows = [
            {"key": "cash_closing", "label": "Closing cash", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.cash_a.id])], "articulation_role": "cf_closing_cash"},
            {"key": "bs_cash", "label": "Balance sheet cash", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.cash_b.id])], "articulation_role": "bs_cash"},
            {"key": "financing", "label": "Financing", "section": "liability", "display_sign": "inverted", "account_ids": [(6, 0, [self.liability.id])], "articulation_role": "cf_financing"},
            {"key": "operating", "label": "Operating", "section": "income", "display_sign": "inverted", "row_type": "data", "articulation_role": "cf_operating"},
            {"key": "investing", "label": "Investing", "section": "income", "display_sign": "inverted", "row_type": "data", "articulation_role": "cf_investing"},
            {"key": "net_change", "label": "Net change", "section": "income", "display_sign": "inverted", "row_type": "subtotal", "subtotal_keys": "operating,investing,financing", "articulation_role": "cf_net_change"},
        ]
        passing = self._definition(cf_rows, [{"key": "closing", "label": "Closing", "column_type": "closing", "date_mode": "relative", "shift_years": 0}], name="CF pass")
        tie = passing.run_tie_out(self.company, date(2026, 1, 31))
        self.assertTrue(tie["passed"])
        guard_codes = {guard["code"] for guard in tie["guards"]}
        self.assertIn("articulation_cf_bs", guard_codes)
        self.assertIn("articulation_cf_reconciliation", guard_codes)
        self.assertTrue(all(guard["passed"] for guard in tie["guards"] if guard["code"].startswith("articulation_cf")))
        rows = []
        for row in cf_rows:
            row = dict(row)
            if row["key"] == "bs_cash":
                row["account_ids"] = []
            rows.append(row)
        failing = self._definition(rows, [{"key": "closing", "label": "Closing", "column_type": "closing", "date_mode": "relative", "shift_years": 0}], name="CF fail")
        failing_tie = failing.run_tie_out(self.company, date(2026, 1, 31))
        cf_bs = [guard for guard in failing_tie["guards"] if guard["code"] == "articulation_cf_bs"][0]
        self.assertFalse(cf_bs["passed"])
        self.assertTrue(cf_bs["blocking"])
        preview = failing.preview_data(self.company, date(2026, 1, 31))
        with self.assertRaisesRegex(UserError, "CF closing cash"):
            failing.render_pdf(self.company, date(2026, 1, 31), preview=preview)


@tagged("post_install", "-at_install")
class TestReportBuilderMultiRangeAndBudget(_V15Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({"fiscalyear_last_month": "12", "fiscalyear_last_day": 31})
        Account = cls.env["account.account"].with_company(cls.company)
        cls.revenue = Account.create({"name": "V15 MR Revenue", "code": "V15MRREV", "account_type": "income"})
        cls.asset = Account.create({"name": "V15 MR Asset", "code": "V15MRASSET", "account_type": "asset_current"})
        cls._post_class_move(date(2026, 1, 15), [(cls.asset, 1000.0, 0.0, "jan"), (cls.revenue, 0.0, 1000.0, "jan")])
        cls._post_class_move(date(2026, 2, 10), [(cls.asset, 300.0, 0.0, "feb"), (cls.revenue, 0.0, 300.0, "feb")])
        cls._post_class_move(date(2026, 3, 5), [(cls.asset, 200.0, 0.0, "mar"), (cls.revenue, 0.0, 200.0, "mar")])

    def test_multi_range_monthly_matrix_prints_exact_dates_and_values(self):
        definition = self._definition(
            [
                {"key": "revenue", "label": "Revenue", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.revenue.id])]},
                {"key": "assets", "label": "Assets", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.asset.id])]},
            ],
            [
                {
                    "key": "current",
                    "label": "Monthly",
                    "column_type": "movement",
                    "date_mode": "explicit",
                    "date_from": date(2026, 1, 1),
                    "date_to": date(2026, 3, 31),
                    "range_mode": "monthly",
                    "shift_years": 0,
                }
            ],
        )
        preview = definition.preview_data(self.company, date(2026, 1, 31))
        self.assertEqual([col["key"] for col in preview["columns"]], ["current_2026_01", "current_2026_02", "current_2026_03"])
        self.assertEqual([col["exact_dates"] for col in preview["columns"]], ["2026-01-01 to 2026-01-31", "2026-02-01 to 2026-02-28", "2026-03-01 to 2026-03-31"])
        self.assertTrue(all("Monthly" in col["label"] for col in preview["columns"]))
        values = [next(row["display"] for row in col["rows"] if row["key"] == "revenue") for col in preview["columns"]]
        self.assertEqual(values, [1000.0, 300.0, 200.0])
        tie = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertTrue(tie["passed"])

    def test_budget_column_refused_without_declared_source_and_allowed_with_one(self):
        definition = self._definition(
            [{"key": "revenue", "label": "Revenue", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.revenue.id])]}],
            [],
        )
        with self.assertRaisesRegex(ValidationError, "declared budget source"):
            with self.env.cr.savepoint():
                self.env["report.definition.column"].create(
                    {
                        "definition_id": definition.id,
                        "key": "budget",
                        "label": "Budget",
                        "column_type": "budget",
                        "date_mode": "explicit",
                        "date_from": date(2026, 1, 1),
                        "date_to": date(2026, 3, 31),
                    }
                )
        source = self.env["report.budget.source"].create({"name": "Approved FY2026 budget", "company_id": self.company.id})
        column = self.env["report.definition.column"].create(
            {
                "definition_id": definition.id,
                "key": "budget",
                "label": "Budget",
                "column_type": "budget",
                "date_mode": "explicit",
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 3, 31),
                "budget_source_id": source.id,
            }
        )
        self.assertEqual(column.budget_source_id, source)
        resolved = definition.resolve_columns(self.company, date(2026, 1, 31))["columns"]
        budget = [col for col in resolved if col["key"] == "budget"][0]
        self.assertEqual(budget["column_type"], "budget")
        self.assertIn("Approved FY2026 budget", budget["flag"])
