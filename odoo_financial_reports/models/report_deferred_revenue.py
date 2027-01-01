# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Deferred revenue register: contract liabilities and the revenue they release.

Built on the shared register base. Each contract carries the source invoice/entry, the contract liability
GL account and the revenue account. Monthly release lines recognise the deferred amount: each release is
dated the first day of the month after its period, a mid-month start keeps its partial first period, and
the contract-end residue is released in the final period. The register never writes to the ledger; it ties
its remaining balance to the GL liability account and exposes the releases recognised in a period.
"""

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportDeferredRevenueLine(models.Model):
    _name = "report.deferred.revenue.line"
    _description = "Deferred revenue schedule line"
    _order = "sequence, id"

    register_id = fields.Many2one("report.deferred.revenue", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    period_start = fields.Date(required=True)
    period_end = fields.Date(required=True)
    release_date = fields.Date(required=True, string="Release date")
    amount = fields.Monetary(currency_field="currency_id")
    is_final = fields.Boolean(string="Final period")
    source_document_id = fields.Char(required=True, string="Source document ID")
    currency_id = fields.Many2one(
        "res.currency", related="register_id.currency_id", readonly=True, string="Currency"
    )


class ReportDeferredRevenue(models.Model):
    _name = "report.deferred.revenue"
    _inherit = ["report.register.mixin"]
    _description = "Deferred revenue register"
    _order = "date_from asc, id desc"

    currency_id = fields.Many2one("res.currency", compute="_compute_currency", store=False, string="Currency")
    revenue_account_id = fields.Many2one("account.account", required=True, string="Revenue account")
    total_amount = fields.Monetary(currency_field="currency_id", string="Contract amount")
    months = fields.Integer(compute="_compute_schedule", store=True, string="Months")
    monthly_release = fields.Monetary(
        currency_field="currency_id", compute="_compute_schedule", store=True, string="Monthly release"
    )
    line_ids = fields.One2many("report.deferred.revenue.line", "register_id", string="Schedule lines")
    register_balance = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Register balance"
    )
    gl_balance = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="GL balance"
    )
    tie_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Difference"
    )
    tie_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")], compute="_compute_tie", store=False, string="Tie"
    )

    @api.depends("company_id")
    def _compute_currency(self):
        for record in self:
            record.currency_id = record.company_id.currency_id

    @api.depends("total_amount", "date_from", "date_to")
    def _compute_schedule(self):
        for record in self:
            periods = record._periods()
            count = len(periods)
            record.months = count
            record.monthly_release = float(quantize(Decimal(str(record.total_amount)) / count)) if count else 0.0

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for record in self:
            if record.date_from and record.date_to and record.date_from > record.date_to:
                raise ValidationError("The performance period start must not be later than its end.")

    @api.constrains("gl_account_id", "revenue_account_id")
    def _check_accounts(self):
        for record in self:
            if record.gl_account_id and not record.gl_account_id.account_type.startswith("liability_"):
                raise ValidationError("A deferred revenue register's GL account must be a liability account.")
            if record.revenue_account_id and record.revenue_account_id.account_type not in (
                "income",
                "income_other",
            ):
                raise ValidationError("A deferred revenue register's release account must be an income account.")

    def _periods(self):
        """Monthly periods covering date_from..date_to, clipped to the performance dates (mid-month starts keep a partial first period)."""
        self.ensure_one()
        result = []
        if not (self.date_from and self.date_to):
            return result
        year, month = self.date_from.year, self.date_from.month
        while date(year, month, 1) <= self.date_to:
            period_start = date(year, month, 1)
            period_end = date(year, month, calendar.monthrange(year, month)[1])
            if period_start < self.date_from:
                period_start = self.date_from
            if period_end > self.date_to:
                period_end = self.date_to
            if period_start <= period_end:
                result.append((period_start, period_end))
            month += 1
            if month > 12:
                month = 1
                year += 1
        return result

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records:
            record.action_generate()
        return records

    def action_generate(self):
        """Build the monthly release lines; the final line receives the contract-end residue."""
        for record in self:
            record.line_ids.unlink()
            periods = record._periods()
            if not periods:
                continue
            count = len(periods)
            total = quantize(record.total_amount)
            monthly = quantize(total / count)
            remaining = total
            reference = record._source_reference()
            commands = []
            for index, (period_start, period_end) in enumerate(periods):
                is_final = index == count - 1
                amount = remaining if is_final else monthly
                remaining = remaining - amount
                if period_end.month == 12:
                    release_date = date(period_end.year + 1, 1, 1)
                else:
                    release_date = date(period_end.year, period_end.month + 1, 1)
                commands.append(
                    (
                        0,
                        0,
                        {
                            "sequence": (index + 1) * 10,
                            "period_start": period_start,
                            "period_end": period_end,
                            "release_date": release_date,
                            "amount": float(amount),
                            "is_final": is_final,
                            "source_document_id": reference,
                        },
                    )
                )
            record.write({"line_ids": commands})
        return True

    def get_release_total(self, date_from, date_to):
        """Sum of release amounts whose release date falls inside the given period, bounds inclusive."""
        self.ensure_one()
        total = Decimal("0")
        for line in self.line_ids:
            if date_from <= line.release_date <= date_to:
                total += Decimal(str(line.amount))
        return quantize(total)

    def _released_amount(self):
        self.ensure_one()
        released = Decimal("0")
        for line in self.line_ids:
            if line.release_date <= self.as_of_date:
                released += Decimal(str(line.amount))
        return quantize(released)

    def _gl_account_balance(self):
        self.ensure_one()
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.balance), 0)
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            JOIN account_move am ON am.id = aml.move_id
            WHERE aml.company_id = %s
              AND aml.account_id = %s
              AND am.state = 'posted'
              AND aml.date <= %s
              AND aa.account_type <> 'off_balance'
            """,
            (self.company_id.id, self.gl_account_id.id, self.as_of_date),
        )
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    @api.depends(
        "total_amount",
        "as_of_date",
        "gl_account_id",
        "company_id",
        "line_ids.amount",
        "line_ids.release_date",
    )
    def _compute_tie(self):
        for record in self:
            released = record._released_amount()
            register_balance = quantize(Decimal(str(record.total_amount)) - released)
            raw_gl = record._gl_account_balance()
            # contract liability is a credit balance: present it as a positive liability
            gl_balance = -raw_gl
            difference = quantize(gl_balance - register_balance)
            record.register_balance = float(register_balance)
            record.gl_balance = float(gl_balance)
            record.tie_difference = float(difference)
            record.tie_state = "pass" if difference == 0 else "fail"
