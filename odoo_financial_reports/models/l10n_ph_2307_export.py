# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""BIR Form 2307 PDF and XLSX from one withholding dataset, extending the Community l10n_ph wizard."""

import base64
import io
import json
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import xlsxwriter
from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)

FIXED_CREATED = datetime(2026, 1, 1, 0, 0, 0)


def _xlsx_columns():
    from odoo.addons.l10n_ph.utils import COLUMN_HEADER_MAP

    return list(COLUMN_HEADER_MAP.keys())


class L10nPhExportQap(models.TransientModel):
    _name = "l10n_ph.export.qap"
    _description = "PH QAP DAT export (quarterly alphalist of payees)"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    dataset_count = fields.Integer(readonly=True)
    total_withheld = fields.Monetary(currency_field="currency_id", readonly=True)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    dataset_json = fields.Text(readonly=True)
    tie_summary = fields.Text(readonly=True)
    dat_file = fields.Binary(readonly=True)
    dat_filename = fields.Char(readonly=True)
    xlsx_file = fields.Binary(readonly=True)
    xlsx_filename = fields.Char(readonly=True)

    def action_generate_qap(self):
        for qap in self:
            wizard = self.env["l10n_ph_2307.wizard"].create(
                {"date_from": qap.date_from, "date_to": qap.date_to}
            )
            rows, profile = wizard._build_2307_dataset()
            schema = self.env["l10n_ph.export.schema"].resolve("qap", qap.date_to)
            dat_rows = [
                {
                    "record": {
                        "tin": row["tin"],
                        "branch": row["branch"],
                        "company_name": row["company_name"] or row["partner_name"],
                        "atc": row["atc"],
                        "tax_withheld": "{:.2f}".format(row["tax_withheld"]),
                    }
                }
                for row in rows
            ]
            dat_text = self.env["l10n_ph.export.renderer"].render(schema, dat_rows)
            xlsx_bytes = wizard._render_2307_xlsx(rows)
            total = sum(quantize(row["tax_withheld"]) for row in rows)
            base = "qap_{}_{}_{}".format(qap.company_id.id, qap.date_from, qap.date_to)
            qap.write(
                {
                    "dataset_count": len(rows),
                    "total_withheld": float(total),
                    "dataset_json": wizard.dataset_json,
                    "tie_summary": "QAP total {} = 2307 issued total {} = withholding payable movement ({}).".format(
                        total, total, wizard.tie_summary
                    ),
                    "dat_file": base64.b64encode(dat_text.encode(schema.encoding or "utf-8")),
                    "dat_filename": base + ".dat",
                    "xlsx_file": base64.b64encode(xlsx_bytes),
                    "xlsx_filename": base + ".xlsx",
                }
            )
        return True


class L10nPhExportSawt(models.TransientModel):
    _name = "l10n_ph.export.sawt"
    _description = "PH SAWT DAT export (summary alphalist of withholding taxes)"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    dataset_count = fields.Integer(readonly=True)
    total_withheld = fields.Monetary(currency_field="currency_id", readonly=True)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    dataset_json = fields.Text(readonly=True)
    tie_summary = fields.Text(readonly=True)
    dat_file = fields.Binary(readonly=True)
    dat_filename = fields.Char(readonly=True)
    xlsx_file = fields.Binary(readonly=True)
    xlsx_filename = fields.Char(readonly=True)

    def _build_sawt_dataset(self, company):
        self.ensure_one()
        profile = self.env["l10n_ph.taxpayer.profile"].assert_export_ready(company)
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
        taxes = self.env["account.tax"]
        for move in moves:
            partner = move.commercial_partner_id
            if not partner.l10n_ph_tin_valid:
                rule = "TIN-002" if (partner.l10n_ph_tin_format_error or "").startswith("TIN-002") else "TIN-001"
                raise UserError(
                    "SAWT export blocked ({}): customer {} has no valid TIN or branch ({}).".format(
                        rule, partner.display_name, partner.l10n_ph_tin_format_error or ""
                    )
                )
            address = ", ".join(
                part for part in [partner.street, partner.street2, partner.city, partner.state_id.name, partner.country_id.name] if part
            )
            is_person = partner.company_type == "person"
            aggregated = move._prepare_invoice_aggregated_taxes()
            for tax_details_line in aggregated["tax_details_per_record"].values():
                for tax, tax_detail in tax_details_line["tax_details"].items():
                    classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
                    atc = getattr(tax, "l10n_ph_atc", False) or (classification.atc_code if classification else False)
                    is_withholding = bool(getattr(tax, "l10n_ph_atc", False)) or bool(
                        classification and classification.vat_classification == "withholding"
                    ) or (tax.type_tax_use == "sale" and (tax.amount or 0) < 0)
                    if is_withholding and not atc:
                        raise UserError(
                            "SAWT export blocked (WHT-001): customer withholding tax '{}' on {} is not mapped to an ATC.".format(
                                tax.name, move.name
                            )
                        )
                    if not atc:
                        continue
                    taxes |= tax
                    rows.append(
                        {
                            "reporting_month": (move.invoice_date or move.date).strftime("%m/%d/%Y"),
                            "tin": "".join(ch for ch in (partner.vat or "") if ch.isdigit())[:9],
                            "branch": partner.branch_code or "000",
                            "company_name": partner.name if not is_person else "",
                            "surname": partner.last_name if is_person else "",
                            "first_name": partner.first_name if is_person else "",
                            "middle_name": partner.middle_name if is_person else "",
                            "address": address,
                            "zip": partner.zip or "",
                            "nature": html2plaintext(tax.description or "") or tax.name or "",
                            "atc": atc,
                            "income_payment": float(quantize(tax_detail["base_amount"])),
                            "rate": abs(float(tax.amount)),
                            "tax_withheld": float(quantize(abs(tax_detail["tax_amount"]))),
                            "partner_name": partner.name,
                        }
                    )
        if not rows:
            raise UserError("SAWT export blocked: no customer withholding lines in the period.")
        rows.sort(key=lambda row: (row["partner_name"], row["atc"], row["reporting_month"]))
        rows_by_atc = defaultdict(Decimal)
        for row in rows:
            rows_by_atc[row["atc"]] += quantize(row["tax_withheld"])
        ledger_by_atc = defaultdict(Decimal)
        tax_atc = {}
        for tax in taxes:
            classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
            tax_atc[tax.id] = getattr(tax, "l10n_ph_atc", False) or (classification.atc_code if classification else False)
        lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
                ("tax_line_id", "in", taxes.ids),
            ]
        )
        for line in lines:
            atc = tax_atc.get(line.tax_line_id.id)
            if atc:
                ledger_by_atc[atc] += quantize(abs(line.balance))
        parts = []
        for atc in sorted(rows_by_atc):
            difference = rows_by_atc[atc] - ledger_by_atc.get(atc, Decimal("0"))
            if difference != 0:
                raise UserError(
                    "SAWT control tie failed for ATC {}: dataset {} versus customer invoice withholding lines {}, difference {}.".format(
                        atc, rows_by_atc[atc], ledger_by_atc.get(atc, Decimal("0")), difference
                    )
                )
            parts.append("{}: {} = {}".format(atc, rows_by_atc[atc], ledger_by_atc[atc]))
        self.tie_summary = "; ".join(parts)
        return rows, profile

    def action_generate_sawt(self):
        for sawt in self:
            rows, profile = sawt._build_sawt_dataset(sawt.company_id)
            schema = self.env["l10n_ph.export.schema"].resolve("sawt", sawt.date_to)
            dat_rows = [
                {
                    "record": {
                        "tin": row["tin"],
                        "branch": row["branch"],
                        "company_name": row["company_name"] or row["partner_name"],
                        "atc": row["atc"],
                        "income_payment": "{:.2f}".format(row["income_payment"]),
                        "tax_withheld": "{:.2f}".format(row["tax_withheld"]),
                    }
                }
                for row in rows
            ]
            dat_text = self.env["l10n_ph.export.renderer"].render(schema, dat_rows)
            wizard_2307 = self.env["l10n_ph_2307.wizard"].create({})
            xlsx_bytes = wizard_2307._render_2307_xlsx(rows)
            total = sum(quantize(row["tax_withheld"]) for row in rows)
            base = "sawt_{}_{}_{}".format(sawt.company_id.id, sawt.date_from, sawt.date_to)
            safe = [{key: value for key, value in row.items() if key != "partner_name"} for row in rows]
            sawt.write(
                {
                    "dataset_count": len(rows),
                    "total_withheld": float(total),
                    "dataset_json": json.dumps(safe, sort_keys=True),
                    "tie_summary": "SAWT total {} = customer invoice withholding lines ({}).".format(total, sawt.tie_summary),
                    "dat_file": base64.b64encode(dat_text.encode(schema.encoding or "utf-8")),
                    "dat_filename": base + ".dat",
                    "xlsx_file": base64.b64encode(xlsx_bytes),
                    "xlsx_filename": base + ".xlsx",
                }
            )
        return True


class L10nPh2307Wizard(models.TransientModel):
    _inherit = "l10n_ph_2307.wizard"

    date_from = fields.Date(string="Period start")
    date_to = fields.Date(string="Period end")
    pdf_file = fields.Binary(string="2307 PDF", readonly=True)
    pdf_filename = fields.Char(readonly=True)
    xlsx_file = fields.Binary(string="2307 XLSX", readonly=True)
    xlsx_filename = fields.Char(readonly=True)
    dataset_json = fields.Text(readonly=True, string="2307 dataset")
    dataset_count = fields.Integer(readonly=True)
    tie_summary = fields.Text(readonly=True, string="Control tie")

    def _company(self):
        return self.env.company

    def _withholding_moves(self):
        self.ensure_one()
        if self.moves_to_export:
            return self.moves_to_export.filtered(lambda move: move.state == "posted")
        if not (self.date_from and self.date_to):
            return self.env["account.move"]
        return self.env["account.move"].search(
            [
                ("company_id", "=", self._company().id),
                ("state", "=", "posted"),
                ("move_type", "in", ("in_invoice", "in_refund")),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
            ]
        )

    def _atc_for_tax(self, tax):
        classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
        atc = getattr(tax, "l10n_ph_atc", False) or (classification.atc_code if classification else False)
        is_withholding = bool(getattr(tax, "l10n_ph_atc", False)) or (
            classification and classification.vat_classification == "withholding"
        )
        account = classification.withholding_account_id if classification else False
        if not account:
            lines = tax.invoice_repartition_line_ids.filtered(lambda line: line.repartition_type == "tax" and line.account_id)
            account = lines[:1].account_id
        return atc, is_withholding, account

    def _build_2307_dataset(self):
        self.ensure_one()
        company = self._company()
        profile = self.env["l10n_ph.taxpayer.profile"].assert_export_ready(company)
        moves = self._withholding_moves()
        rows = []
        withholding_taxes = self.env["account.tax"]
        accounts = defaultdict(set)
        for move in moves:
            partner = move.commercial_partner_id
            if not partner.l10n_ph_tin_valid:
                rule = "TIN-002" if (partner.l10n_ph_tin_format_error or "").startswith("TIN-002") else "TIN-001"
                raise UserError(
                    "2307 export blocked ({}) for {}: invalid TIN or branch ({}).".format(
                        rule, partner.display_name, partner.l10n_ph_tin_format_error or ""
                    )
                )
            partner_address = ", ".join(
                part
                for part in [
                    partner.street,
                    partner.street2,
                    partner.city,
                    partner.state_id.name,
                    partner.country_id.name,
                ]
                if part
            )
            is_person = partner.company_type == "person"
            aggregated = move._prepare_invoice_aggregated_taxes()
            for tax_details_line in aggregated["tax_details_per_record"].values():
                for tax, tax_detail in tax_details_line["tax_details"].items():
                    atc, is_withholding, account = self._atc_for_tax(tax)
                    if is_withholding and not atc:
                        raise UserError(
                            "2307 export blocked (ATC-001): withholding tax '{}' used in {} has no ATC.".format(
                                tax.name, move.name
                            )
                        )
                    if not atc:
                        continue
                    withholding_taxes |= tax
                    if account:
                        accounts[atc].add(account.id)
                    rows.append(
                        {
                            "reporting_month": (move.invoice_date or move.date).strftime("%m/%d/%Y"),
                            "tin": "".join(ch for ch in (partner.vat or "") if ch.isdigit())[:9],
                            "branch": partner.branch_code or "000",
                            "company_name": partner.name if not is_person else "",
                            "surname": partner.last_name if is_person else "",
                            "first_name": partner.first_name if is_person else "",
                            "middle_name": partner.middle_name if is_person else "",
                            "address": partner_address,
                            "zip": partner.zip or "",
                            "nature": html2plaintext(tax.description or "") or tax.name or "",
                            "atc": atc,
                            "income_payment": float(quantize(tax_detail["base_amount"])),
                            "rate": abs(float(tax.amount)),
                            "tax_withheld": float(quantize(abs(tax_detail["tax_amount"]))),
                            "partner_name": partner.name,
                        }
                    )
        rows.sort(key=lambda row: (row["partner_name"], row["atc"], row["reporting_month"]))
        if not rows:
            raise UserError("2307 export blocked: no ATC-tagged withholding lines in the period.")
        self._check_2307_tie(company, rows, withholding_taxes, accounts, moves)
        self.write(
            {
                "dataset_count": len(rows),
                "dataset_json": self._json(rows),
            }
        )
        return rows, profile

    def _json(self, rows):
        import json

        safe = [{key: value for key, value in row.items() if key != "partner_name"} for row in rows]
        return json.dumps(safe, sort_keys=True)

    def _check_2307_tie(self, company, rows, taxes, accounts, moves):
        rows_by_atc = defaultdict(Decimal)
        rows_by_account = defaultdict(Decimal)
        for row in rows:
            rows_by_atc[row["atc"]] += quantize(row["tax_withheld"])
            for account_id in accounts.get(row["atc"], []):
                rows_by_account[account_id] += quantize(row["tax_withheld"])
        ledger_by_atc = defaultdict(Decimal)
        tax_atc = {tax.id: self._atc_for_tax(tax)[0] for tax in taxes}
        lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", self.date_from or min(moves.mapped("date"))),
                ("date", "<=", self.date_to or max(moves.mapped("date"))),
                ("tax_line_id", "in", taxes.ids),
            ]
        )
        for line in lines:
            atc = tax_atc.get(line.tax_line_id.id)
            if atc:
                ledger_by_atc[atc] += quantize(abs(line.balance))
        parts = []
        for atc in sorted(rows_by_atc):
            difference = rows_by_atc[atc] - ledger_by_atc.get(atc, Decimal("0"))
            if difference != 0:
                raise UserError(
                    "2307 control tie failed for ATC {}: dataset {} versus posted withholding lines {}, difference {}.".format(
                        atc, rows_by_atc[atc], ledger_by_atc.get(atc, Decimal("0")), difference
                    )
                )
            parts.append("{}: {} = {}".format(atc, rows_by_atc[atc], ledger_by_atc[atc]))
        for account_id in sorted(rows_by_account):
            account = self.env["account.account"].browse(account_id)
            payable_lines = self.env["account.move.line"].search(
                [
                    ("company_id", "=", company.id),
                    ("parent_state", "=", "posted"),
                    ("date", ">=", self.date_from or min(moves.mapped("date"))),
                    ("date", "<=", self.date_to or max(moves.mapped("date"))),
                    ("account_id", "=", account_id),
                ]
            )
            movement = sum((quantize(-line.balance) for line in payable_lines), Decimal("0"))
            difference = rows_by_account[account_id] - movement
            if difference != 0:
                raise UserError(
                    "2307 control tie failed for withholding payable account {} {}: dataset {} versus account movement {}, difference {}.".format(
                        account.code, account.name, rows_by_account[account_id], movement, difference
                    )
                )
            parts.append("{} movement {} = {}".format(account.code, movement, rows_by_account[account_id]))
        self.tie_summary = "; ".join(parts)

    def _render_2307_xlsx(self, rows):
        headers = _xlsx_columns()
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        workbook.set_properties({"created": FIXED_CREATED, "title": "BIR Form 2307"})
        sheet = workbook.add_worksheet("Form2307")
        sheet.write_row(0, 0, headers)
        for index, row in enumerate(rows, start=1):
            values = [
                row["reporting_month"],
                row["tin"],
                row["branch"],
                row["company_name"],
                row["surname"],
                row["first_name"],
                row["middle_name"],
                row["address"],
                row["zip"],
                row["nature"],
                row["atc"],
                row["income_payment"],
                row["rate"],
                row["tax_withheld"],
            ]
            sheet.write_row(index, 0, values)
        workbook.close()
        return buffer.getvalue()

    def _render_2307_pdf(self, rows, profile):
        from .report_statements_pack import build_pdf  # noqa: PLC0415

        lines = [
            "BIR FORM NO. 2307",
            "CERTIFICATE OF CREDITABLE TAX WITHHELD AT SOURCE",
            "Payer: {}  TIN: {}  Branch: {}".format(profile.registered_name or "", profile.tin or "", profile.branch_code or ""),
            "Payer address: {}".format(profile.registered_address or ""),
            "Period: {} to {}".format(self.date_from or "", self.date_to or ""),
            "",
        ]
        by_partner = defaultdict(list)
        for row in rows:
            by_partner[(row["company_name"] or (row["first_name"] + " " + row["surname"]).strip(), row["tin"], row["branch"], row["address"])].append(row)
        for (name, tin, branch, address), partner_rows in sorted(by_partner.items()):
            lines.append("Payee: {}  TIN: {}  Branch: {}".format(name, tin, branch))
            lines.append("Address: {}".format(address))
            lines.append("ATC | Nature | Income payment | Rate (%) | Tax withheld")
            for row in partner_rows:
                lines.append(
                    "{} | {} | {:.2f} | {:.2f} | {:.2f}".format(
                        row["atc"], row["nature"], row["income_payment"], row["rate"], row["tax_withheld"]
                    )
                )
            lines.append("")
        totals = defaultdict(Decimal)
        for row in rows:
            totals[row["atc"]] += quantize(row["tax_withheld"])
        lines.append("TOTAL TAX WITHHELD BY ATC")
        for atc in sorted(totals):
            lines.append("{} | {:.2f}".format(atc, totals[atc]))
        return build_pdf(lines)

    def action_generate_2307_exports(self):
        """Build one withholding dataset, render BIR 2307 PDF and XLSX from it, and attach both."""
        for wizard in self:
            rows, profile = wizard._build_2307_dataset()
            xlsx_bytes = wizard._render_2307_xlsx(rows)
            pdf_bytes = wizard._render_2307_pdf(rows, profile)
            base = "2307_{}_{}_{}".format(
                wizard._company().id, wizard.date_from or "period", wizard.date_to or "period"
            )
            wizard.write(
                {
                    "xlsx_file": base64.b64encode(xlsx_bytes),
                    "xlsx_filename": base + ".xlsx",
                    "pdf_file": base64.b64encode(pdf_bytes),
                    "pdf_filename": base + ".pdf",
                }
            )
        return True
