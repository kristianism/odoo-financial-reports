# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Period close checklist with per-step evidence and assertion evaluation.

A checklist follows the Finance close-cycle sequence for a monthly or an annual close. Each step carries
its evidence and either an assertion block (expected against actual, evaluated through the report
assertion framework) or manual acceptance by a named user. A step cannot be completed while its linked
assertion fails unless an accepted exception names the acceptor and the reason; no step passes without
evidence. The checklist never posts anything.
"""

from odoo import api, fields, models
from odoo.exceptions import UserError

MONTHLY_STEPS = [
    ("cutoff", "Cut-off and accruals", "Cut-off exceptions explained; GRNI and accrual schedules reviewed."),
    ("bank", "Bank reconciliation", "Every bank journal ties to its statement and suspense is zero."),
    ("subledger", "Receivables and payables subledger", "Partner residuals tie to the control accounts."),
    ("inventory", "Inventory and COGS", "Stock at cost ties to GL and the COGS roll-forward closes."),
    ("tax", "VAT and withholding", "VAT and withholding schedules tie to the posted tax lines."),
    ("statements", "Financial statements", "Statements render with a passing assertion block."),
    ("cross_tie", "Statement cross-ties", "Net income, cash and equity cross-ties pass."),
    ("review", "Review and certification", "Manager review and certification recorded."),
]

ANNUAL_STEPS = MONTHLY_STEPS[:6] + [
    ("tax_provision", "Annual tax provision", "Book-to-tax reconciliation and indicative provision reviewed."),
    ("nolco", "NOLCO register", "NOLCO schedule and expiry flags reviewed."),
    ("annual_statements", "Annual statements and comparatives", "Annual statements with prior-year comparatives."),
] + MONTHLY_STEPS[6:]


class ReportCloseChecklist(models.Model):
    _name = "report.close.checklist"
    _description = "Period close checklist"
    _order = "date_to desc, id desc"

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    period_type = fields.Selection(
        selection=[("monthly", "Monthly"), ("annual", "Annual")],
        required=True,
        default="monthly",
        string="Close type",
    )
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    step_ids = fields.One2many("report.close.step", "checklist_id", string="Steps")
    total_steps = fields.Integer(compute="_compute_progress", store=False)
    complete_steps = fields.Integer(compute="_compute_progress", store=False)
    exception_steps = fields.Integer(compute="_compute_progress", store=False)
    open_steps = fields.Integer(compute="_compute_progress", store=False)
    failing_assertions = fields.Integer(compute="_compute_progress", store=False)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for checklist in self:
            if checklist.date_from and checklist.date_to and checklist.date_from > checklist.date_to:
                raise UserError("The period start must not be later than the period end.")

    def _template_steps(self):
        self.ensure_one()
        return ANNUAL_STEPS if self.period_type == "annual" else MONTHLY_STEPS

    def action_load_steps(self):
        """Load the Finance close-cycle sequence for the checklist type."""
        for checklist in self:
            checklist.step_ids.unlink()
            commands = []
            for index, (code, name, description) in enumerate(checklist._template_steps()):
                commands.append(
                    (
                        0,
                        0,
                        {
                            "sequence": (index + 1) * 10,
                            "code": code,
                            "name": name,
                            "description": description,
                            "check_code": "assertion",
                            "tie_target": description,
                        },
                    )
                )
            checklist.write({"step_ids": commands})
        return True

    @api.depends(
        "step_ids.state",
        "step_ids.assertion_state",
        "step_ids.check_code",
    )
    def _compute_progress(self):
        for checklist in self:
            checklist.total_steps = len(checklist.step_ids)
            checklist.complete_steps = len(
                checklist.step_ids.filtered(lambda step: step.state == "complete")
            )
            checklist.exception_steps = len(
                checklist.step_ids.filtered(lambda step: step.state == "exception")
            )
            checklist.open_steps = len(checklist.step_ids.filtered(lambda step: step.state == "open"))
            checklist.failing_assertions = len(
                checklist.step_ids.filtered(
                    lambda step: step.check_code == "assertion" and step.assertion_state == "fail"
                )
            )


class ReportCloseStep(models.Model):
    _name = "report.close.step"
    _description = "Close checklist step"
    _order = "checklist_id, sequence, id"

    checklist_id = fields.Many2one(
        "report.close.checklist", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    code = fields.Char(required=True)
    name = fields.Char(required=True)
    description = fields.Text()
    check_code = fields.Selection(
        selection=[("assertion", "Assertion block"), ("manual", "Manual acceptance")],
        required=True,
        default="assertion",
        string="Evaluation",
    )
    tie_target = fields.Char(string="Ties to")
    expected = fields.Monetary(currency_field="currency_id", default=0.0)
    actual = fields.Monetary(currency_field="currency_id", default=0.0)
    assertion_name = fields.Char(readonly=True)
    assertion_state = fields.Selection(
        selection=[("pending", "Pending"), ("pass", "Pass"), ("fail", "Fail"), ("manual", "Manual acceptance")],
        default="pending",
        readonly=True,
        string="Assertion state",
    )
    assertion_difference = fields.Monetary(
        currency_field="currency_id", readonly=True, string="Difference"
    )
    evaluated_at = fields.Datetime(readonly=True, string="Evaluated at")
    evidence = fields.Text(string="Evidence")
    accepted_by = fields.Many2one("res.users", string="Accepted by")
    exception_reason = fields.Text(string="Accepted exception reason")
    state = fields.Selection(
        selection=[("open", "Open"), ("complete", "Complete"), ("exception", "Accepted exception")],
        default="open",
        required=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        "res.currency", related="checklist_id.company_id.currency_id", readonly=True, string="Currency"
    )

    def action_evaluate(self):
        """Evaluate the step: an assertion step calls the assertion framework; a manual step waits for a human."""
        for step in self:
            if step.check_code == "manual":
                step.write(
                    {
                        "assertion_name": step.name,
                        "assertion_state": "manual",
                        "assertion_difference": 0.0,
                        "evaluated_at": fields.Datetime.now(),
                    }
                )
                continue
            assertion = self.env["report.assertion"].check(
                step.name,
                step.tie_target or step.description or step.name,
                step.expected,
                step.actual,
                company_id=step.checklist_id.company_id.id,
                date_from=step.checklist_id.date_from,
                date_to=step.checklist_id.date_to,
            )
            step.write(
                {
                    "assertion_name": assertion.name,
                    "assertion_state": assertion.state,
                    "assertion_difference": assertion.difference,
                    "evaluated_at": fields.Datetime.now(),
                }
            )
        return True

    def action_complete(self):
        """Complete a step only with evidence; failing assertions need a named accepted exception."""
        for step in self:
            if not (step.evidence and step.evidence.strip()):
                raise UserError("A close step cannot pass without evidence.")
            if step.check_code == "manual":
                if not step.accepted_by:
                    raise UserError("A manual close step needs the user who accepted it.")
                step.write({"state": "complete"})
                continue
            if step.assertion_state == "pending":
                raise UserError("Evaluate the assertion before completing the step.")
            if step.assertion_state == "fail":
                if not (
                    step.accepted_by
                    and step.exception_reason
                    and step.exception_reason.strip()
                ):
                    raise UserError(
                        "A failing assertion blocks completion unless an accepted exception names "
                        "who accepted it and why."
                    )
                step.write({"state": "exception"})
                continue
            step.write({"state": "complete"})
        return True

    def action_reopen(self):
        for step in self:
            step.write({"state": "open"})
        return True
