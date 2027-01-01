# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestCloseChecklist(FinancialReportCase):
    def _checklist(self, period_type="monthly"):
        checklist = self.env["report.close.checklist"].create(
            {
                "name": "Close 2026-01",
                "company_id": self.company.id,
                "period_type": period_type,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        checklist.action_load_steps()
        return checklist

    def test_failing_assertion_blocks_completion_until_named_exception(self):
        checklist = self._checklist()
        step = checklist.step_ids.filtered(lambda row: row.code == "statements")[:1]
        step.write({"expected": 100.0, "actual": 90.0, "evidence": "Trial balance extract 31 Jan"})
        step.action_evaluate()
        self.assertEqual(step.assertion_state, "fail")
        self.assertAlmostEqual(step.assertion_difference, -10.0)
        with self.assertRaises(UserError):
            step.action_complete()
        self.assertEqual(step.state, "open")
        step.write(
            {
                "accepted_by": self.env.user.id,
                "exception_reason": "Timing difference agreed with the reviewer",
            }
        )
        step.action_complete()
        self.assertEqual(step.state, "exception")
        self.assertEqual(step.accepted_by, self.env.user)
        self.assertIn("Timing difference", step.exception_reason)
        self.assertEqual(checklist.failing_assertions, 1)
        # a passing assertion step completes without an exception
        passing = checklist.step_ids.filtered(lambda row: row.code == "bank")[:1]
        passing.write({"expected": 100.0, "actual": 100.0, "evidence": "Bank reconciliation 31 Jan"})
        passing.action_evaluate()
        self.assertEqual(passing.assertion_state, "pass")
        passing.action_complete()
        self.assertEqual(passing.state, "complete")
        self.assertEqual(checklist.complete_steps, 1)
        self.assertEqual(checklist.exception_steps, 1)

    def test_step_without_evidence_cannot_pass(self):
        checklist = self._checklist()
        step = checklist.step_ids[0]
        step.write({"expected": 500.0, "actual": 500.0, "evidence": ""})
        step.action_evaluate()
        self.assertEqual(step.assertion_state, "pass")
        with self.assertRaises(UserError):
            step.action_complete()
        self.assertEqual(step.state, "open")
        step.write({"evidence": "Signed close schedule"})
        step.action_complete()
        self.assertEqual(step.state, "complete")

    def test_checklist_covers_monthly_and_annual_close_sequence(self):
        monthly = self._checklist("monthly")
        self.assertEqual(
            [step.code for step in monthly.step_ids],
            ["cutoff", "bank", "subledger", "inventory", "tax", "statements", "cross_tie", "review"],
        )
        self.assertEqual(monthly.total_steps, 8)
        annual = self.env["report.close.checklist"].create(
            {
                "name": "Close 2026 annual",
                "company_id": self.company.id,
                "period_type": "annual",
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 12, 31),
            }
        )
        annual.action_load_steps()
        annual_codes = [step.code for step in annual.step_ids]
        self.assertIn("tax_provision", annual_codes)
        self.assertIn("nolco", annual_codes)
        self.assertIn("annual_statements", annual_codes)
        self.assertEqual(annual_codes.index("tax_provision"), 6)
        self.assertEqual(annual_codes[-1], "review")
        self.assertEqual(annual.total_steps, 11)
