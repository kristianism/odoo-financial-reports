# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""PH withholding tax schedule by ATC feeding both 0619-E (monthly) and 1601-EQ (quarterly)."""

import json
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from odoo import fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class L10nPhWhtScheduleLine(models.TransientModel):
    _name = "l10n_ph.wht.schedule.line"
    _description = "Withholding schedule line per ATC"
    _order = "sequence, id"

    wizard_id = fields.Many2one("l10n_ph.export.wht.schedule", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    atc_code = fields.Char(required=True, string="ATC")
    withholding_amount = fields.Monetary(currency_field="currency_id", string="Tax withheld")
    payable_account_id = fields.Many2one("account.account", string="Withholding payable account")
    payable_movement = fields.Monetary(currency_field="currency_id", string="Payable movement")
    difference = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", related="wizard_id.currency_id", readonly=True)


class L10nPhExportWhtSchedule(models.TransientModel):
    _name = "l10n_ph.export.wht.schedule"
    _description = "PH withholding schedule (0619-E monthly / 1601-EQ quarterly)"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    date_from = fields.Date(required=True, string="Period start")
    date_to = fields.Date(required=True, string="Period end")
    period_type = fields.Selection(
        selection=[("month", "0619-E Monthly"), ("quarter", "1601-EQ Quarterly")],
        default="month",
        required=True,
        string="View",
    )
    line_ids = fields.One2many("l10n_ph.wht.schedule.line", "wizard_id", string="By ATC")
    total_withheld = fields.Monetary(readonly=True, string="Total tax withheld")
    total_movement = fields.Monetary(readonly=True, string="Total payable movement")
    tie_summary = fields.Text(readonly=True)
    dataset_json = fields.Text(readonly=True)

    def _tax_atc(self, tax):
        classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
        atc = getattr(tax, "l10n_ph_atc", False) or (classification.atc_code if classification else False)
        is_withholding = bool(getattr(tax, "l10n_ph_atc", False)) or bool(
            classification and classification.vat_classification == "withholding"
        )
        account = classification.withholding_account_id if classification else False
        if not account:
            lines = tax.invoice_repartition_line_ids.filtered(
                lambda line: line.repartition_type == "tax" and line.account_id
            )
            account = lines[:1].account_id
        return atc, is_withholding, account

    def _build_dataset(self, company):
        self.ensure_one()
        self.env["l10n_ph.taxpayer.profile"].assert_export_ready(company)
        tax_lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("tax_line_id", "!=", False),
            ]
        )
        by_atc = defaultdict(Decimal)
        by_atc_accounts = defaultdict(set)
        taxes = self.env["account.tax"]
        for line in tax_lines:
            atc, is_withholding, account = self._tax_atc(line.tax_line_id)
            if not is_withholding:
                continue
            if not atc:
                raise UserError(
                    "Withholding schedule export blocked (ATC-001): withholding tax '{}' on {} has no ATC.".format(
                        line.tax_line_id.name, line.move_id.name
                    )
                )
            taxes |= line.tax_line_id
            by_atc[atc] += quantize(abs(line.balance))
            if account:
                by_atc_accounts[atc].add(account.id)
        if not by_atc:
            raise UserError("Withholding schedule export blocked: no withholding tax lines in the period.")
        rows = []
        total_withheld = Decimal("0")
        total_movement = Decimal("0")
        for atc in sorted(by_atc):
            amount = quantize(by_atc[atc])
            account_ids = sorted(by_atc_accounts.get(atc, set()))
            movement = Decimal("0")
            for account_id in account_ids:
                account_lines = self.env["account.move.line"].search(
                    [
                        ("company_id", "=", company.id),
                        ("parent_state", "=", "posted"),
                        ("date", ">=", self.date_from),
                        ("date", "<=", self.date_to),
                        ("account_id", "=", account_id),
                    ]
                )
                movement += sum((-quantize(line.balance) for line in account_lines), Decimal("0"))
            difference = amount - movement
            if difference != 0:
                account_label = ", ".join(
                    self.env["account.account"].browse(account_ids).mapped("code")
                )
                raise UserError(
                    "Withholding schedule tie failed for ATC {}: withheld {} versus payable account {} movement {}, difference {}.".format(
                        atc, amount, account_label or "(unmapped)", movement, difference
                    )
                )
            rows.append(
                {
                    "atc_code": atc,
                    "withholding_amount": float(amount),
                    "payable_account_codes": self.env["account.account"].browse(account_ids).mapped("code"),
                    "payable_movement": float(movement),
                    "difference": float(difference),
                }
            )
            total_withheld += amount
            total_movement += movement
        self.write(
            {
                "total_withheld": float(total_withheld),
                "total_movement": float(total_movement),
                "dataset_json": json.dumps(rows, sort_keys=True),
                "tie_summary": "Schedule total {} equals withholding payable movement {} by ATC for {} to {} ({}).".format(
                    total_withheld,
                    total_movement,
                    self.date_from,
                    self.date_to,
                    "0619-E Monthly" if self.period_type == "month" else "1601-EQ Quarterly",
                ),
            }
        )
        return rows

    def _write_lines(self):
        rows = self._build_dataset(self.company_id)
        self.line_ids.unlink()
        for index, row in enumerate(rows, start=1):
            account = self.env["account.account"].search(
                [("company_ids", "in", self.company_id.id), ("code", "=", row["payable_account_codes"][0])],
                limit=1,
            ) if row["payable_account_codes"] else self.env["account.account"]
            self.env["l10n_ph.wht.schedule.line"].create(
                {
                    "wizard_id": self.id,
                    "sequence": index * 10,
                    "atc_code": row["atc_code"],
                    "withholding_amount": row["withholding_amount"],
                    "payable_account_id": account.id if account else False,
                    "payable_movement": row["payable_movement"],
                    "difference": row["difference"],
                }
            )
        return True

    def action_generate(self):
        for wizard in self:
            wizard._write_lines()
        return True

    def action_generate_0619e(self):
        """Monthly remittance view reads the shared schedule dataset."""
        for wizard in self:
            wizard.period_type = "month"
            wizard._write_lines()
        return True

    def action_generate_1601eq(self):
        """Quarterly return view reads the shared schedule dataset."""
        for wizard in self:
            wizard.period_type = "quarter"
            wizard._write_lines()
        return True
