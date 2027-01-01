# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Book-to-tax reconciliation, NOLCO register and the indicative tax provision.

The reconciliation prints the annual computation step by step: accounting profit + permanent differences
- NOLCO used = taxable income, then an indicative provision at the rate entered by the accountant. The
module does not conclude a tax position. The NOLCO register keeps loss year, original amount, usages,
remaining amount and expiry year, and the schedule flags losses that expire within the fiscal year. Tax
lines whose tax has no classification surface as reconciliation exceptions, never as a zero.
"""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportNolcoRegister(models.Model):
    _name = "report.nolco.register"
    _description = "NOLCO register"
    _order = "loss_year, id"

    name = fields.Char(compute="_compute_name", store=True, string="Reference")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    currency_id = fields.Many2one("res.currency", compute="_compute_currency", store=False)
    loss_year = fields.Integer(required=True, string="Loss year")
    original_amount = fields.Monetary(currency_field="currency_id", required=True, string="Original NOLCO")
    carryforward_years = fields.Integer(
        default=3, required=True, string="Carry-forward years", help="Statutory carry-forward period entered by the accountant."
    )
    expiry_year = fields.Integer(compute="_compute_expiry", store=True, string="Expiry year")
    usage_ids = fields.One2many("report.nolco.usage", "nolco_id", string="Usages")
    used_amount = fields.Monetary(currency_field="currency_id", compute="_compute_used", store=False)
    remaining_amount = fields.Monetary(currency_field="currency_id", compute="_compute_used", store=False)
    active = fields.Boolean(default=True)

    @api.depends("company_id")
    def _compute_currency(self):
        for register in self:
            register.currency_id = register.company_id.currency_id

    @api.depends("loss_year")
    def _compute_name(self):
        for register in self:
            register.name = f"NOLCO {register.loss_year}" if register.loss_year else "NOLCO"

    @api.depends("loss_year", "carryforward_years")
    def _compute_expiry(self):
        for register in self:
            register.expiry_year = (register.loss_year or 0) + (register.carryforward_years or 0)

    @api.depends("original_amount", "usage_ids.amount")
    def _compute_used(self):
        for register in self:
            used = Decimal("0")
            for usage in register.usage_ids:
                used += quantize(usage.amount)
            register.used_amount = float(quantize(used))
            register.remaining_amount = float(quantize(quantize(register.original_amount) - used))


class ReportNolcoUsage(models.Model):
    _name = "report.nolco.usage"
    _description = "NOLCO usage"
    _order = "usage_year, id"

    nolco_id = fields.Many2one("report.nolco.register", required=True, ondelete="cascade", index=True)
    usage_year = fields.Integer(required=True, string="Used in year")
    amount = fields.Monetary(currency_field="currency_id", required=True)
    note = fields.Char()
    currency_id = fields.Many2one(
        "res.currency", related="nolco_id.currency_id", readonly=True, string="Currency"
    )


class ReportPermanentDifferenceLine(models.TransientModel):
    _name = "report.permanent.difference.line"
    _description = "Permanent difference line"

    wizard_id = fields.Many2one("report.book.tax.wizard", required=True, ondelete="cascade", index=True)
    name = fields.Char(required=True, string="Permanent difference")
    amount = fields.Monetary(currency_field="currency_id", string="Amount (added to profit)")
    note = fields.Char()
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportNolcoScheduleLine(models.TransientModel):
    _name = "report.nolco.schedule.line"
    _description = "NOLCO schedule line"
    _order = "loss_year, id"

    wizard_id = fields.Many2one("report.book.tax.wizard", required=True, ondelete="cascade", index=True)
    nolco_id = fields.Many2one("report.nolco.register", string="NOLCO")
    loss_year = fields.Integer(string="Loss year")
    original_amount = fields.Monetary(currency_field="currency_id", string="Original")
    used_in_year = fields.Monetary(currency_field="currency_id", string="Used this year")
    remaining_amount = fields.Monetary(currency_field="currency_id", string="Remaining")
    expiry_year = fields.Integer(string="Expiry year")
    expiry_flag = fields.Selection(
        selection=[("expired", "Expired"), ("expiring", "Expires this year"), ("ok", "Open")],
        string="Expiry",
    )
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportTaxExceptionLine(models.TransientModel):
    _name = "report.tax.exception.line"
    _description = "Unresolved tax classification exception"
    _order = "date, id"

    wizard_id = fields.Many2one("report.book.tax.wizard", required=True, ondelete="cascade", index=True)
    move_line_id = fields.Many2one("account.move.line", string="Tax line")
    move_name = fields.Char(string="Document")
    tax_id = fields.Many2one("account.tax", string="Tax")
    date = fields.Date()
    amount = fields.Monetary(currency_field="currency_id")
    reason = fields.Char()
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportBookTaxWizard(models.TransientModel):
    _name = "report.book.tax.wizard"
    _inherit = ["report.financial.options.mixin"]
    _description = "Book-to-tax reconciliation and indicative provision"

    permanent_line_ids = fields.One2many(
        "report.permanent.difference.line", "wizard_id", string="Permanent differences"
    )
    nolco_line_ids = fields.One2many("report.nolco.schedule.line", "wizard_id", string="NOLCO schedule")
    tax_exception_line_ids = fields.One2many(
        "report.tax.exception.line", "wizard_id", string="Tax classification exceptions"
    )
    tax_rate = fields.Float(string="Indicative tax rate (%)", digits=(5, 2), default=0.0)
    accounting_profit = fields.Monetary(currency_field="currency_id", compute="_compute_profit", store=False)
    permanent_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_profit", store=False, string="Permanent differences"
    )
    nolco_used = fields.Monetary(currency_field="currency_id", compute="_compute_profit", store=False)
    taxable_income = fields.Monetary(currency_field="currency_id", compute="_compute_profit", store=False)
    tax_provision = fields.Monetary(
        currency_field="currency_id", compute="_compute_profit", store=False, string="Indicative provision"
    )
    reconciliation_text = fields.Text(compute="_compute_profit", store=False, string="Computation")
    nolco_expiring_count = fields.Integer(compute="_compute_counts", store=False)
    nolco_expired_count = fields.Integer(compute="_compute_counts", store=False)
    tax_exception_count = fields.Integer(compute="_compute_counts", store=False)
    unclassified_tax_amount = fields.Monetary(
        currency_field="currency_id", compute="_compute_counts", store=False
    )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from > wizard.date_to:
                raise ValidationError("The period start must not be later than the period end.")

    def action_generate(self):
        """Build the NOLCO schedule and the unresolved tax classification exceptions; no ledger write."""
        for wizard in self:
            wizard.nolco_line_ids.unlink()
            wizard.tax_exception_line_ids.unlink()
            fiscal_year = wizard.date_to.year if wizard.date_to else 0
            registers = self.env["report.nolco.register"].search(
                [("company_id", "=", wizard.company_id.id)], order="loss_year, id"
            )
            nolco_commands = []
            for register in registers:
                used_in_year = Decimal("0")
                for usage in register.usage_ids:
                    if usage.usage_year == fiscal_year:
                        used_in_year += quantize(usage.amount)
                expiry_year = (register.loss_year or 0) + (register.carryforward_years or 0)
                if expiry_year < fiscal_year:
                    flag = "expired"
                elif expiry_year == fiscal_year:
                    flag = "expiring"
                else:
                    flag = "ok"
                nolco_commands.append(
                    (
                        0,
                        0,
                        {
                            "nolco_id": register.id,
                            "loss_year": register.loss_year,
                            "original_amount": float(quantize(register.original_amount)),
                            "used_in_year": float(quantize(used_in_year)),
                            "remaining_amount": float(quantize(register.remaining_amount)),
                            "expiry_year": expiry_year,
                            "expiry_flag": flag,
                        },
                    )
                )
            wizard.write({"nolco_line_ids": nolco_commands})
            tax_lines = self.env["account.move.line"].search(
                [
                    ("company_id", "=", wizard.company_id.id),
                    ("parent_state", "=", "posted"),
                    ("date", ">=", wizard.date_from),
                    ("date", "<=", wizard.date_to),
                    ("tax_line_id", "!=", False),
                ],
                order="date, id",
            )
            exception_commands = []
            for line in tax_lines:
                classification = self.env["report.tax.classification"].search(
                    [("tax_id", "=", line.tax_line_id.id), ("active", "=", True)], limit=1
                )
                if classification and classification.vat_classification:
                    continue
                exception_commands.append(
                    (
                        0,
                        0,
                        {
                            "move_line_id": line.id,
                            "move_name": line.move_id.name or "",
                            "tax_id": line.tax_line_id.id,
                            "date": line.date,
                            "amount": float(quantize(abs(line.balance))),
                            "reason": "Tax line has no VAT classification",
                        },
                    )
                )
            wizard.write({"tax_exception_line_ids": exception_commands})
        return True

    @api.depends(
        "company_id",
        "date_from",
        "date_to",
        "posted_only",
        "permanent_line_ids.amount",
        "nolco_line_ids.used_in_year",
        "tax_rate",
    )
    def _compute_profit(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.company_id:
                rows = self.env["report.financial.balance"].get_account_balances(wizard)
                revenue = Decimal("0")
                expense = Decimal("0")
                for row in rows:
                    if row["account_type"].startswith("income"):
                        revenue += -Decimal(str(row["movement"]))
                    elif row["account_type"].startswith("expense"):
                        expense += Decimal(str(row["movement"]))
                profit = quantize(revenue - expense)
            else:
                profit = Decimal("0.00")
            permanent = Decimal("0")
            for line in wizard.permanent_line_ids:
                permanent += quantize(line.amount)
            permanent = quantize(permanent)
            nolco_used = Decimal("0")
            for line in wizard.nolco_line_ids:
                nolco_used += quantize(line.used_in_year)
            nolco_used = quantize(nolco_used)
            taxable = quantize(profit + permanent - nolco_used)
            rate = Decimal(str(wizard.tax_rate or 0.0))
            provision = quantize(taxable * rate / Decimal("100"))
            wizard.accounting_profit = float(profit)
            wizard.permanent_total = float(permanent)
            wizard.nolco_used = float(nolco_used)
            wizard.taxable_income = float(taxable)
            wizard.tax_provision = float(provision)
            wizard.reconciliation_text = "\n".join(
                [
                    "1. Accounting profit: %.2f" % profit,
                    "2. Permanent differences: %.2f" % permanent,
                    "3. NOLCO used: %.2f" % nolco_used,
                    "4. Taxable income (1 + 2 - 3): %.2f" % taxable,
                    "5. Indicative provision at %.2f%%: %.2f" % (wizard.tax_rate, provision),
                ]
            )

    @api.depends("nolco_line_ids.expiry_flag", "tax_exception_line_ids.amount")
    def _compute_counts(self):
        for wizard in self:
            wizard.nolco_expiring_count = len(
                wizard.nolco_line_ids.filtered(lambda line: line.expiry_flag == "expiring")
            )
            wizard.nolco_expired_count = len(
                wizard.nolco_line_ids.filtered(lambda line: line.expiry_flag == "expired")
            )
            wizard.tax_exception_count = len(wizard.tax_exception_line_ids)
            amount = Decimal("0")
            for line in wizard.tax_exception_line_ids:
                amount += quantize(line.amount)
            wizard.unclassified_tax_amount = float(quantize(amount))
