# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestCloseCertificate(FinancialReportCase):
    def _complete_checklist(self):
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
        for step in checklist.step_ids:
            step.write({"evidence": "Signed schedule", "expected": 1.0, "actual": 1.0})
            step.action_evaluate()
            step.action_complete()
        return checklist

    def _certificate(self, checklist=None):
        return self.env["report.close.certificate"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
                "checklist_id": checklist.id if checklist else False,
            }
        )

    def test_certificate_hash_reproduces_on_rerun(self):
        self._post_move(
            date(2026, 1, 15),
            [(self.asset_account, 250.0, 0, "sale"), (self.income_account, 0, 250.0, "sale")],
        )
        checklist = self._complete_checklist()
        certificate = self._certificate(checklist)
        certificate.action_issue()
        self.assertEqual(certificate.state, "issued")
        self.assertEqual(len(certificate.trial_balance_hash), 64)
        self.assertIn("8/8 complete", certificate.checklist_result)
        self.assertTrue(certificate.hash_reproduces())
        self.assertTrue(certificate.action_verify_hash())
        # a new posted entry changes the trial balance, so the stored hash no longer reproduces
        self._post_move(
            date(2026, 1, 20),
            [(self.asset_account, 50.0, 0, "sale"), (self.income_account, 0, 50.0, "sale")],
        )
        self.assertFalse(certificate.hash_reproduces())
        with self.assertRaises(UserError):
            certificate.action_verify_hash()

    def test_module_never_sets_lock_date_and_certificate_records_approver_locks(self):
        self.company.write(
            {
                "fiscalyear_lock_date": date(2025, 12, 31),
                "tax_lock_date": date(2025, 12, 31),
                "sale_lock_date": date(2025, 12, 31),
                "purchase_lock_date": date(2025, 12, 31),
            }
        )
        checklist = self._complete_checklist()
        certificate = self._certificate(checklist)
        certificate.action_issue()
        self.assertEqual(self.company.fiscalyear_lock_date, date(2025, 12, 31))
        self.assertEqual(certificate.fiscalyear_lock_date, date(2025, 12, 31))
        self.assertEqual(certificate.tax_lock_date, date(2025, 12, 31))
        self.assertEqual(certificate.sale_lock_date, date(2025, 12, 31))
        self.assertEqual(certificate.purchase_lock_date, date(2025, 12, 31))
        self.assertIn("Lock dates at sign-off", certificate.evidence_pack)
        self.assertEqual(certificate.signoff_user_id, self.env.user)
        self.assertTrue(certificate.signoff_at)
        # what the approver changes later does not rewrite the snapshot
        self.company.write({"fiscalyear_lock_date": date(2026, 1, 31)})
        self.assertEqual(certificate.fiscalyear_lock_date, date(2025, 12, 31))

    def test_issued_certificate_cannot_be_edited_or_deleted(self):
        checklist = self._complete_checklist()
        certificate = self._certificate(checklist)
        certificate.write({"date_from": date(2026, 1, 1)})
        self.assertEqual(certificate.date_from, date(2026, 1, 1))
        certificate.action_issue()
        with self.assertRaises(UserError):
            certificate.write({"date_to": date(2026, 1, 15)})
        with self.assertRaises(UserError):
            certificate.write({"checklist_result": "tampered"})
        with self.assertRaises(UserError):
            certificate.unlink()
        with self.assertRaises(UserError):
            certificate.action_issue()

    def test_certificate_cannot_issue_with_open_checklist(self):
        checklist = self.env["report.close.checklist"].create(
            {
                "name": "Open close",
                "company_id": self.company.id,
                "period_type": "monthly",
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        checklist.action_load_steps()
        certificate = self._certificate(checklist)
        with self.assertRaises(UserError):
            certificate.action_issue()
        self.assertEqual(certificate.state, "draft")
