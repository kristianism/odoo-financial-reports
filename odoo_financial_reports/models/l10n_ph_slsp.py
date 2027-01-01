# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""PH SLSP sales DAT: quarterly summary list of sales by VAT classification."""

import base64
import io
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import xlsxwriter
from odoo import api, fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class L10nPhExportSlspSales(models.TransientModel):
    _name = "l10n_ph.export.slsp.sales"
    _description = "PH SLSP sales DAT export"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    dataset_count = fields.Integer(readonly=True)
    total_vatable = fields.Monetary(readonly=True)
    total_zero_rated = fields.Monetary(readonly=True)
    total_exempt = fields.Monetary(readonly=True)
    total_vat = fields.Monetary(readonly=True)
    tie_summary = fields.Text(readonly=True)
    dataset_json = fields.Text(readonly=True)
    dat_file = fields.Binary(readonly=True)
    dat_filename = fields.Char(readonly=True)
    xlsx_file = fields.Binary(readonly=True)
    xlsx_filename = fields.Char(readonly=True)

    def _build_dataset(self, company):
        self.ensure_one()
        self.env["l10n_ph.taxpayer.profile"].assert_export_ready(company)
        moves = self.env["account.move"].search(
            [
                ("company_id", "=", company.id),
                ("state", "=", "posted"),
                ("move_type", "in", ("out_invoice", "out_refund")),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
            ]
        )
        rows = []
        for move in moves:
            partner = move.commercial_partner_id
            if not partner.l10n_ph_tin_valid:
                rule = "TIN-002" if (partner.l10n_ph_tin_format_error or "").startswith("TIN-002") else "TIN-001"
                raise UserError(
                    "SLSP sales export blocked ({}): customer {} has no valid TIN or branch.".format(
                        rule, partner.display_name
                    )
                )
            vatable = Decimal("0")
            zero = Decimal("0")
            exempt = Decimal("0")
            vat = Decimal("0")
            classifications = set()
            found = False
            aggregated = move._prepare_invoice_aggregated_taxes()
            for tax_details_line in aggregated["tax_details_per_record"].values():
                for tax, tax_detail in tax_details_line["tax_details"].items():
                    classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
                    vat_class = classification.vat_classification if classification else False
                    if not vat_class:
                        raise UserError(
                            "SLSP sales export blocked (VAT-001): tax '{}' on {} has no VAT classification.".format(
                                tax.name, move.name
                            )
                        )
                    if vat_class == "withholding":
                        continue
                    found = True
                    base = quantize(tax_detail["base_amount"])
                    tax_amount = quantize(abs(tax_detail["tax_amount"]))
                    if vat_class == "taxable":
                        vatable += base
                        vat += tax_amount
                        classifications.add("VATable")
                    elif vat_class == "zero_rated":
                        zero += base
                        classifications.add("Zero-rated")
                    else:
                        exempt += base
                        classifications.add("Exempt")
            if not found:
                continue
            rows.append(
                {
                    "reporting_month": (move.invoice_date or move.date).strftime("%m/%d/%Y"),
                    "document": move.name,
                    "tin": "".join(ch for ch in (partner.vat or "") if ch.isdigit())[:9],
                    "branch": partner.branch_code or "000",
                    "company_name": partner.name or "",
                    "classification": ", ".join(sorted(classifications)),
                    "vatable": float(quantize(vatable)),
                    "zero_rated": float(quantize(zero)),
                    "exempt": float(quantize(exempt)),
                    "vat_amount": float(quantize(vat)),
                }
            )
        if not rows:
            raise UserError("SLSP sales export blocked: no classified sales documents in the period.")
        rows.sort(key=lambda row: (row["document"], row["tin"]))
        total_vatable = sum((quantize(row["vatable"]) for row in rows), Decimal("0"))
        total_zero = sum((quantize(row["zero_rated"]) for row in rows), Decimal("0"))
        total_exempt = sum((quantize(row["exempt"]) for row in rows), Decimal("0"))
        total_vat = sum((quantize(row["vat_amount"]) for row in rows), Decimal("0"))
        rows_total = total_vatable + total_zero + total_exempt + total_vat
        income_lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("move_id.move_type", "in", ("out_invoice", "out_refund")),
                ("account_id.account_type", "in", ("income", "income_other")),
                ("tax_line_id", "=", False),
            ]
        )
        ledger_sales = sum((-quantize(line.balance) for line in income_lines), Decimal("0"))
        tax_lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("move_id.move_type", "in", ("out_invoice", "out_refund")),
                ("tax_line_id", "!=", False),
            ]
        )
        ledger_vat = Decimal("0")
        for line in tax_lines:
            classification = self.env["report.tax.classification"].search([("tax_id", "=", line.tax_line_id.id)], limit=1)
            if classification and classification.vat_classification == "taxable":
                ledger_vat += quantize(abs(line.balance))
        ledger_total = ledger_sales + ledger_vat
        difference = rows_total - ledger_total
        if difference != 0:
            raise UserError(
                "SLSP sales control tie failed: dataset total {} versus sales tax lines {} (sales {} plus output VAT {}), difference {}.".format(
                    rows_total, ledger_total, ledger_sales, ledger_vat, difference
                )
            )
        self.tie_summary = "VATable {} + zero-rated {} + exempt {} + VAT {} = sales tax lines {} (output VAT {}).".format(
            total_vatable, total_zero, total_exempt, total_vat, ledger_total, ledger_vat
        )
        self.write(
            {
                "dataset_count": len(rows),
                "total_vatable": float(total_vatable),
                "total_zero_rated": float(total_zero),
                "total_exempt": float(total_exempt),
                "total_vat": float(total_vat),
                "dataset_json": json.dumps(rows, sort_keys=True),
            }
        )
        return rows

    def _render_xlsx(self, rows):
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        workbook.set_properties({"created": datetime(2026, 1, 1, 0, 0, 0), "title": "SLSP Sales"})
        sheet = workbook.add_worksheet("SLSP Sales")
        headers = [
            "Reporting_Month",
            "Document",
            "TIN",
            "Branch",
            "Registered_Name",
            "VAT_Classification",
            "VATable_Sales",
            "Zero_Rated_Sales",
            "Exempt_Sales",
            "VAT_Amount",
        ]
        sheet.write_row(0, 0, headers)
        for index, row in enumerate(rows, start=1):
            sheet.write_row(
                index,
                0,
                [
                    row["reporting_month"],
                    row["document"],
                    row["tin"],
                    row["branch"],
                    row["company_name"],
                    row["classification"],
                    row["vatable"],
                    row["zero_rated"],
                    row["exempt"],
                    row["vat_amount"],
                ],
            )
        workbook.close()
        return buffer.getvalue()

    def action_generate_slsp_sales(self):
        for export in self:
            rows = export._build_dataset(export.company_id)
            schema = self.env["l10n_ph.export.schema"].resolve("slsp_sales", export.date_to)
            dat_rows = [
                {
                    "record": {
                        "tin": row["tin"],
                        "branch": row["branch"],
                        "company_name": row["company_name"],
                        "vatable": "{:.2f}".format(row["vatable"]),
                        "zero_rated": "{:.2f}".format(row["zero_rated"]),
                        "exempt": "{:.2f}".format(row["exempt"]),
                        "vat_amount": "{:.2f}".format(row["vat_amount"]),
                    }
                }
                for row in rows
            ]
            dat_text = self.env["l10n_ph.export.renderer"].render(schema, dat_rows)
            xlsx_bytes = export._render_xlsx(rows)
            base = "slsp_sales_{}_{}_{}".format(export.company_id.id, export.date_from, export.date_to)
            export.write(
                {
                    "dat_file": base64.b64encode(dat_text.encode(schema.encoding or "utf-8")),
                    "dat_filename": base + ".dat",
                    "xlsx_file": base64.b64encode(xlsx_bytes),
                    "xlsx_filename": base + ".xlsx",
                }
            )
        return True



class L10nPhSlspPurchaseConfig(models.Model):
    _name = "l10n_ph.slsp.purchase.config"
    _description = "SLSP purchases configuration (effective threshold and credit-note method)"
    _order = "company_id, effective_date desc, id desc"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    effective_date = fields.Date(required=True)
    threshold = fields.Monetary(
        currency_field="currency_id", required=True, string="Quarterly purchases threshold"
    )
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    credit_note_method = fields.Selection(
        selection=[
            ("net_current", "Net against current quarter"),
            ("prior_line", "Prior quarter line"),
        ],
        string="Credit-note netting method",
    )
    active = fields.Boolean(default=True)

    @api.model
    def resolve(self, company, filing_date):
        config = self.search(
            [
                ("company_id", "=", company.id),
                ("active", "=", True),
                ("effective_date", "<=", filing_date),
            ],
            order="effective_date desc, id desc",
            limit=1,
        )
        if not config:
            raise UserError(
                "No SLSP purchases configuration effective on {} for {}; configure the threshold and effective date.".format(
                    filing_date, company.display_name
                )
            )
        return config


class L10nPhExportSlspPurchases(models.TransientModel):
    _name = "l10n_ph.export.slsp.purchases"
    _description = "PH SLSP purchases DAT export"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    config_id = fields.Many2one("l10n_ph.slsp.purchase.config", readonly=True)
    threshold_applied = fields.Monetary(readonly=True)
    threshold_met = fields.Boolean(readonly=True)
    credit_note_method = fields.Selection(
        selection=[("net_current", "Net against current quarter"), ("prior_line", "Prior quarter line")],
        readonly=True,
    )
    dataset_count = fields.Integer(readonly=True)
    total_vatable = fields.Monetary(readonly=True)
    total_zero_rated = fields.Monetary(readonly=True)
    total_exempt = fields.Monetary(readonly=True)
    total_vat = fields.Monetary(readonly=True)
    tie_summary = fields.Text(readonly=True)
    dataset_json = fields.Text(readonly=True)
    dat_file = fields.Binary(readonly=True)
    dat_filename = fields.Char(readonly=True)
    xlsx_file = fields.Binary(readonly=True)
    xlsx_filename = fields.Char(readonly=True)

    def _build_dataset(self, company):
        self.ensure_one()
        self.env["l10n_ph.taxpayer.profile"].assert_export_ready(company)
        config = self.env["l10n_ph.slsp.purchase.config"].resolve(company, self.date_to)
        moves = self.env["account.move"].search(
            [
                ("company_id", "=", company.id),
                ("state", "=", "posted"),
                ("move_type", "in", ("in_invoice", "in_refund")),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
            ]
        )
        rows = []
        for move in moves:
            partner = move.commercial_partner_id
            if not partner.l10n_ph_tin_valid:
                rule = "TIN-002" if (partner.l10n_ph_tin_format_error or "").startswith("TIN-002") else "TIN-001"
                raise UserError(
                    "SLSP purchases export blocked ({}): supplier {} has no valid TIN or branch.".format(
                        rule, partner.display_name
                    )
                )
            is_credit = move.move_type == "in_refund"
            original = move.reversed_entry_id
            prior_credit = bool(is_credit and original and original.invoice_date and original.invoice_date < self.date_from)
            if prior_credit and not config.credit_note_method:
                raise UserError(
                    "SLSP purchases export blocked (CN-001): credit note {} against prior-quarter bill {} needs a configured netting method.".format(
                        move.name, original.name
                    )
                )
            sign = Decimal("-1") if is_credit else Decimal("1")
            vatable = Decimal("0")
            zero = Decimal("0")
            exempt = Decimal("0")
            vat = Decimal("0")
            found = False
            aggregated = move._prepare_invoice_aggregated_taxes()
            for tax_details_line in aggregated["tax_details_per_record"].values():
                for tax, tax_detail in tax_details_line["tax_details"].items():
                    classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
                    vat_class = classification.vat_classification if classification else False
                    if not vat_class:
                        raise UserError(
                            "SLSP purchases export blocked (VAT-001): tax '{}' on {} has no VAT classification.".format(
                                tax.name, move.name
                            )
                        )
                    if vat_class == "withholding":
                        continue
                    found = True
                    base = sign * quantize(tax_detail["base_amount"])
                    tax_amount = sign * quantize(abs(tax_detail["tax_amount"]))
                    if vat_class == "taxable":
                        vatable += base
                        vat += tax_amount
                    elif vat_class == "zero_rated":
                        zero += base
                    else:
                        exempt += base
            if not found:
                continue
            netting = "NONE"
            if is_credit:
                netting = {"net_current": "NET_CURRENT", "prior_line": "PRIOR_LINE"}.get(
                    config.credit_note_method or "", "CURRENT"
                )
            rows.append(
                {
                    "reporting_month": (move.invoice_date or move.date).strftime("%m/%d/%Y"),
                    "document": move.name,
                    "tin": "".join(ch for ch in (partner.vat or "") if ch.isdigit())[:9],
                    "branch": partner.branch_code or "000",
                    "company_name": partner.name or "",
                    "credit_note": is_credit,
                    "netting": netting,
                    "vatable": float(quantize(vatable)),
                    "zero_rated": float(quantize(zero)),
                    "exempt": float(quantize(exempt)),
                    "vat_amount": float(quantize(vat)),
                }
            )
        if not rows:
            raise UserError("SLSP purchases export blocked: no classified purchase documents in the period.")
        rows.sort(key=lambda row: (row["document"], row["tin"]))
        total_vatable = sum((quantize(row["vatable"]) for row in rows), Decimal("0"))
        total_zero = sum((quantize(row["zero_rated"]) for row in rows), Decimal("0"))
        total_exempt = sum((quantize(row["exempt"]) for row in rows), Decimal("0"))
        total_vat = sum((quantize(row["vat_amount"]) for row in rows), Decimal("0"))
        rows_total = total_vatable + total_zero + total_exempt + total_vat
        expense_lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("move_id.move_type", "in", ("in_invoice", "in_refund")),
                ("account_id.account_type", "in", ("expense", "expense_direct_cost")),
                ("tax_line_id", "=", False),
            ]
        )
        ledger_purchases = sum((quantize(line.balance) for line in expense_lines), Decimal("0"))
        tax_lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("move_id.move_type", "in", ("in_invoice", "in_refund")),
                ("tax_line_id", "!=", False),
            ]
        )
        ledger_vat = Decimal("0")
        for line in tax_lines:
            classification = self.env["report.tax.classification"].search([("tax_id", "=", line.tax_line_id.id)], limit=1)
            if classification and classification.vat_classification == "taxable":
                ledger_vat += quantize(line.balance)
        ledger_total = ledger_purchases + ledger_vat
        difference = rows_total - ledger_total
        if difference != 0:
            raise UserError(
                "SLSP purchases control tie failed: dataset total {} versus purchase tax lines {} (purchases {} plus input VAT {}), difference {}.".format(
                    rows_total, ledger_total, ledger_purchases, ledger_vat, difference
                )
            )
        net_purchases = total_vatable + total_zero + total_exempt
        threshold_met = net_purchases > config.threshold
        if not threshold_met:
            raise UserError(
                "SLSP purchases export not offered: quarterly net purchases {} do not exceed the configured threshold {} effective {}.".format(
                    net_purchases, config.threshold, config.effective_date
                )
            )
        self.tie_summary = "Purchases {} + input VAT {} = purchase tax lines {}; threshold {} effective {} met (net purchases {}).".format(
            ledger_purchases, ledger_vat, ledger_total, config.threshold, config.effective_date, net_purchases
        )
        self.write(
            {
                "config_id": config.id,
                "threshold_applied": config.threshold,
                "threshold_met": threshold_met,
                "credit_note_method": config.credit_note_method,
                "dataset_count": len(rows),
                "total_vatable": float(total_vatable),
                "total_zero_rated": float(total_zero),
                "total_exempt": float(total_exempt),
                "total_vat": float(total_vat),
                "dataset_json": json.dumps(rows, sort_keys=True),
            }
        )
        return rows

    def _render_xlsx(self, rows):
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        workbook.set_properties({"created": datetime(2026, 1, 1, 0, 0, 0), "title": "SLSP Purchases"})
        sheet = workbook.add_worksheet("SLSP Purchases")
        headers = [
            "Reporting_Month",
            "Document",
            "TIN",
            "Branch",
            "Registered_Name",
            "Credit_Note",
            "Netting_Method",
            "VATable_Purchases",
            "Zero_Rated_Purchases",
            "Exempt_Purchases",
            "Input_VAT",
        ]
        sheet.write_row(0, 0, headers)
        for index, row in enumerate(rows, start=1):
            sheet.write_row(
                index,
                0,
                [
                    row["reporting_month"],
                    row["document"],
                    row["tin"],
                    row["branch"],
                    row["company_name"],
                    "Yes" if row["credit_note"] else "No",
                    row["netting"],
                    row["vatable"],
                    row["zero_rated"],
                    row["exempt"],
                    row["vat_amount"],
                ],
            )
        workbook.close()
        return buffer.getvalue()

    def action_generate_slsp_purchases(self):
        for export in self:
            rows = export._build_dataset(export.company_id)
            schema = self.env["l10n_ph.export.schema"].resolve("slsp_purchases", export.date_to)
            dat_rows = [
                {
                    "record": {
                        "tin": row["tin"],
                        "branch": row["branch"],
                        "company_name": row["company_name"],
                        "vatable": "{:.2f}".format(row["vatable"]),
                        "zero_rated": "{:.2f}".format(row["zero_rated"]),
                        "exempt": "{:.2f}".format(row["exempt"]),
                        "vat_amount": "{:.2f}".format(row["vat_amount"]),
                        "netting": row["netting"],
                    }
                }
                for row in rows
            ]
            dat_text = self.env["l10n_ph.export.renderer"].render(schema, dat_rows)
            xlsx_bytes = export._render_xlsx(rows)
            base = "slsp_purchases_{}_{}_{}".format(export.company_id.id, export.date_from, export.date_to)
            export.write(
                {
                    "dat_file": base64.b64encode(dat_text.encode(schema.encoding or "utf-8")),
                    "dat_filename": base + ".dat",
                    "xlsx_file": base64.b64encode(xlsx_bytes),
                    "xlsx_filename": base + ".xlsx",
                }
            )
        return True
