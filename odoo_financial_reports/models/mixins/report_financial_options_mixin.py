# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Shared options contract for every financial report.

One option object carries the company, the date scope, the comparative dates, the posted/draft state and
the rounding. No report computes its own period logic or drafts its own rounding. The mixin is shared by
the standalone options record and by every report wizard.
"""

from datetime import date

from dateutil.relativedelta import relativedelta
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ReportFinancialOptionsMixin(models.AbstractModel):
    _name = "report.financial.options.mixin"
    _description = "Financial report options contract"

    name = fields.Char(compute="_compute_name")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    date_from = fields.Date(
        required=True, string="Date from", default=lambda self: fields.Date.context_today(self).replace(day=1)
    )
    date_to = fields.Date(
        required=True, string="Date to", default=lambda self: fields.Date.context_today(self)
    )
    comparative_date_from = fields.Date(
        string="Comparative date from", compute="_compute_comparative_dates", store=False, readonly=False
    )
    comparative_date_to = fields.Date(
        string="Comparative date to", compute="_compute_comparative_dates", store=False, readonly=False
    )
    posted_only = fields.Boolean(default=True, string="Posted only")
    currency_id = fields.Many2one("res.currency", compute="_compute_currency", store=False)
    rounding = fields.Selection(
        selection=[("0.01", "Centavos"), ("1", "Whole pesos")],
        default="0.01",
        required=True,
        string="Rounding",
    )
    draft_count = fields.Integer(compute="_compute_draft_stats", string="Draft entries excluded")
    draft_amount = fields.Monetary(
        compute="_compute_draft_stats", currency_field="currency_id", string="Draft value excluded"
    )

    @api.depends("company_id", "date_from", "date_to")
    def _compute_name(self):
        for options in self:
            parts = []
            if options.company_id:
                parts.append(options.company_id.display_name)
            if options.date_from and options.date_to:
                parts.append(f"{options.date_from} to {options.date_to}")
            options.name = " · ".join(parts) or "Financial report options"

    @api.depends("company_id")
    def _compute_currency(self):
        for options in self:
            options.currency_id = options.company_id.currency_id

    @api.depends("date_from", "date_to")
    def _compute_comparative_dates(self):
        for options in self:
            if options.date_from and options.date_to:
                options.comparative_date_from = options.date_from - relativedelta(years=1)
                options.comparative_date_to = options.date_to - relativedelta(years=1)
            else:
                options.comparative_date_from = False
                options.comparative_date_to = False

    @api.depends("company_id", "date_from", "date_to", "posted_only")
    def _compute_draft_stats(self):
        service = self.env["report.financial.balance"]
        for options in self:
            stats = service.get_draft_stats(options)
            options.draft_count = stats["count"]
            options.draft_amount = float(stats["amount"])

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for options in self:
            if options.date_from and options.date_to and options.date_from > options.date_to:
                raise ValidationError("The start date must not be later than the end date.")

    def _get_rounding_step(self):
        """Return the rounding step as a Decimal: 0.01 for centavos, 1 for whole pesos."""
        from decimal import Decimal

        self.ensure_one()
        return Decimal(self.rounding or "0.01")

    def round_amount(self, amount):
        """Round a value to the display step, half up. Never absorb a difference; present it."""
        from decimal import ROUND_HALF_UP, Decimal

        self.ensure_one()
        step = self._get_rounding_step()
        value = Decimal(str(amount))
        return (value / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step

    def within(self, day):
        """True when the given date lies inside the report period, bounds inclusive."""
        self.ensure_one()
        return bool(
            day
            and self.date_from
            and self.date_to
            and self.date_from <= (day if isinstance(day, date) else fields.Date.to_date(day)) <= self.date_to
        )
