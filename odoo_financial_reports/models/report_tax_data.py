# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""VAT and withholding data layer, plus the sales and purchase book extracts.

This module produces the classification and schedule data that the M6 filing cards format and export; it
does not produce BIR forms or DAT layouts. Every tax line is classified exactly once through a tax
classification record; an unclassified tax line is reported as unclassified, never defaulted. Output and
input VAT totals are reconciled to the posted tax lines and cross-checked against the OCA tax balance
report. Withholding is scheduled by ATC and partner and tied to the movements of the withholding payable
accounts. Sales and purchase books extract document, TIN, ATC, tax breakdown and series, and list series
gaps with an explanation field instead of hiding them.
"""

import re
from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")
VAT_CLASSIFICATIONS = [
    ("taxable", "Taxable"),
    ("zero_rated", "Zero-rated"),
    ("exempt", "Exempt"),
    ("out_of_scope", "Out of scope"),
    ("withholding", "Withholding"),
]


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportTaxClassification(models.Model):
    _name = "report.tax.classification"
    _description = "Tax classification for statutory reporting"
    _order = "tax_id"

    tax_id = fields.Many2one("account.tax", required=True, ondelete="cascade", string="Tax")
    vat_classification = fields.Selection(VAT_CLASSIFICATIONS, string="VAT classification")
    atc_code = fields.Char(string="ATC code", help="Withholding ATC code for this tax.")
    withholding_account_id = fields.Many2one("account.account", string="Withholding payable account")
    description = fields.Char()
    active = fields.Boolean(default=True)

    @api.constrains("tax_id")
    def _check_one_classification(self):
        for record in self:
            duplicates = self.search_count([("tax_id", "=", record.tax_id.id), ("id", "!=", record.id)])
            if duplicates:
                raise ValidationError("Each tax carries exactly one classification record.")


class ReportVatLine(models.TransientModel):
    _name = "report.vat.line"
    _description = "VAT classification line"
    _order = "date, id"

    wizard_id = fields.Many2one("report.vat.wizard", required=True, ondelete="cascade", index=True)
    move_line_id = fields.Many2one("account.move.line", string="Posted tax line")
    move_name = fields.Char(string="Document")
    partner_id = fields.Many2one("res.partner", string="Partner")
    date = fields.Date()
    tax_id = fields.Many2one("account.tax", string="Tax")
    tax_name = fields.Char(string="Tax name")
    direction = fields.Selection(
        selection=[("output", "Output"), ("input", "Input"), ("other", "Other")], string="Direction"
    )
    classification = fields.Selection(VAT_CLASSIFICATIONS, string="Classification")
    base_amount = fields.Monetary(currency_field="currency_id")
    tax_amount = fields.Monetary(currency_field="currency_id")
    posted_balance = fields.Monetary(currency_field="currency_id", string="Posted balance")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportWithholdingLine(models.TransientModel):
    _name = "report.withholding.line"
    _description = "Withholding schedule line"
    _order = "atc_code, partner_name, id"

    wizard_id = fields.Many2one("report.vat.wizard", required=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", string="Partner")
    partner_name = fields.Char(string="Partner name")
    atc_code = fields.Char(string="ATC")
    tax_id = fields.Many2one("account.tax", string="Tax")
    withholding_account_id = fields.Many2one("account.account", string="Withholding payable account")
    base_amount = fields.Monetary(currency_field="currency_id")
    withholding_amount = fields.Monetary(currency_field="currency_id", string="Withheld amount")
    payable_movement = fields.Monetary(currency_field="currency_id", string="Payable movement")
    difference = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportVatWizard(models.TransientModel):
    _name = "report.vat.wizard"
    _inherit = ["report.financial.options.mixin"]
    _description = "VAT summary and withholding schedule"

    vat_line_ids = fields.One2many("report.vat.line", "wizard_id", string="VAT tax lines")
    withholding_line_ids = fields.One2many("report.withholding.line", "wizard_id", string="Withholding")
    output_taxable = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    output_zero_rated = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    output_exempt = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    input_taxable = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    input_zero_rated = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    input_exempt = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    output_vat_total = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    input_vat_total = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    oca_output_total = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    oca_input_total = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    output_difference = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    input_difference = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    output_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")], compute="_compute_totals", store=False
    )
    input_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")], compute="_compute_totals", store=False
    )
    unclassified_count = fields.Integer(compute="_compute_totals", store=False)
    withholding_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_withholding", store=False
    )
    withholding_movement = fields.Monetary(
        currency_field="currency_id", compute="_compute_withholding", store=False
    )
    withholding_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_withholding", store=False
    )
    withholding_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")], compute="_compute_withholding", store=False
    )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from > wizard.date_to:
                raise ValidationError("The period start must not be later than the period end.")

    def _classification_for(self, tax):
        record = self.env["report.tax.classification"].search([("tax_id", "=", tax.id), ("active", "=", True)], limit=1)
        return record

    def _oca_balance(self, tax):
        self.ensure_one()
        return tax.with_context(
            from_date=self.date_from,
            to_date=self.date_to,
            company_ids=[self.company_id.id],
            target_move="posted",
        ).balance

    def action_generate(self):
        """Build the VAT lines and withholding schedule from posted tax lines; no ledger write."""
        for wizard in self:
            wizard.vat_line_ids.unlink()
            wizard.withholding_line_ids.unlink()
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
            vat_commands = []
            withholding_groups = {}
            for line in tax_lines:
                tax = line.tax_line_id
                classification = wizard._classification_for(tax)
                vat_class = classification.vat_classification if classification else False
                if tax.type_tax_use == "sale":
                    direction = "output"
                elif tax.type_tax_use == "purchase":
                    direction = "input"
                else:
                    direction = "other"
                signed_amount = -line.balance if direction == "output" else line.balance
                if direction == "other":
                    signed_amount = abs(line.balance)
                vat_commands.append(
                    (
                        0,
                        0,
                        {
                            "move_line_id": line.id,
                            "move_name": line.move_id.name or "",
                            "partner_id": line.partner_id.id,
                            "date": line.date,
                            "tax_id": tax.id,
                            "tax_name": tax.name or "",
                            "direction": direction,
                            "classification": vat_class,
                            "base_amount": float(quantize(getattr(line, "tax_base_amount", 0.0))),
                            "tax_amount": float(quantize(signed_amount)),
                            "posted_balance": float(quantize(line.balance)),
                        },
                    )
                )
                if classification and classification.atc_code:
                    key = (line.partner_id.id, classification.atc_code, tax.id)
                    group = withholding_groups.setdefault(
                        key,
                        {
                            "partner_id": line.partner_id.id,
                            "partner_name": line.partner_id.display_name or "",
                            "atc_code": classification.atc_code,
                            "tax_id": tax.id,
                            "withholding_account_id": classification.withholding_account_id.id,
                            "base": Decimal("0"),
                            "amount": Decimal("0"),
                        },
                    )
                    group["base"] += quantize(getattr(line, "tax_base_amount", 0.0))
                    group["amount"] += quantize(-line.balance)
            wizard.write({"vat_line_ids": vat_commands})
            withholding_commands = []
            for key in sorted(
                withholding_groups, key=lambda k: (withholding_groups[k]["atc_code"], withholding_groups[k]["partner_name"])
            ):
                group = withholding_groups[key]
                movement = wizard._withholding_credit_movement(
                    group["withholding_account_id"], group["partner_id"]
                )
                difference = quantize(group["amount"] - movement)
                withholding_commands.append(
                    (
                        0,
                        0,
                        {
                            "partner_id": group["partner_id"],
                            "partner_name": group["partner_name"],
                            "atc_code": group["atc_code"],
                            "tax_id": group["tax_id"],
                            "withholding_account_id": group["withholding_account_id"] or False,
                            "base_amount": float(quantize(group["base"])),
                            "withholding_amount": float(quantize(group["amount"])),
                            "payable_movement": float(movement),
                            "difference": float(difference),
                        },
                    )
                )
            wizard.write({"withholding_line_ids": withholding_commands})
        return True

    def _withholding_credit_movement(self, account_id, partner_id):
        self.ensure_one()
        if not account_id:
            return Decimal("0.00")
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.credit), 0)
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            WHERE aml.company_id = %s AND aml.account_id = %s AND am.state IN %s
              AND aml.date BETWEEN %s AND %s
              AND (%s = 0 OR aml.partner_id = %s)
            """,
            (
                self.company_id.id,
                account_id,
                states,
                self.date_from,
                self.date_to,
                partner_id or 0,
                partner_id or 0,
            ),
        )
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    @api.depends("vat_line_ids.tax_amount", "vat_line_ids.classification", "vat_line_ids.direction", "vat_line_ids.tax_id")
    def _compute_totals(self):
        for wizard in self:
            totals = {
                ("output", "taxable"): Decimal("0"),
                ("output", "zero_rated"): Decimal("0"),
                ("output", "exempt"): Decimal("0"),
                ("input", "taxable"): Decimal("0"),
                ("input", "zero_rated"): Decimal("0"),
                ("input", "exempt"): Decimal("0"),
            }
            unclassified = 0
            tax_ids = set()
            for line in wizard.vat_line_ids:
                if not line.classification:
                    unclassified += 1
                elif (line.direction, line.classification) in totals:
                    totals[(line.direction, line.classification)] += quantize(line.tax_amount)
                if line.tax_id:
                    tax_ids.add(line.tax_id.id)
            wizard.output_taxable = float(totals[("output", "taxable")])
            wizard.output_zero_rated = float(totals[("output", "zero_rated")])
            wizard.output_exempt = float(totals[("output", "exempt")])
            wizard.input_taxable = float(totals[("input", "taxable")])
            wizard.input_zero_rated = float(totals[("input", "zero_rated")])
            wizard.input_exempt = float(totals[("input", "exempt")])
            output_vat = quantize(
                totals[("output", "taxable")] + totals[("output", "zero_rated")] + totals[("output", "exempt")]
            )
            input_vat = quantize(
                totals[("input", "taxable")] + totals[("input", "zero_rated")] + totals[("input", "exempt")]
            )
            oca_output = Decimal("0")
            oca_input = Decimal("0")
            for tax in self.env["account.tax"].browse(sorted(tax_ids)):
                classification = wizard._classification_for(tax) if tax else False
                if classification and classification.vat_classification == "withholding":
                    continue
                oca = wizard._oca_balance(tax)
                if tax.type_tax_use == "sale":
                    oca_output += quantize(oca)
                elif tax.type_tax_use == "purchase":
                    oca_input += quantize(-oca)
            oca_output = quantize(oca_output)
            oca_input = quantize(oca_input)
            wizard.output_vat_total = float(output_vat)
            wizard.input_vat_total = float(input_vat)
            wizard.oca_output_total = float(oca_output)
            wizard.oca_input_total = float(oca_input)
            wizard.output_difference = float(quantize(output_vat - oca_output))
            wizard.input_difference = float(quantize(input_vat - oca_input))
            wizard.output_state = "pass" if wizard.output_difference == 0 else "fail"
            wizard.input_state = "pass" if wizard.input_difference == 0 else "fail"
            wizard.unclassified_count = unclassified

    @api.depends("withholding_line_ids.withholding_amount", "withholding_line_ids.payable_movement")
    def _compute_withholding(self):
        for wizard in self:
            amount = Decimal("0")
            movement = Decimal("0")
            for line in wizard.withholding_line_ids:
                amount += quantize(line.withholding_amount)
                movement += quantize(line.payable_movement)
            wizard.withholding_total = float(quantize(amount))
            wizard.withholding_movement = float(quantize(movement))
            wizard.withholding_difference = float(quantize(amount - movement))
            wizard.withholding_state = "pass" if wizard.withholding_difference == 0 else "fail"


class ReportBookLine(models.TransientModel):
    _name = "report.book.line"
    _description = "Sales or purchase book line"
    _order = "book_type, series_prefix, series_number, id"

    wizard_id = fields.Many2one("report.document.book.wizard", required=True, ondelete="cascade", index=True)
    book_type = fields.Selection(selection=[("sales", "Sales"), ("purchase", "Purchase")], string="Book")
    move_id = fields.Many2one("account.move", string="Document")
    document_name = fields.Char(string="Document")
    partner_id = fields.Many2one("res.partner", string="Partner")
    partner_name = fields.Char(string="Partner name")
    partner_tin = fields.Char(string="TIN")
    date = fields.Date()
    atc_code = fields.Char(string="ATC")
    tax_base = fields.Monetary(currency_field="currency_id", string="Tax base")
    tax_amount = fields.Monetary(currency_field="currency_id", string="Tax amount")
    series_prefix = fields.Char(string="Series")
    series_number = fields.Integer(string="Number")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportSeriesGapLine(models.TransientModel):
    _name = "report.series.gap.line"
    _description = "Document series gap"
    _order = "book_type, series_prefix, missing_number, id"

    wizard_id = fields.Many2one("report.document.book.wizard", required=True, ondelete="cascade", index=True)
    book_type = fields.Selection(selection=[("sales", "Sales"), ("purchase", "Purchase")], string="Book")
    series_prefix = fields.Char(string="Series")
    missing_number = fields.Integer(string="Missing number")
    explanation = fields.Text(string="Explanation")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportDocumentBookWizard(models.TransientModel):
    _name = "report.document.book.wizard"
    _inherit = ["report.financial.options.mixin"]
    _description = "Sales and purchase book extracts"

    book_line_ids = fields.One2many("report.book.line", "wizard_id", string="Documents")
    gap_line_ids = fields.One2many("report.series.gap.line", "wizard_id", string="Series gaps")
    sales_line_count = fields.Integer(compute="_compute_counts", store=False)
    purchase_line_count = fields.Integer(compute="_compute_counts", store=False)
    gap_count = fields.Integer(compute="_compute_counts", store=False)
    unexplained_gap_count = fields.Integer(compute="_compute_counts", store=False)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from > wizard.date_to:
                raise ValidationError("The period start must not be later than the period end.")

    @staticmethod
    def _series(name):
        match = re.match(r"^(.*?)(\d+)$", name or "")
        if not match:
            return name or "", 0
        return match.group(1), int(match.group(2))

    def action_generate(self):
        """Build the sales and purchase book extracts and the series gap list; no BIR layout."""
        for wizard in self:
            wizard.book_line_ids.unlink()
            wizard.gap_line_ids.unlink()
            moves = self.env["account.move"].search(
                [
                    ("company_id", "=", wizard.company_id.id),
                    ("state", "=", "posted"),
                    ("move_type", "in", ("out_invoice", "in_invoice")),
                    ("date", ">=", wizard.date_from),
                    ("date", "<=", wizard.date_to),
                ],
                order="move_type, name, id",
            )
            book_commands = []
            series = {}
            for move in moves:
                book_type = "sales" if move.move_type == "out_invoice" else "purchase"
                prefix, number = wizard._series(move.name)
                atc_codes = sorted(
                    {
                        classification.atc_code
                        for classification in move.line_ids.tax_line_id.mapped(
                            lambda tax: wizard.env["report.tax.classification"].search(
                                [("tax_id", "=", tax.id), ("atc_code", "!=", False)], limit=1
                            )
                        )
                        if classification
                    }
                )
                tax_base = quantize(sum(move.invoice_line_ids.mapped("price_subtotal")))
                tax_amount = quantize(
                    sum(abs(line.balance) for line in move.line_ids.filtered(lambda line: line.tax_line_id))
                )
                book_commands.append(
                    (
                        0,
                        0,
                        {
                            "book_type": book_type,
                            "move_id": move.id,
                            "document_name": move.name or "",
                            "partner_id": move.partner_id.id,
                            "partner_name": move.partner_id.display_name or "",
                            "partner_tin": move.partner_id.vat or "",
                            "date": move.date,
                            "atc_code": ", ".join(atc_codes),
                            "tax_base": float(tax_base),
                            "tax_amount": float(tax_amount),
                            "series_prefix": prefix,
                            "series_number": number,
                        },
                    )
                )
                if number:
                    series.setdefault((book_type, prefix), set()).add(number)
            wizard.write({"book_line_ids": book_commands})
            gap_commands = []
            for (book_type, prefix), numbers in sorted(series.items()):
                missing = sorted(set(range(min(numbers), max(numbers) + 1)) - numbers)
                for number in missing:
                    gap_commands.append(
                        (
                            0,
                            0,
                            {
                                "book_type": book_type,
                                "series_prefix": prefix,
                                "missing_number": number,
                                "explanation": False,
                            },
                        )
                    )
            wizard.write({"gap_line_ids": gap_commands})
        return True

    @api.depends("book_line_ids.book_type", "gap_line_ids.explanation")
    def _compute_counts(self):
        for wizard in self:
            wizard.sales_line_count = len(
                wizard.book_line_ids.filtered(lambda line: line.book_type == "sales")
            )
            wizard.purchase_line_count = len(
                wizard.book_line_ids.filtered(lambda line: line.book_type == "purchase")
            )
            wizard.gap_count = len(wizard.gap_line_ids)
            wizard.unexplained_gap_count = len(
                wizard.gap_line_ids.filtered(lambda line: not (line.explanation and line.explanation.strip()))
            )
