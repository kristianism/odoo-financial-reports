# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestIncomeStatement(FinancialReportCase):
    def _wizard(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 3, 1),
            "date_to": date(2026, 3, 31),
        }
        vals.update(kw)
        return self.env["report.statement.wizard"].create(vals)

    def _seed(self):
        # prior-year year to date: February 80, March 50
        self._post_move(
            date(2025, 2, 1), [(self.asset_account, 80, 0, "py"), (self.income_account, 0, 80, "py")]
        )
        self._post_move(
            date(2025, 3, 10), [(self.asset_account, 50, 0, "pym"), (self.income_account, 0, 50, "pym")]
        )
        # current year to date: January 100, March revenue 300, March expense 120
        self._post_move(
            date(2026, 1, 20), [(self.asset_account, 100, 0, "jan"), (self.income_account, 0, 100, "jan")]
        )
        self._post_move(
            date(2026, 3, 10), [(self.asset_account, 300, 0, "mar"), (self.income_account, 0, 300, "mar")]
        )
        self._post_move(
            date(2026, 3, 15), [(self.expense_account, 120, 0, "exp"), (self.asset_account, 0, 120, "exp")]
        )

    def test_definition_loaded_from_module_data(self):
        definition = self.env.ref("odoo_financial_reports.statement_definition_income_statement")
        self.assertEqual(definition.statement_type, "income_statement")
        self.assertTrue(definition.is_statutory)
        self.assertEqual(len(definition.line_ids), 6)
        # a fresh wizard picks the default definition with no manual configuration
        wizard = self._wizard()
        self.assertEqual(wizard.definition_id, definition)

    def test_columns_mtd_ytd_and_prior_year(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        rows = {line.code: line for line in wizard.line_ids}
        self.assertAlmostEqual(rows["revenue"].mtd, 300.0)
        self.assertAlmostEqual(rows["revenue"].ytd, 400.0)
        self.assertAlmostEqual(rows["revenue"].prior_mtd, 50.0)
        self.assertAlmostEqual(rows["revenue"].prior_ytd, 130.0)
        self.assertAlmostEqual(rows["operating_expenses"].mtd, 120.0)
        self.assertAlmostEqual(rows["operating_expenses"].ytd, 120.0)
        self.assertAlmostEqual(rows["net_income"].mtd, 180.0)
        self.assertAlmostEqual(rows["net_income"].ytd, 280.0)
        self.assertAlmostEqual(rows["net_income"].prior_mtd, 50.0)
        self.assertAlmostEqual(rows["net_income"].prior_ytd, 130.0)

    def test_net_income_assertion_passes(self):
        self._seed()
        wizard = self._wizard()
        wizard.action_generate()
        self.assertEqual(len(wizard.assertion_ids), 2)
        for assertion in wizard.assertion_ids:
            self.assertEqual(assertion.state, "pass")
            self.assertEqual(assertion.difference, 0.0)
        mtd_assertion = wizard.assertion_ids.filtered(lambda a: "month to date" in a.name)
        self.assertAlmostEqual(mtd_assertion.expected, 180.0)
        self.assertAlmostEqual(mtd_assertion.actual, 180.0)
        ytd_assertion = wizard.assertion_ids.filtered(lambda a: "year to date" in a.name)
        self.assertAlmostEqual(ytd_assertion.expected, 280.0)
        self.assertAlmostEqual(ytd_assertion.actual, 280.0)

    def test_draft_count_is_reported(self):
        self._seed()
        self._post_move(
            date(2026, 3, 20),
            [(self.expense_account, 60, 0, "draft"), (self.asset_account, 0, 60, "draft")],
            post=False,
        )
        wizard = self._wizard()
        self.assertEqual(wizard.draft_count, 1)
        self.assertAlmostEqual(wizard.draft_amount, 60.0)
