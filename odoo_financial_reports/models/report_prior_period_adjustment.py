# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Prior-period adjustment register and closed-years register.

The prior-period adjustment register links posted entries that correct an earlier period; its total equals
the restatement column of the statement of changes in equity. The closed-years register records which
fiscal years are closed and drives the retained earnings computation by reading the balance at the latest
closed year end. No closing journal entry is ever generated: fiscal-year close in Odoo Community leaves
profit and loss balances in place (ADR 0004, retained earnings carry-over).
"""

from decimal import Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .report_cash_flow_engine import quantize
from .report_sce import (
    EQUITY_ACCOUNT_TYPES,
    OPENING_OPTIONS_DATE,
    SCE_CLASS_KEYS,
)


class ReportPriorPeriodAdjustment(models.Model):
    _name = "report.prior.period.adjustment"
    _description = "Prior-period adjustment register"
    _order = "date desc, id desc"

    name = fields.Char(required=True, string="Reference")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    move_id = fields.Many2one("account.move", required=True, string="Journal entry")
    date = fields.Date(compute="_compute_date", store=True, string="Posting date")
    affected_date_from = fields.Date(required=True, string="Affected period from")
    affected_date_to = fields.Date(required=True, string="Affected period to")
    restated_opening = fields.Boolean(default=True, string="Restates opening")
    state = fields.Selection(
        selection=[("draft", "Draft"), ("posted", "Posted")], compute="_compute_state", store=True
    )
    equity_effect = fields.Float(
        compute="_compute_equity_effect", store=True, digits=(16, 2), string="Effect on equity"
    )

    @api.depends("move_id", "move_id.date")
    def _compute_date(self):
        for record in self:
            record.date = record.move_id.date

    @api.depends("move_id", "move_id.state")
    def _compute_state(self):
        for record in self:
            record.state = record.move_id.state if record.move_id else "draft"

    @api.depends("move_id", "move_id.line_ids.balance")
    def _compute_equity_effect(self):
        for record in self:
            total = Decimal("0")
            if record.move_id:
                for line in record.move_id.line_ids:
                    if line.account_id.account_type in EQUITY_ACCOUNT_TYPES:
                        total += -Decimal(str(line.balance))
            record.equity_effect = float(quantize(total))

    @api.constrains("move_id")
    def _check_move_posted(self):
        for record in self:
            if record.move_id and record.move_id.state not in ("draft", "posted"):
                raise ValidationError("A prior-period adjustment must reference a journal entry.")

    @api.constrains("affected_date_from", "affected_date_to")
    def _check_period(self):
        for record in self:
            if record.affected_date_from and record.affected_date_to and record.affected_date_from > record.affected_date_to:
                raise ValidationError("The affected period start must not be later than its end.")

    @api.model
    def get_period_effects(self, company, date_from, date_to):
        """Display effect per equity class of register entries posted inside the period, plus the total."""
        effects = {key: Decimal("0") for key in SCE_CLASS_KEYS}
        records = self.search(
            [
                ("company_id", "=", company.id),
                ("move_id.state", "=", "posted"),
                ("move_id.date", ">=", date_from),
                ("move_id.date", "<=", date_to),
                ("restated_opening", "=", True),
            ]
        )
        for record in records:
            for line in record.move_id.line_ids:
                account = line.account_id.with_company(company)
                if account.account_type in EQUITY_ACCOUNT_TYPES:
                    row = {
                        "account_type": account.account_type,
                        "group_id": account.group_id.id if account.group_id else False,
                    }
                    row_class = self.env["report.equity.classification"].classify_row(company, row)
                    effects[row_class] += -Decimal(str(line.balance))
        effects = {key: quantize(value) for key, value in effects.items()}
        return effects, quantize(sum(effects.values(), Decimal("0")))


class ReportClosedYear(models.Model):
    _name = "report.closed.year"
    _description = "Closed fiscal year register"
    _order = "date_to desc"

    name = fields.Char(required=True, string="Fiscal year")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    date_from = fields.Date(required=True, string="Year start")
    date_to = fields.Date(required=True, string="Year end")
    state = fields.Selection(
        selection=[("open", "Open"), ("closed", "Closed")], default="open", required=True, string="State"
    )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for record in self:
            if record.date_from and record.date_to and record.date_from > record.date_to:
                raise ValidationError("The fiscal year start must not be later than its end.")

    @api.model
    def get_latest_closed(self, company, on_date=None):
        domain = [("company_id", "=", company.id), ("state", "=", "closed")]
        if on_date:
            domain.append(("date_to", "<=", on_date))
        return self.search(domain, order="date_to desc, id desc", limit=1)

    @api.model
    def get_retained_earnings(self, company, on_date=None):
        """Retained earnings per the closed-years register: the retained balance at the latest closed year end.

        The figure is read from the balance at that single date, so a later open year does not double count it.
        No closing entry is created.
        """
        closed = self.get_latest_closed(company, on_date)
        if not closed:
            return {"date": False, "amount": Decimal("0")}
        service = self.env["report.financial.balance"]
        options = self.env["report.financial.options"].create(
            {
                "company_id": company.id,
                "date_from": OPENING_OPTIONS_DATE,
                "date_to": closed.date_to,
            }
        )
        total = Decimal("0")
        for row in service.get_account_balances(options):
            if (
                row["account_type"] in EQUITY_ACCOUNT_TYPES
                and self.env["report.equity.classification"].classify_row(company, row)
                == "retained_earnings"
            ):
                total += -row["closing"]
        return {"date": closed.date_to, "amount": quantize(total)}

    @api.model
    def get_retained_earnings_classes(self, company, on_date=None):
        """Per-class breakdown of equity at the latest closed year end (register view for the SCE opening)."""
        closed = self.get_latest_closed(company, on_date)
        result = {key: Decimal("0") for key in SCE_CLASS_KEYS}
        if not closed:
            return {"date": False, "classes": result}
        service = self.env["report.financial.balance"]
        options = self.env["report.financial.options"].create(
            {
                "company_id": company.id,
                "date_from": OPENING_OPTIONS_DATE,
                "date_to": closed.date_to,
            }
        )
        for row in service.get_account_balances(options):
            if row["account_type"] in EQUITY_ACCOUNT_TYPES:
                row_class = self.env["report.equity.classification"].classify_row(company, row)
                result[row_class] += -row["closing"]
        result = {key: quantize(value) for key, value in result.items()}
        return {"date": closed.date_to, "classes": result}

    def action_close_year(self):
        """Mark a fiscal year closed. Deliberately creates no accounting entry (ADR 0004)."""
        for record in self:
            record.state = "closed"
        return True
