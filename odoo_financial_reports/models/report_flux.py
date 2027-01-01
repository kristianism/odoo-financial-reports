# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Flux review sheet: every account movement above the entity threshold needs a named cause before sign-off.

The threshold is a per-company parameter (res.company.flux_review_threshold), never a code constant. The
sheet lists each account movement in the period, flags movers whose absolute movement is above the
threshold, and blocks sign-off while any flagged mover has no cause. The sheet never posts anything.
"""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ResCompany(models.Model):
    _inherit = "res.company"

    flux_review_threshold = fields.Monetary(
        currency_field="currency_id",
        default=0.0,
        string="Flux review threshold",
        help="Account movements above this amount must be explained on the flux review sheet before sign-off.",
    )


class ReportFluxLine(models.Model):
    _name = "report.flux.line"
    _description = "Flux review line"
    _order = "code, id"

    sheet_id = fields.Many2one("report.flux.sheet", required=True, ondelete="cascade", index=True)
    account_id = fields.Many2one("account.account", string="Account")
    code = fields.Char(string="Code")
    name = fields.Char(string="Account")
    account_type = fields.Char(string="Type")
    movement = fields.Monetary(currency_field="currency_id", string="Movement")
    threshold = fields.Monetary(currency_field="currency_id", string="Threshold")
    above_threshold = fields.Boolean(string="Above threshold")
    cause = fields.Char(string="Named cause")
    currency_id = fields.Many2one(
        "res.currency", related="sheet_id.company_id.currency_id", readonly=True, string="Currency"
    )


class ReportFluxSheet(models.Model):
    _name = "report.flux.sheet"
    _description = "Flux review sheet"
    _order = "date_to desc, id desc"

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    threshold = fields.Monetary(currency_field="currency_id", string="Threshold applied")
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True, string="Currency"
    )
    line_ids = fields.One2many("report.flux.line", "sheet_id", string="Accounts")
    mover_count = fields.Integer(compute="_compute_counts", store=False)
    unexplained_count = fields.Integer(compute="_compute_counts", store=False)
    state = fields.Selection(
        selection=[("draft", "Draft"), ("signed", "Signed off")],
        default="draft",
        required=True,
        readonly=True,
    )
    signed_by = fields.Many2one("res.users", readonly=True, string="Signed off by")
    signed_at = fields.Datetime(readonly=True, string="Signed off at")

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for sheet in self:
            if sheet.date_from and sheet.date_to and sheet.date_from > sheet.date_to:
                raise UserError("The period start must not be later than the period end.")

    def action_generate(self):
        """Populate account movements and compare each with the entity threshold parameter."""
        for sheet in self:
            sheet.line_ids.unlink()
            threshold = quantize(sheet.company_id.flux_review_threshold)
            options = self.env["report.financial.options"].create(
                {
                    "company_id": sheet.company_id.id,
                    "date_from": sheet.date_from,
                    "date_to": sheet.date_to,
                    "posted_only": True,
                }
            )
            rows = self.env["report.financial.balance"].get_account_balances(options)
            commands = []
            for row in rows:
                movement = quantize(row["movement"])
                if movement == 0:
                    continue
                commands.append(
                    (
                        0,
                        0,
                        {
                            "account_id": row["account_id"],
                            "code": row.get("code") or "",
                            "name": row.get("name") or "",
                            "account_type": row.get("account_type") or "",
                            "movement": float(movement),
                            "threshold": float(threshold),
                            "above_threshold": abs(movement) > threshold,
                        },
                    )
                )
            sheet.write({"threshold": float(threshold), "line_ids": commands})
        return True

    @api.depends("line_ids.above_threshold", "line_ids.cause")
    def _compute_counts(self):
        for sheet in self:
            movers = sheet.line_ids.filtered(lambda line: line.above_threshold)
            unexplained = movers.filtered(lambda line: not (line.cause and line.cause.strip()))
            sheet.mover_count = len(movers)
            sheet.unexplained_count = len(unexplained)

    def action_sign_off(self):
        """Sign the flux sheet only when every mover above the threshold has a named cause."""
        for sheet in self:
            unexplained = sheet.line_ids.filtered(
                lambda line: line.above_threshold and not (line.cause and line.cause.strip())
            )
            if unexplained:
                names = ", ".join(f"{line.code} {line.name} ({line.movement:.2f})" for line in unexplained)
                raise UserError(
                    "Flux review blocks sign-off: movers above the threshold without a named cause: " + names
                )
            sheet.write(
                {
                    "state": "signed",
                    "signed_by": self.env.user.id,
                    "signed_at": fields.Datetime.now(),
                }
            )
        return True
