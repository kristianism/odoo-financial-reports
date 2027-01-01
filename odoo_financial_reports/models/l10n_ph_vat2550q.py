# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""PH BIR Form 2550Q quarterly VAT return worksheet, PDF and ledger/SLSP ties."""

import base64
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from odoo import fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")
VAT_CLASSES = ("taxable", "zero_rated", "exempt", "out_of_scope")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class L10nPhExportVat2550qLine(models.TransientModel):
    _name = "l10n_ph.export.vat2550q.line"
    _description = "2550Q worksheet line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("l10n_ph.export.vat2550q", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    line_code = fields.Char(string="Line")
    label = fields.Char(string="Description")
    amount = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", related="wizard_id.currency_id", readonly=True)


class L10nPhExportVat2550q(models.TransientModel):
    _name = "l10n_ph.export.vat2550q"
    _description = "PH BIR Form 2550Q quarterly VAT return"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    vat_payable_account_id = fields.Many2one("account.account", required=True, string="VAT payable account")
    carry_forward_input_vat = fields.Monetary(currency_field="currency_id", default=0.0, string="Carry-forward input VAT")
    line_ids = fields.One2many("l10n_ph.export.vat2550q.line", "wizard_id", string="Worksheet")
    output_vat = fields.Monetary(readonly=True)
    input_vat = fields.Monetary(readonly=True)
    total_available_input = fields.Monetary(readonly=True)
    net_vat_payable = fields.Monetary(readonly=True)
    vat_payable_movement = fields.Monetary(readonly=True)
    difference = fields.Monetary(readonly=True)
    tie_summary = fields.Text(readonly=True)
    pdf_file = fields.Binary(readonly=True)
    pdf_filename = fields.Char(readonly=True)

    def _tax_class(self, tax):
        classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
        return classification.vat_classification if classification else False

    def _build_worksheet(self, company):
        self.ensure_one()
        self.env["l10n_ph.taxpayer.profile"].assert_export_ready(company)
        sales_base = defaultdict(Decimal)
        purchase_base = defaultdict(Decimal)
        output_vat_detail = Decimal("0")
        input_vat_detail = Decimal("0")
        for move_type, target, is_sale in (
            (("out_invoice", "out_refund"), sales_base, True),
            (("in_invoice", "in_refund"), purchase_base, False),
        ):
            moves = self.env["account.move"].search(
                [
                    ("company_id", "=", company.id),
                    ("state", "=", "posted"),
                    ("move_type", "in", move_type),
                    ("date", ">=", self.date_from),
                    ("date", "<=", self.date_to),
                ]
            )
            for move in moves:
                aggregated = move._prepare_invoice_aggregated_taxes()
                for tax_details_line in aggregated["tax_details_per_record"].values():
                    for tax, tax_detail in tax_details_line["tax_details"].items():
                        vat_class = self._tax_class(tax)
                        if not vat_class:
                            raise UserError(
                                "2550Q export blocked (VAT-001): tax '{}' on {} has no VAT classification.".format(
                                    tax.name, move.name
                                )
                            )
                        if vat_class == "withholding":
                            continue
                        if vat_class not in VAT_CLASSES:
                            raise UserError(
                                "2550Q export blocked (VAT-001): tax '{}' on {} has classification '{}'; expected VATable, zero-rated, exempt or out of scope.".format(
                                    tax.name, move.name, vat_class
                                )
                            )
                        base = quantize(tax_detail["base_amount"])
                        tax_amount = quantize(abs(tax_detail["tax_amount"]))
                        target[vat_class] += base
                        if vat_class == "taxable":
                            if is_sale:
                                output_vat_detail += tax_amount
                            else:
                                input_vat_detail += tax_amount
        ledger_output = Decimal("0")
        ledger_input = Decimal("0")
        tax_lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("move_id.move_type", "in", ("out_invoice", "out_refund", "in_invoice", "in_refund")),
                ("tax_line_id", "!=", False),
            ]
        )
        for line in tax_lines:
            vat_class = self._tax_class(line.tax_line_id)
            if not vat_class:
                raise UserError(
                    "2550Q export blocked (VAT-001): tax '{}' on {} has no VAT classification.".format(
                        line.tax_line_id.name, line.move_id.name
                    )
                )
            if vat_class == "taxable":
                if line.move_id.move_type in ("out_invoice", "out_refund"):
                    ledger_output += quantize(abs(line.balance))
                else:
                    ledger_input += quantize(abs(line.balance))
        if output_vat_detail != ledger_output:
            raise UserError(
                "2550Q control tie failed: output VAT {} versus sales tax lines {}, difference {}.".format(
                    output_vat_detail, ledger_output, output_vat_detail - ledger_output
                )
            )
        if input_vat_detail != ledger_input:
            raise UserError(
                "2550Q control tie failed: input VAT {} versus purchase tax lines {}, difference {}.".format(
                    input_vat_detail, ledger_input, input_vat_detail - ledger_input
                )
            )
        # Tie output VAT to the SLSP sales list for the same quarter.
        slsp = self.env["l10n_ph.export.slsp.sales"].create(
            {"company_id": company.id, "date_from": self.date_from, "date_to": self.date_to}
        )
        slsp_rows = slsp._build_dataset(company)
        slsp_vat = sum((quantize(row["vat_amount"]) for row in slsp_rows), Decimal("0"))
        if abs(slsp_vat - output_vat_detail) > Decimal("0.01"):
            raise UserError(
                "2550Q tie to SLSP sales failed: SLSP output VAT {} versus 2550Q output VAT {}, difference {}.".format(
                    slsp_vat, output_vat_detail, slsp_vat - output_vat_detail
                )
            )
        available_input = input_vat_detail + quantize(self.carry_forward_input_vat)
        net_vat = output_vat_detail - available_input
        payable_lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("account_id", "=", self.vat_payable_account_id.id),
            ]
        )
        movement = sum((-quantize(line.balance) for line in payable_lines), Decimal("0"))
        difference = net_vat - movement
        if difference != 0:
            raise UserError(
                "2550Q control tie failed: output VAT {} minus input VAT {} minus carry-forward {} = net payable {} versus VAT payable account {} movement {}, difference {}.".format(
                    output_vat_detail,
                    input_vat_detail,
                    self.carry_forward_input_vat,
                    net_vat,
                    self.vat_payable_account_id.code,
                    movement,
                    difference,
                )
            )
        lines = [
            ("1", "VATable sales / receipts", sales_base["taxable"]),
            ("2", "Zero-rated sales / receipts", sales_base["zero_rated"]),
            ("3", "Exempt sales / receipts", sales_base["exempt"]),
            ("4", "Sales subject to 0% / out of scope", sales_base["out_of_scope"]),
            ("5", "Output VAT on VATable sales", output_vat_detail),
            ("6", "VATable purchases", purchase_base["taxable"]),
            ("7", "Zero-rated purchases", purchase_base["zero_rated"]),
            ("8", "Exempt purchases", purchase_base["exempt"]),
            ("9", "Purchases at 0% / out of scope", purchase_base["out_of_scope"]),
            ("10", "Input VAT on domestic purchases", input_vat_detail),
            ("11", "Less: carry-forward input VAT from previous quarter", quantize(self.carry_forward_input_vat)),
            ("12", "Total available input VAT", available_input),
            ("13", "Net VAT payable", net_vat),
            ("14", "VAT payable account movement", movement),
            ("15", "Difference", difference),
        ]
        for sequence, (code, label, amount) in enumerate(lines, start=1):
            self.env["l10n_ph.export.vat2550q.line"].create(
                {
                    "wizard_id": self.id,
                    "sequence": sequence * 10,
                    "line_code": code,
                    "label": label,
                    "amount": float(quantize(amount)),
                }
            )
        self.write(
            {
                "output_vat": float(output_vat_detail),
                "input_vat": float(input_vat_detail),
                "total_available_input": float(available_input),
                "net_vat_payable": float(net_vat),
                "vat_payable_movement": float(movement),
                "difference": float(difference),
                "tie_summary": "Output VAT {} minus input VAT {} minus carry-forward {} = net payable {} equals VAT payable account movement {}; SLSP output VAT {}.".format(
                    output_vat_detail,
                    input_vat_detail,
                    quantize(self.carry_forward_input_vat),
                    net_vat,
                    movement,
                    slsp_vat,
                ),
            }
        )
        return lines

    def _render_pdf(self, company):
        from .report_statements_pack import build_pdf  # noqa: PLC0415

        profile = self.env["l10n_ph.taxpayer.profile"].assert_export_ready(company)
        pdf_lines = [
            "BIR FORM NO. 2550Q",
            "QUARTERLY VALUE-ADDED TAX RETURN",
            "Taxpayer: {}  TIN: {}  Branch: {}".format(
                profile.registered_name or "", profile.tin or "", profile.branch_code or ""
            ),
            "Period: {} to {}".format(self.date_from, self.date_to),
            "",
            "Line | Description | Amount",
        ]
        for line in self.line_ids.sorted(key=lambda row: (row.sequence, row.id)):
            pdf_lines.append("{} | {} | {:.2f}".format(line.line_code or "", line.label or "", line.amount or 0.0))
        pdf_lines.append("")
        pdf_lines.append(self.tie_summary or "")
        return build_pdf(pdf_lines)

    def action_generate_2550q(self):
        for wizard in self:
            if wizard.line_ids:
                wizard.line_ids.unlink()
            wizard._build_worksheet(wizard.company_id)
            pdf_bytes = wizard._render_pdf(wizard.company_id)
            base = "2550q_{}_{}_{}".format(wizard.company_id.id, wizard.date_from, wizard.date_to)
            wizard.write(
                {
                    "pdf_file": base64.b64encode(pdf_bytes),
                    "pdf_filename": base + ".pdf",
                }
            )
        return True
