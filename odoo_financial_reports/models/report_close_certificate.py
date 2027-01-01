# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Close certificate: an immutable, reproducible snapshot of the period close.

The certificate references the trial balance hash computed with the same canonical payload as the
trial balance certification, the checklist result, the lock dates the approver had set at sign-off, the
signer and the timestamp. Issued certificates cannot be edited or deleted. The module never sets a lock
date itself; it only records the company lock dates in force when the certificate is signed.
"""

from decimal import Decimal

from odoo import api, fields, models
from odoo.exceptions import UserError

from .report_certification import canonical_hash


class ReportCloseCertificate(models.Model):
    _name = "report.close.certificate"
    _description = "Close certificate"
    _order = "id desc"

    name = fields.Char(compute="_compute_name", store=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    date_from = fields.Date(required=True, string="Date from")
    date_to = fields.Date(required=True, string="Date to")
    posted_only = fields.Boolean(default=True, string="Posted only")
    checklist_id = fields.Many2one("report.close.checklist", string="Close checklist")
    trial_balance_hash = fields.Char(size=64, readonly=True, string="Trial balance hash")
    checklist_result = fields.Text(readonly=True, string="Checklist result")
    trial_balance_snapshot = fields.Text(readonly=True, string="Trial balance snapshot")
    fiscalyear_lock_date = fields.Date(readonly=True, string="Fiscal year lock date at sign-off")
    tax_lock_date = fields.Date(readonly=True, string="Tax lock date at sign-off")
    sale_lock_date = fields.Date(readonly=True, string="Sale lock date at sign-off")
    purchase_lock_date = fields.Date(readonly=True, string="Purchase lock date at sign-off")
    hard_lock_date = fields.Date(readonly=True, string="Hard lock date at sign-off")
    signoff_user_id = fields.Many2one("res.users", readonly=True, string="Signed off by")
    signoff_at = fields.Datetime(readonly=True, string="Signed off at")
    state = fields.Selection(
        selection=[("draft", "Draft"), ("issued", "Issued")],
        default="draft",
        required=True,
        readonly=True,
    )
    evidence_pack = fields.Text(readonly=True, string="Evidence pack")

    @api.depends("company_id", "date_from", "date_to")
    def _compute_name(self):
        for certificate in self:
            certificate.name = "Close certificate {} {} to {}".format(
                certificate.company_id.display_name or "",
                certificate.date_from or "",
                certificate.date_to or "",
            ).strip()

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for certificate in self:
            if certificate.date_from and certificate.date_to and certificate.date_from > certificate.date_to:
                raise UserError("The period start must not be later than the period end.")

    def _compute_trial_balance(self):
        """Compute the trial balance hash with the same canonical payload as the certification."""
        self.ensure_one()
        tb = self.env["report.trial.balance"].create(
            {
                "company_id": self.company_id.id,
                "date_from": self.date_from,
                "date_to": self.date_to,
                "posted_only": self.posted_only,
            }
        )
        tb._generate_lines()
        lines = tb.line_ids.sorted(key=lambda line: (line.code or "", line.account_id.id or 0))
        payload_rows = [
            [
                line.code or "",
                line.account_type or "",
                f"{line.opening:.2f}",
                f"{line.movement_debit:.2f}",
                f"{line.movement_credit:.2f}",
                f"{line.closing:.2f}",
                f"{line.prior_closing:.2f}",
                f"{line.change:.2f}",
            ]
            for line in lines
        ]
        total_debit = sum((Decimal(str(line.movement_debit)) for line in lines), Decimal("0"))
        total_credit = sum((Decimal(str(line.movement_credit)) for line in lines), Decimal("0"))
        payload = {
            "report_type": "trial_balance",
            "company_id": self.company_id.id,
            "date_from": str(self.date_from),
            "date_to": str(self.date_to),
            "posted_only": bool(self.posted_only),
            "rows": payload_rows,
        }
        snapshot = "\n".join(
            [
                "Trial balance {} to {} ({} lines)".format(self.date_from, self.date_to, len(lines)),
                "Total debit: {:.2f}".format(total_debit),
                "Total credit: {:.2f}".format(total_credit),
            ]
        )
        content_hash = canonical_hash(payload)
        tb.unlink()
        return content_hash, snapshot

    def _checklist_snapshot(self):
        self.ensure_one()
        checklist = self.checklist_id
        if not checklist:
            return "No close checklist linked."
        rows = [
            "Checklist {} ({}): {}/{} complete, {} accepted exceptions, {} failing assertions".format(
                checklist.name or "",
                checklist.date_to or "",
                checklist.complete_steps,
                checklist.total_steps,
                checklist.exception_steps,
                checklist.failing_assertions,
            )
        ]
        for step in checklist.step_ids.sorted(key=lambda row: (row.sequence, row.id)):
            rows.append(
                "{:>3}. [{}] {} - {} (evidence: {})".format(
                    step.sequence,
                    step.state,
                    step.code or "",
                    step.name or "",
                    (step.evidence or "").replace("\n", " "),
                )
            )
        return "\n".join(rows)

    def action_issue(self):
        """Issue the immutable certificate, recording the lock dates in force; never sets a lock date."""
        for certificate in self:
            if certificate.state == "issued":
                raise UserError("This close certificate is already issued.")
            checklist = certificate.checklist_id
            if checklist and (checklist.open_steps or checklist.failing_assertions):
                raise UserError(
                    "The close checklist has open steps or failing assertions; "
                    "complete it before issuing the certificate."
                )
            content_hash, snapshot = certificate._compute_trial_balance()
            checklist_result = certificate._checklist_snapshot()
            company = certificate.company_id
            certificate.write(
                {
                    "trial_balance_hash": content_hash,
                    "trial_balance_snapshot": snapshot,
                    "checklist_result": checklist_result,
                    "fiscalyear_lock_date": company.fiscalyear_lock_date,
                    "tax_lock_date": company.tax_lock_date,
                    "sale_lock_date": company.sale_lock_date,
                    "purchase_lock_date": company.purchase_lock_date,
                    "hard_lock_date": company.hard_lock_date,
                    "signoff_user_id": self.env.user.id,
                    "signoff_at": fields.Datetime.now(),
                    "state": "issued",
                    "evidence_pack": "\n".join(
                        [
                            "Close certificate: {}".format(certificate.name),
                            "Trial balance hash: {}".format(content_hash),
                            snapshot,
                            checklist_result,
                            "Lock dates at sign-off: fiscal {}; tax {}; sale {}; purchase {}; hard {}".format(
                                company.fiscalyear_lock_date or "none",
                                company.tax_lock_date or "none",
                                company.sale_lock_date or "none",
                                company.purchase_lock_date or "none",
                                company.hard_lock_date or "none",
                            ),
                            "Signed off by {} at {}".format(self.env.user.display_name, fields.Datetime.now()),
                        ]
                    ),
                }
            )
        return True

    def hash_reproduces(self):
        """Recompute the trial balance hash now and compare it with the issued snapshot."""
        self.ensure_one()
        if not self.trial_balance_hash:
            return False
        current_hash, _snapshot = self._compute_trial_balance()
        return current_hash == self.trial_balance_hash

    def action_verify_hash(self):
        for certificate in self:
            if not certificate.hash_reproduces():
                raise UserError("The trial balance hash no longer reproduces; the period changed after sign-off.")
        return True

    def write(self, vals):
        if any(certificate.state == "issued" for certificate in self):
            raise UserError("An issued close certificate cannot be edited.")
        return super().write(vals)

    def unlink(self):
        if any(certificate.state == "issued" for certificate in self):
            raise UserError("An issued close certificate cannot be deleted.")
        return super().unlink()
