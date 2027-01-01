# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import re
from datetime import date
from pathlib import Path

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestMultiEntity(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company2 = cls.env["res.company"].create(
            {
                "name": "Multi Entity Second",
                "currency_id": cls.company.currency_id.id,
                "fiscalyear_last_month": "3",
                "fiscalyear_last_day": 31,
            }
        )
        Account2 = cls.env["account.account"].with_company(cls.company2)
        cls.cash2 = Account2.create({"name": "ME Cash", "code": "1001", "account_type": "asset_cash"})
        cls.revenue2 = Account2.create({"name": "ME Revenue", "code": "4001", "account_type": "income"})
        cls.expense2 = Account2.create({"name": "ME Expense", "code": "5001", "account_type": "expense"})
        share_group = cls.env["account.group"].with_company(cls.company2).create(
            {"name": "ME Share Capital Group", "code_prefix_start": "9001", "code_prefix_end": "9001"}
        )
        retained_group = cls.env["account.group"].with_company(cls.company2).create(
            {"name": "ME Retained Group", "code_prefix_start": "9002", "code_prefix_end": "9002"}
        )
        cls.capital2 = Account2.create(
            {"name": "ME Share Capital", "code": "9001", "account_type": "equity"}
        )
        cls.retained2 = Account2.create(
            {"name": "ME Retained Earnings", "code": "9002", "account_type": "equity"}
        )
        cls.env["report.equity.classification"].create(
            [
                {
                    "company_id": cls.company2.id,
                    "account_group_id": share_group.id,
                    "classification": "share_capital",
                },
                {
                    "company_id": cls.company2.id,
                    "account_group_id": retained_group.id,
                    "classification": "retained_earnings",
                },
            ]
        )
        cls.journal2 = cls.env["account.journal"].create(
            {
                "name": "ME Journal",
                "code": "MEJ",
                "type": "general",
                "company_id": cls.company2.id,
            }
        )
        cls._seed_second_company()
        cls._seed_first_company()

    @classmethod
    def _seed_second_company(cls):
        cls._post_move_cls(
            date(2025, 4, 15),
            [(cls.cash2, 800.0, 0, "capital"), (cls.capital2, 0, 800.0, "capital")],
            cls.company2,
            cls.journal2,
        )
        cls._post_move_cls(
            date(2026, 1, 10),
            [(cls.cash2, 1000.0, 0, "sale"), (cls.revenue2, 0, 1000.0, "sale")],
            cls.company2,
            cls.journal2,
        )
        cls._post_move_cls(
            date(2026, 1, 12),
            [(cls.expense2, 400.0, 0, "expense"), (cls.cash2, 0, 400.0, "expense")],
            cls.company2,
            cls.journal2,
        )

    @classmethod
    def _seed_first_company(cls):
        cls._post_move_cls(
            date(2026, 1, 10),
            [(cls.asset_account, 1000.0, 0, "sale"), (cls.income_account, 0, 1000.0, "sale")],
            cls.company,
            cls.journal,
        )
        cls._post_move_cls(
            date(2026, 1, 12),
            [(cls.expense_account, 400.0, 0, "expense"), (cls.asset_account, 0, 400.0, "expense")],
            cls.company,
            cls.journal,
        )

    @classmethod
    def _post_move_cls(cls, day, lines, company, journal):
        move = (
            cls.env["account.move"]
            .with_company(company)
            .create(
                {
                    "move_type": "entry",
                    "journal_id": journal.id,
                    "date": day,
                    "line_ids": [
                        (
                            0,
                            0,
                            {
                                "account_id": account.id,
                                "debit": debit,
                                "credit": credit,
                                "name": label,
                            },
                        )
                        for account, debit, credit, label in lines
                    ],
                }
            )
        )
        move.action_post()
        return move

    def _statement(self, company, definition_code, date_from, date_to):
        definition = self.env["report.statement.definition"].search(
            [("code", "=", definition_code)], limit=1
        )
        wizard = self.env["report.statement.wizard"].create(
            {
                "company_id": company.id,
                "date_from": date_from,
                "date_to": date_to,
                "definition_id": definition.id,
                "posted_only": True,
            }
        )
        wizard.action_generate()
        return wizard

    def test_assertions_pass_on_second_company_different_chart_and_fiscal_year(self):
        income = self._statement(self.company2, "income_statement", date(2026, 1, 1), date(2026, 1, 31))
        self.assertEqual(income.ytd_date_from, date(2025, 4, 1))
        self.assertTrue(income.assertion_ids)
        self.assertTrue(all(assertion.state == "pass" for assertion in income.assertion_ids))
        balance = self._statement(self.company2, "balance_sheet", date(2026, 1, 1), date(2026, 1, 31))
        self.assertTrue(balance.assertion_ids)
        self.assertTrue(all(assertion.state == "pass" for assertion in balance.assertion_ids))
        rows = {line.code: line for line in balance.line_ids}
        self.assertAlmostEqual(rows["share_capital"].mtd, 800.0)
        sce = self.env["report.sce.wizard"].create(
            {
                "company_id": self.company2.id,
                "date_from": date(2025, 4, 1),
                "date_to": date(2026, 3, 31),
                "posted_only": True,
            }
        )
        sce.action_generate()
        self.assertTrue(sce.assertion_ids)
        self.assertTrue(all(assertion.state == "pass" for assertion in sce.assertion_ids))
        closing = sce.line_ids.filtered(lambda line: line.code == "closing")[:1]
        self.assertTrue(closing)
        self.assertAlmostEqual(closing.share_capital, 800.0)
        self.assertAlmostEqual(closing.retained_earnings, 600.0)

    def test_cross_company_data_never_appears_in_single_company_report(self):
        income = self._statement(self.company, "income_statement", date(2026, 1, 1), date(2026, 1, 31))
        rows = {line.code: line for line in income.line_ids}
        self.assertAlmostEqual(rows["revenue"].ytd, 1000.0)
        tb = self.env["report.trial.balance"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
                "posted_only": True,
            }
        )
        tb._generate_lines()
        codes = {line.code for line in tb.line_ids}
        for second_code in ("1001", "4001", "5001", "9001", "9002"):
            self.assertNotIn(second_code, codes)
        options = self.env["report.financial.options"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        balance_codes = {
            row["code"] for row in self.env["report.financial.balance"].get_account_balances(options)
        }
        for second_code in ("1001", "4001", "5001", "9001", "9002"):
            self.assertNotIn(second_code, balance_codes)
        # the second company has its own separate result
        income2 = self._statement(self.company2, "income_statement", date(2026, 1, 1), date(2026, 1, 31))
        rows2 = {line.code: line for line in income2.line_ids}
        self.assertAlmostEqual(rows2["revenue"].ytd, 1000.0)

    def test_no_account_codes_or_database_ids_in_report_source(self):
        module_dir = Path(__file__).resolve().parents[1]
        for path in (module_dir / "models").glob("*.py"):
            text = path.read_text()
            self.assertFalse(re.search(r'["\']\d{6}["\']', text), path.name)
            self.assertFalse(re.search(r'["\']account_id["\']\s*:\s*\d+', text), path.name)
        statement_data = (module_dir / "data" / "report_statement_data.xml").read_text()
        self.assertNotIn("account_prefixes", statement_data)
        for path in (module_dir / "data").glob("*.xml"):
            text = path.read_text()
            self.assertFalse(re.search(r'>\s*\d{6}\s*<', text), path.name)
            self.assertFalse(re.search(r'<field name="account_id"[^>]*>\s*\d+\s*<', text), path.name)
