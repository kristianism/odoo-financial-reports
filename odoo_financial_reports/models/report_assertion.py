# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Assertion block: every report states what its figure ties to and the difference, to 0.01 PHP."""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")


class ReportAssertion(models.TransientModel):
    _name = "report.assertion"
    _description = "Financial report assertion"
    _order = "id"

    name = fields.Char(required=True)
    tie_target = fields.Char(required=True, string="Ties to")
    expected = fields.Monetary(currency_field="currency_id", default=0.0, string="Expected")
    actual = fields.Monetary(currency_field="currency_id", default=0.0, string="Actual")
    difference = fields.Monetary(currency_field="currency_id", compute="_compute_state", store=False)
    state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_state",
        store=False,
        string="State",
    )
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, string="Company")
    currency_id = fields.Many2one(
        "res.currency", compute="_compute_currency", store=False, string="Currency"
    )
    date_from = fields.Date(string="Date from")
    date_to = fields.Date(string="Date to")
    trial_balance_id = fields.Many2one("report.trial.balance", ondelete="cascade", index=False)
    partner_aging_id = fields.Many2one("report.partner.aging", ondelete="cascade", index=False)
    open_items_id = fields.Many2one("report.open.items", ondelete="cascade", index=False)
    statement_wizard_id = fields.Many2one("report.statement.wizard", ondelete="cascade", index=False)
    cash_flow_id = fields.Many2one("report.cash.flow.wizard", ondelete="cascade", index=False)
    sce_wizard_id = fields.Many2one("report.sce.wizard", ondelete="cascade", index=False)

    @api.depends("company_id")
    def _compute_currency(self):
        for assertion in self:
            assertion.currency_id = assertion.company_id.currency_id or self.env.company.currency_id

    @api.depends("expected", "actual")
    def _compute_state(self):
        for assertion in self:
            difference = (Decimal(str(assertion.actual or 0)) - Decimal(str(assertion.expected or 0))).quantize(
                CENTAVO, rounding=ROUND_HALF_UP
            )
            assertion.difference = float(difference)
            assertion.state = "pass" if difference == 0 else "fail"

    @api.model
    def check(self, name, tie_target, expected, actual, **extra):
        """Evaluation service: create one assertion, evaluate it and return the record."""
        vals = {"name": name, "tie_target": tie_target, "expected": expected, "actual": actual}
        vals.update(extra)
        return self.create(vals)

    @api.model
    def require_pass(self, assertions):
        """The rendering gate: a report cannot render without a passing assertion block."""
        assertions = assertions or self.browse()
        if not assertions:
            raise UserError("A report needs at least one assertion block before it can render.")
        failed = assertions.filtered(lambda a: a.state != "pass")
        if failed:
            lines = [
                f"- {a.name}: expected {a.expected:.2f}, actual {a.actual:.2f}, difference {a.difference:.2f}"
                for a in failed
            ]
            raise UserError("The report cannot render while an assertion fails:\n" + "\n".join(lines))
        return True
