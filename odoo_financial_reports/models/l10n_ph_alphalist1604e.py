# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""PH 1604-E annual alphalist of payees for final withholding tax."""

import base64
import io
import json
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import xlsxwriter
from odoo import fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class L10nPhExportAlphalist1604e(models.TransientModel):
    _name = "l10n_ph.export.alphalist1604e"
    _description = "PH 1604-E annual alphalist of payees"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    date_from = fields.Date(required=True, string="Year start")
    date_to = fields.Date(required=True, string="Year end")
    dataset_count = fields.Integer(readonly=True)
    total_withheld = fields.Monetary(readonly=True)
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
                ("move_type", "in", ("in_invoice", "in_refund")),
                ("date", ">=", self.date_from),
                ("date", "<=", self.date_to),
            ]
        )
        aggregated = defaultdict(Decimal)
        partner_map = {}
        for move in moves:
            partner = move.commercial_partner_id
            if not partner.l10n_ph_tin_valid:
                rule = "TIN-002" if (partner.l10n_ph_tin_format_error or "").startswith("TIN-002") else "TIN-001"
                raise UserError(
                    "1604-E export blocked ({}): payee {} has no valid TIN or branch.".format(
                        rule, partner.display_name
                    )
                )
            tax_lines = move.line_ids.filtered(lambda line: line.tax_line_id)
            for line in tax_lines:
                tax = line.tax_line_id
                classification = self.env["report.tax.classification"].search([("tax_id", "=", tax.id)], limit=1)
                is_withholding = bool(getattr(tax, "l10n_ph_atc", False)) or bool(
                    classification and classification.vat_classification == "withholding"
                )
                if not is_withholding:
                    continue
                atc = getattr(tax, "l10n_ph_atc", False) or (classification.atc_code if classification else False)
                if not atc:
                    raise UserError(
                        "1604-E export blocked (ATC-001): withholding tax '{}' on {} has no ATC.".format(
                            tax.name, move.name
                        )
                    )
                key = (partner.id, atc)
                partner_map[partner.id] = partner
                aggregated[key] += quantize(abs(line.balance))
        if not aggregated:
            raise UserError("1604-E export blocked: no final withholding tax lines in the period.")
        rows = []
        for (partner_id, atc) in sorted(aggregated, key=lambda item: (item[1], partner_map[item[0]].name or "")):
            partner = partner_map[partner_id]
            rows.append(
                {
                    "partner_id": partner.id,
                    "partner_name": partner.name or "",
                    "tin": "".join(ch for ch in (partner.vat or "") if ch.isdigit())[:9],
                    "branch": partner.branch_code or "000",
                    "company_name": partner.name or "",
                    "atc": atc,
                    "tax_withheld": float(quantize(aggregated[(partner_id, atc)])),
                }
            )
        rows_by_atc = defaultdict(Decimal)
        for row in rows:
            rows_by_atc[row["atc"]] += quantize(row["tax_withheld"])
        schedule = self.env["l10n_ph.export.wht.schedule"].create(
            {"company_id": company.id, "date_from": self.date_from, "date_to": self.date_to}
        )
        schedule_rows = schedule._build_dataset(company)
        schedule_by_atc = {row["atc_code"]: quantize(row["withholding_amount"]) for row in schedule_rows}
        for atc in sorted(rows_by_atc):
            if abs(rows_by_atc[atc] - schedule_by_atc.get(atc, Decimal("0"))) > Decimal("0.01"):
                raise UserError(
                    "1604-E tie to 1601-EQ failed for ATC {}: alphalist {} versus schedule {}, difference {}.".format(
                        atc, rows_by_atc[atc], schedule_by_atc.get(atc, Decimal("0")), rows_by_atc[atc] - schedule_by_atc.get(atc, Decimal("0"))
                    )
                )
        total = sum(rows_by_atc.values(), Decimal("0"))
        self.write(
            {
                "dataset_count": len(rows),
                "total_withheld": float(total),
                "dataset_json": json.dumps(rows, sort_keys=True),
                "tie_summary": "1604-E annual total {} per payee and ATC equals 1601-EQ schedule totals and withholding payable movement ({}).".format(
                    total, schedule.tie_summary
                ),
            }
        )
        return rows

    def _render_xlsx(self, rows):
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        workbook.set_properties({"created": datetime(2026, 1, 1, 0, 0, 0), "title": "1604-E Alphalist"})
        sheet = workbook.add_worksheet("1604E")
        headers = ["TIN", "Branch", "Registered_Name", "ATC", "Tax_Withheld"]
        sheet.write_row(0, 0, headers)
        for index, row in enumerate(rows, start=1):
            sheet.write_row(index, 0, [row["tin"], row["branch"], row["company_name"], row["atc"], row["tax_withheld"]])
        workbook.close()
        return buffer.getvalue()

    def action_generate_1604e(self):
        for export in self:
            rows = export._build_dataset(export.company_id)
            schema = self.env["l10n_ph.export.schema"].resolve("alphalist_1604e", export.date_to)
            dat_rows = [
                {
                    "record": {
                        "tin": row["tin"],
                        "branch": row["branch"],
                        "company_name": row["company_name"],
                        "atc": row["atc"],
                        "tax_withheld": "{:.2f}".format(row["tax_withheld"]),
                    }
                }
                for row in rows
            ]
            dat_text = self.env["l10n_ph.export.renderer"].render(schema, dat_rows)
            xlsx_bytes = export._render_xlsx(rows)
            base = "1604e_{}_{}_{}".format(export.company_id.id, export.date_from, export.date_to)
            export.write(
                {
                    "dat_file": base64.b64encode(dat_text.encode(schema.encoding or "utf-8")),
                    "dat_filename": base + ".dat",
                    "xlsx_file": base64.b64encode(xlsx_bytes),
                    "xlsx_filename": base + ".xlsx",
                }
            )
        return True
