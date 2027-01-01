# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestCloseConsole(FinancialReportCase):
    def _failing_checklist(self):
        checklist = self.env["report.close.checklist"].create(
            {
                "name": "Close 2026-01",
                "company_id": self.company.id,
                "period_type": "monthly",
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        checklist.action_load_steps()
        step = checklist.step_ids.filtered(lambda row: row.code == "bank")[:1]
        step.write({"expected": 100.0, "actual": 80.0, "evidence": "Bank reconciliation draft"})
        step.action_evaluate()
        return checklist, step

    def test_failing_assertion_reachable_in_one_click_and_no_accounting_writes(self):
        checklist, step = self._failing_checklist()
        self.assertEqual(step.assertion_state, "fail")
        self.assertEqual(checklist.failing_assertions, 1)
        move_count = self.env["account.move"].search_count([])
        line_count = self.env["account.move.line"].search_count([])
        console = self.env["report.close.console"].create(
            {
                "company_id": self.company.id,
                "period_type": "monthly",
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        console.action_refresh()
        self.assertEqual(console.checklist_id, checklist)
        self.assertIn("1 failing assertions", console.checklist_summary)
        self.assertEqual(len(console.failing_line_ids), 1)
        failing = console.failing_line_ids[0]
        self.assertEqual(failing.step_code, "bank")
        self.assertAlmostEqual(failing.difference, -20.0)
        self.assertEqual(failing.note, "Unresolved")
        action = failing.action_open()
        self.assertEqual(action["type"], "ir.actions.act_window")
        self.assertEqual(action["res_model"], "report.close.checklist")
        self.assertEqual(action["res_id"], checklist.id)
        # reports are one click away as well
        trial_link = console.link_ids.filtered(lambda link: link.name == "Trial Balance")[:1]
        self.assertTrue(trial_link)
        trial_action = trial_link.action_open()
        self.assertEqual(trial_action["res_model"], "report.trial.balance")
        self.assertIn("flux review sheet", console.signoff_status)
        self.assertIn("certificate", console.signoff_status)
        # the console and its drill-down perform no writes to accounting data
        self.assertEqual(self.env["account.move"].search_count([]), move_count)
        self.assertEqual(self.env["account.move.line"].search_count([]), line_count)
