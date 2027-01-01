# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Loan and interest register: principal, rate, repayment schedule and interest accrual.

Built on the shared register base. The schedule spreads the principal over monthly periods, accrues interest
on the opening principal of each period at the annual rate, and dates each instalment on the first day of
the month after its period. Computed ties compare the schedule with the ledger: closing principal against
the loan liability GL balance, accrued interest against the interest expense posted for the period, and
the principal repaid against the liability movement. The register never writes to the ledger.
"""

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportLoanScheduleLine(models.Model):
    _name = "report.loan.schedule.line"
    _description = "Loan repayment schedule line"
    _order = "sequence, id"

    loan_id = fields.Many2one("report.loan", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    period_start = fields.Date(required=True)
    period_end = fields.Date(required=True)
    payment_date = fields.Date(required=True, string="Payment date")
    opening_principal = fields.Monetary(currency_field="currency_id")
    principal_amount = fields.Monetary(currency_field="currency_id", string="Principal")
    closing_principal = fields.Monetary(currency_field="currency_id")
    interest_amount = fields.Monetary(currency_field="currency_id", string="Interest")
    is_final = fields.Boolean(string="Final period")
    source_document_id = fields.Char(required=True, string="Source document ID")
    currency_id = fields.Many2one(
        "res.currency", related="loan_id.currency_id", readonly=True, string="Currency"
    )


class ReportLoan(models.Model):
    _name = "report.loan"
    _inherit = ["report.register.mixin"]
    _description = "Loan and interest register"
    _order = "date_to asc, id desc"

    currency_id = fields.Many2one("res.currency", compute="_compute_currency", store=False, string="Currency")
    principal = fields.Monetary(currency_field="currency_id", string="Principal", required=True)
    interest_rate = fields.Float(
        digits=(6, 3), string="Annual interest rate (%)", help="Nominal annual rate in percent."
    )
    interest_account_id = fields.Many2one("account.account", required=True, string="Interest expense account")
    months = fields.Integer(compute="_compute_schedule", store=True, string="Months")
    monthly_principal = fields.Monetary(
        currency_field="currency_id", compute="_compute_schedule", store=True, string="Monthly principal"
    )
    line_ids = fields.One2many("report.loan.schedule.line", "loan_id", string="Repayment schedule")
    closing_balance = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Closing principal"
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
    interest_accrued = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Interest accrued per schedule"
    )
    interest_posted = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Interest expense posted"
    )
    interest_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Interest difference"
    )
    principal_repaid = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Principal repaid per schedule"
    )
    liability_movement = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Liability debit movement"
    )
    principal_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_tie", store=False, string="Principal difference"
    )

    @api.depends("company_id")
    def _compute_currency(self):
        for record in self:
            record.currency_id = record.company_id.currency_id

    @api.depends("principal", "date_from", "date_to")
    def _compute_schedule(self):
        for record in self:
            periods = record._periods()
            count = len(periods)
            record.months = count
            record.monthly_principal = (
                float(quantize(Decimal(str(record.principal)) / count)) if count else 0.0
            )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for record in self:
            if record.date_from and record.date_to and record.date_from > record.date_to:
                raise ValidationError("The loan start date must not be later than its end date.")

    @api.constrains("gl_account_id", "interest_account_id")
    def _check_accounts(self):
        for record in self:
            if record.gl_account_id and not record.gl_account_id.account_type.startswith("liability_"):
                raise ValidationError("A loan register's GL account must be a liability account.")
            if record.interest_account_id and not record.interest_account_id.account_type.startswith("expense"):
                raise ValidationError("A loan register's interest account must be an expense account.")
            if record.interest_rate < 0:
                raise ValidationError("The interest rate cannot be negative.")

    def _periods(self):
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
        """Build the repayment schedule; the final instalment closes the outstanding principal."""
        for record in self:
            record.line_ids.unlink()
            periods = record._periods()
            if not periods:
                continue
            count = len(periods)
            total = quantize(record.principal)
            monthly = quantize(total / count)
            outstanding = total
            rate = Decimal(str(record.interest_rate or 0.0))
            reference = record._source_reference()
            commands = []
            for index, (period_start, period_end) in enumerate(periods):
                is_final = index == count - 1
                opening = outstanding
                principal_amount = outstanding if is_final else min(monthly, outstanding)
                closing = opening - principal_amount
                interest = quantize(opening * rate / Decimal("100") / Decimal("12"))
                outstanding = closing
                if period_end.month == 12:
                    payment_date = date(period_end.year + 1, 1, 1)
                else:
                    payment_date = date(period_end.year, period_end.month + 1, 1)
                commands.append(
                    (
                        0,
                        0,
                        {
                            "sequence": (index + 1) * 10,
                            "period_start": period_start,
                            "period_end": period_end,
                            "payment_date": payment_date,
                            "opening_principal": float(opening),
                            "principal_amount": float(principal_amount),
                            "closing_principal": float(closing),
                            "interest_amount": float(interest),
                            "is_final": is_final,
                            "source_document_id": reference,
                        },
                    )
                )
            record.write({"line_ids": commands})
        return True

    def _schedule_principal_repaid(self):
        self.ensure_one()
        total = Decimal("0")
        for line in self.line_ids:
            if line.payment_date <= self.as_of_date:
                total += Decimal(str(line.principal_amount))
        return quantize(total)

    def _schedule_interest_accrued(self):
        self.ensure_one()
        total = Decimal("0")
        for line in self.line_ids:
            if line.payment_date <= self.as_of_date:
                total += Decimal(str(line.interest_amount))
        return quantize(total)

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

    def _period_ledger_totals(self):
        """Interest expense movement (debit positive) and liability debit movement inside the period to as_of."""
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
              AND aml.date BETWEEN %s AND %s
              AND aa.account_type <> 'off_balance'
            """,
            (self.company_id.id, self.interest_account_id.id, self.date_from, self.as_of_date),
        )
        interest_row = self.env.cr.fetchone()
        interest_posted = quantize(interest_row[0] if interest_row else 0)
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.debit), 0)
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            WHERE aml.company_id = %s
              AND aml.account_id = %s
              AND am.state = 'posted'
              AND aml.date BETWEEN %s AND %s
            """,
            (self.company_id.id, self.gl_account_id.id, self.date_from, self.as_of_date),
        )
        liability_row = self.env.cr.fetchone()
        liability_movement = quantize(liability_row[0] if liability_row else 0)
        return interest_posted, liability_movement

    @api.depends(
        "principal",
        "interest_rate",
        "as_of_date",
        "gl_account_id",
        "interest_account_id",
        "company_id",
        "date_from",
        "line_ids.principal_amount",
        "line_ids.interest_amount",
        "line_ids.payment_date",
    )
    def _compute_tie(self):
        for record in self:
            repaid = record._schedule_principal_repaid()
            closing_balance = quantize(Decimal(str(record.principal)) - repaid)
            raw_gl = record._gl_account_balance()
            gl_balance = -raw_gl
            difference = quantize(gl_balance - closing_balance)
            interest_posted, liability_movement = record._period_ledger_totals()
            interest_accrued = record._schedule_interest_accrued()
            record.closing_balance = float(closing_balance)
            record.gl_balance = float(gl_balance)
            record.tie_difference = float(difference)
            record.tie_state = "pass" if difference == 0 else "fail"
            record.principal_repaid = float(repaid)
            record.liability_movement = float(liability_movement)
            record.principal_difference = float(quantize(liability_movement - repaid))
            record.interest_accrued = float(interest_accrued)
            record.interest_posted = float(interest_posted)
            record.interest_difference = float(quantize(interest_posted - interest_accrued))
