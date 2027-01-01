# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestFluxReview(FinancialReportCase):
    def _post_activity(self):
        self._post_move(
            date(2026, 1, 10),
            [(self.asset_account, 1000.0, 0, "sale"), (self.income_account, 0, 1000.0, "sale")],
        )
        self._post_move(
            date(2026, 1, 12),
            [(self.expense_account, 400.0, 0, "expense"), (self.asset_account, 0, 400.0, "expense")],
        )

    def _sheet(self):
        sheet = self.env["report.flux.sheet"].create(
            {
                "name": "Flux 2026-01",
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        sheet.action_generate()
        return sheet

    def test_unexplained_mover_above_threshold_blocks_sign_off(self):
        self._post_activity()
        self.company.write({"flux_review_threshold": 700.0})
        sheet = self._sheet()
        self.assertAlmostEqual(sheet.threshold, 700.0)
        movers = sheet.line_ids.filtered(lambda line: line.above_threshold)
        self.assertEqual(len(movers), 1)
        mover = movers[0]
        self.assertEqual(mover.account_id, self.income_account)
        self.assertAlmostEqual(abs(mover.movement), 1000.0)
        small = sheet.line_ids.filtered(lambda line: line.account_id == self.expense_account)[:1]
        self.assertFalse(small.above_threshold)
        self.assertEqual(sheet.mover_count, 1)
        self.assertEqual(sheet.unexplained_count, 1)
        with self.assertRaises(UserError):
            sheet.action_sign_off()
        self.assertEqual(sheet.state, "draft")
        mover.write({"cause": "Sales volume increase with two new customers"})
        self.assertEqual(sheet.unexplained_count, 0)
        sheet.action_sign_off()
        self.assertEqual(sheet.state, "signed")
        self.assertEqual(sheet.signed_by, self.env.user)
        self.assertTrue(sheet.signed_at)

    def test_threshold_is_a_per_entity_parameter(self):
        self._post_activity()
        self.company.write({"flux_review_threshold": 2000.0})
        high = self._sheet()
        self.assertAlmostEqual(high.threshold, 2000.0)
        self.assertEqual(high.mover_count, 0)
        self.assertEqual(high.unexplained_count, 0)
        high.action_sign_off()
        self.assertEqual(high.state, "signed")
        self.company.write({"flux_review_threshold": 700.0})
        low = self._sheet()
        self.assertAlmostEqual(low.threshold, 700.0)
        self.assertEqual(low.mover_count, 1)
        self.assertEqual(low.unexplained_count, 1)
        income_line = low.line_ids.filtered(lambda line: line.account_id == self.income_account)
        self.assertTrue(income_line.above_threshold)
        self.assertAlmostEqual(income_line.threshold, 700.0)
