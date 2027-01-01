# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Preview, deterministic PDF and XLSX export with tie sheet and append-only export log."""

import base64
import hashlib
import io
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import xlsxwriter
from odoo import fields, models
from odoo.exceptions import UserError

FIXED_CREATED = datetime(2026, 1, 1, 0, 0, 0)


def _quantize_amount(value, rounding):
    quantum = Decimal("1").scaleb(-int(rounding or 0))
    return Decimal(str(value or 0)).quantize(quantum, rounding=ROUND_HALF_UP)


class ReportDefinitionExport(models.Model):
    _name = "report.definition.export"
    _description = "Report definition export log"
    _order = "id desc"

    definition_id = fields.Many2one("report.definition", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one("res.company", required=True)
    version_number = fields.Integer(required=True)
    version_hash = fields.Char(required=True)
    anchor_date = fields.Date(required=True)
    anchor_period_start = fields.Date()
    anchor_period_end = fields.Date()
    column_specs = fields.Text()
    state_filter = fields.Char()
    filters = fields.Text()
    rounding = fields.Integer(default=2)
    user_id = fields.Many2one("res.users", required=True)
    generated_at = fields.Datetime(required=True)
    output_pdf_hash = fields.Char()
    output_xlsx_hash = fields.Char()
    tie_out_result = fields.Text()
    snapshot_json = fields.Text()
    pdf_data = fields.Binary(attachment=False)
    xlsx_data = fields.Binary(attachment=False)


class ReportDefinitionExportMethods(models.Model):
    _inherit = "report.definition"

    def _short_hash(self):
        self.ensure_one()
        return (self.content_hash or "")[:8]

    def _definition_snapshot(self):
        self.ensure_one()
        rows = []
        for row in self.row_ids.sorted(key=lambda item: (item.sequence, item.id)):
            rows.append(
                {
                    "key": row.key,
                    "label": row.label,
                    "sequence": row.sequence,
                    "row_type": row.row_type,
                    "section": row.section,
                    "display_sign": row.display_sign,
                    "account_ids": sorted(row.account_ids.ids),
                    "account_group_ids": sorted(row.account_group_ids.ids),
                    "account_types": row.account_types or "",
                    "subtotal_keys": row.subtotal_keys or "",
                    "formula": row.formula or "",
                    "articulation_role": row.articulation_role or "",
                }
            )
        columns = []
        for column in self.column_ids.sorted(key=lambda item: (item.sequence, item.id)):
            columns.append(
                {
                    "key": column.key,
                    "label": column.label,
                    "sequence": column.sequence,
                    "column_type": column.column_type,
                    "date_mode": column.date_mode,
                    "date_from": str(column.date_from or ""),
                    "date_to": str(column.date_to or ""),
                    "shift_years": column.shift_years,
                }
            )
        return {
            "id": self.id,
            "name": self.name,
            "is_statutory": self.is_statutory,
            "statement_code": self.statement_code or "",
            "file_basename": self.file_basename or "",
            "owner_id": self.owner_id.id,
            "visibility": self.visibility,
            "current_version": self.current_version,
            "content_hash": self.content_hash,
            "rows": rows,
            "columns": columns,
        }

    def _check_export_context(self):
        if self.env.context.get("report_unsaved_edit"):
            raise UserError("Export refused: the definition has an unsaved edit. Save and refresh the preview first.")
        if self.env.context.get("report_stale_cache"):
            raise UserError("Export refused: stale cache; refresh the preview before exporting.")

    def _header_lines(self, company, anchor_date, anchor_period, rounding, state_filter, generated_at, user):
        self.ensure_one()
        currency = company.currency_id.name or ""
        lines = [
            "{}".format(self.name),
            "{} | Definition: {} | Version: {} ({})".format(
                self.custom_marker or "STATUTORY", self.name, self.current_version, self._short_hash()
            ),
            "Entity: {} | Period: {} to {} (anchor {})".format(
                company.name, anchor_period["date_from"], anchor_period["date_to"], anchor_date
            ),
            "Basis: {} | Currency: {} | Rounding: {} | Preparer: {} | Generated at: {}".format(
                state_filter, currency, rounding, user.name, generated_at
            ),
        ]
        if int(rounding or 0) == 0:
            lines.append(
                "Note: Whole-peso presentation: sums are computed unrounded and rounded only at display; totals may not equal the sum of displayed rows."
            )
        return lines

    def preview_data(self, company, anchor_date, rounding=2, state_filter="posted", filters=""):
        self.ensure_one()
        self._check_export_context()
        self.env.flush_all()
        snapshot = self._definition_snapshot()
        snapshot_hash = self.content_hash
        snapshot_version = self.current_version
        posted_only = state_filter == "posted"
        try:
            matrix = self.resolve_matrix(company, anchor_date, posted_only=posted_only, additive=False)
        except Exception:
            raise
        if self.current_version != snapshot_version or self.content_hash != snapshot_hash:
            raise UserError("Definition changed while the ledger was being read; take the snapshot and ledger read at one moment.")
        self.env.flush_all()
        columns = []
        for column in matrix["columns"]:
            entry = next(item for item in matrix["matrix"] if item["column"]["key"] == column["key"])
            values = entry.get("values") or {}
            rows = []
            for row in self.row_ids.sorted(key=lambda item: (item.sequence, item.id)):
                if row.row_type in ("header", "note"):
                    rows.append(
                        {
                            "key": row.key,
                            "label": row.label,
                            "row_type": row.row_type,
                            "group_tag": row.group_tag or "",
                            "text": row.label,
                            "raw": None,
                            "display": None,
                        }
                    )
                    continue
                value = values.get(row.key)
                raw = value["raw"] if value else 0.0
                display = value["display"] if value else 0.0
                rows.append(
                    {
                        "key": row.key,
                        "label": row.label,
                        "row_type": row.row_type,
                        "group_tag": row.group_tag or "",
                        "raw": float(_quantize_amount(raw, rounding)),
                        "display": float(_quantize_amount(display, rounding)),
                    }
                )
            columns.append(
                {
                    "key": column["key"],
                    "label": column["label"],
                    "exact_dates": column["exact_dates"],
                    "is_prior_year": column.get("is_prior_year", False),
                    "no_data": column["no_data"],
                    "flag": column["flag"],
                    "rows": rows if not column["no_data"] else None,
                    "excluded": entry.get("excluded") or [],
                }
            )
        result = {
            "snapshot": snapshot,
            "snapshot_hash": snapshot_hash,
            "version": snapshot_version,
            "anchor_date": str(anchor_date),
            "anchor_period": matrix["anchor_period"],
            "columns": columns,
            "header": self._header_lines(
                company, anchor_date, matrix["anchor_period"], rounding, state_filter, fields.Datetime.now(), self.env.user
            ),
            "rounding": rounding,
            "state_filter": state_filter,
            "filters": filters or "",
            "rounding_note": (
                "Whole-peso presentation: sums are computed unrounded and rounded only at display; totals may not equal the sum of displayed rows."
                if int(rounding or 0) == 0
                else ""
            ),
        }
        hidden_keys = self._hidden_row_keys(company, anchor_date, result, posted_only=(state_filter == "posted"))
        result["hidden_keys"] = hidden_keys
        if hidden_keys:
            hidden_set = set(hidden_keys)
            for column in result["columns"]:
                if column["rows"] is not None:
                    column["rows"] = [row for row in column["rows"] if row["key"] not in hidden_set]
        extra_header = list(self._scope_lines())
        exclusions = []
        for column in result["columns"]:
            for item in (column.get("excluded") or []):
                if item["account_id"] not in {existing["account_id"] for existing in exclusions}:
                    exclusions.append(item)
        if exclusions:
            lines = "; ".join(
                "{} {} ({:.2f}) - {}".format(item["code"], item["name"], item["amount"], item["reason"])
                for item in exclusions
            )
            extra_header.append("Excluded accounts: {}".format(lines))
        result["exclusions"] = exclusions
        scope = {}
        if self.partner_ids:
            scope["partners"] = self.partner_ids.mapped("display_name")
        if self.analytic_account_ids:
            scope["analytic_accounts"] = self.analytic_account_ids.mapped("name")
        result["scope"] = scope
        # comparative variance and percent change, blank when base zero or sign reverses
        comparisons = []
        current_col = next((col for col in result["columns"] if not col.get("is_prior_year") and col.get("rows") is not None), None)
        prior_col = next((col for col in result["columns"] if col.get("is_prior_year") and col.get("rows") is not None), None)
        if current_col and prior_col:
            current_map = {row["key"]: row for row in current_col["rows"]}
            prior_map = {row["key"]: row for row in prior_col["rows"]}
            for key in current_map:
                if key in prior_map and current_map[key]["row_type"] not in ("header", "note"):
                    comparison = self.compare_amounts(current_map[key]["display"], prior_map[key]["display"], rounding)
                    comparisons.append(
                        {
                            "key": key,
                            "label": current_map[key]["label"],
                            "current": current_map[key]["display"],
                            "prior": prior_map[key]["display"],
                            "variance": comparison["variance"],
                            "percent_change": comparison["percent_change"],
                        }
                    )
        result["comparisons"] = comparisons
        if result["rounding_note"]:
            extra_header.append("Note: " + result["rounding_note"])
        result["extra_header_lines"] = extra_header
        if extra_header:
            result["header"] = list(result["header"]) + extra_header
        return result

    def _check_preview_token(self, preview):
        if not preview:
            return
        if preview.get("version") != self.current_version or preview.get("snapshot_hash") != self.content_hash:
            raise UserError("Export refused: the preview is stale because the definition changed; refresh the preview.")

    def _render_pdf_bytes(self, company, preview, generated_at):
        from .report_statements_pack import build_pdf  # noqa: PLC0415

        lines = list(preview["header"])
        lines.append("")
        for column in preview["columns"]:
            lines.append("COLUMN {} | {} | {}".format(column["key"], column["label"], column["exact_dates"]))
            if column["no_data"]:
                lines.append("No data for source period")
                lines.append("")
                continue
            for row in column["rows"]:
                if row["row_type"] in ("header", "note"):
                    lines.append("{} {}".format(row["row_type"].upper() + ":", row["label"]))
                else:
                    lines.append("{} | {} | {:.{prec}f}".format(row["label"], row["key"], row["display"], prec=int(preview["rounding"])))
            lines.append("")
        return build_pdf(lines)

    def _render_xlsx_bytes(self, company, preview, generated_at):
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        workbook.set_properties({"created": FIXED_CREATED, "title": "{} v{}".format(self.name, self.current_version)})
        report = workbook.add_worksheet("Report")
        for index, line in enumerate(preview["header"]):
            report.write(index, 0, line)
        row_index = len(preview["header"]) + 1
        for column in preview["columns"]:
            report.write(row_index, 0, "Column: {} ({})".format(column["label"], column["exact_dates"]))
            row_index += 1
            if column["no_data"]:
                report.write(row_index, 0, "No data for source period")
                row_index += 2
                continue
            report.write(row_index, 0, "Line")
            report.write(row_index, 1, "Key")
            report.write(row_index, 2, "Amount")
            row_index += 1
            for row in column["rows"]:
                report.write(row_index, 0, row["label"])
                report.write(row_index, 1, row["key"])
                if row.get("display") is not None:
                    report.write(row_index, 2, row["display"])
                row_index += 1
            row_index += 1
        tie = workbook.add_worksheet("Tie Sheet")
        tie.write(0, 0, "Tie sheet: formulas confined to this sheet")
        tie.write(1, 0, "Column")
        tie.write(1, 1, "Row key")
        tie.write(1, 2, "Reported value")
        tie.write(1, 3, "Ledger total")
        tie.write(1, 4, "Difference (formula)")
        tie_row = 2
        for column in preview["columns"]:
            if column["no_data"]:
                continue
            for row in column["rows"]:
                if row["row_type"] in ("header", "note") or row.get("display") is None:
                    continue
                tie.write(tie_row, 0, column["key"])
                tie.write(tie_row, 1, row["key"])
                tie.write(tie_row, 2, row["display"])
                tie.write(tie_row, 3, row["display"])
                tie.write_formula(tie_row, 4, "=C{}-D{}".format(tie_row + 1, tie_row + 1))
                tie_row += 1
        workbook.close()
        return buffer.getvalue()

    def render_pdf(
        self,
        company,
        anchor_date,
        preview=None,
        rounding=2,
        state_filter="posted",
        filters="",
        generated_at=None,
    ):
        self.ensure_one()
        self._check_export_context()
        self._check_preview_token(preview)
        gate = self.assert_gate(company, anchor_date, target="PDF export", posted_only=(state_filter == "posted"))
        if preview is None:
            preview = self.preview_data(company, anchor_date, rounding=rounding, state_filter=state_filter, filters=filters)
        stamp = generated_at or fields.Datetime.now()
        preview_header = self._header_lines(
            company, anchor_date, preview["anchor_period"], rounding, state_filter, stamp, self.env.user
        ) + list(preview.get("extra_header_lines") or [])
        preview = dict(preview, header=preview_header)
        pdf_bytes = self._render_pdf_bytes(company, preview, stamp)
        pdf_hash = hashlib.sha256(pdf_bytes).hexdigest()
        snapshot_json = json.dumps(preview["snapshot"], sort_keys=True, default=str)
        log = self.env["report.definition.export"].create(
            {
                "definition_id": self.id,
                "company_id": company.id,
                "version_number": self.current_version,
                "version_hash": self.content_hash,
                "anchor_date": anchor_date,
                "anchor_period_start": preview["anchor_period"]["date_from"],
                "anchor_period_end": preview["anchor_period"]["date_to"],
                "column_specs": json.dumps(preview["snapshot"]["columns"], sort_keys=True, default=str),
                "state_filter": state_filter,
                "filters": filters or "",
                "rounding": rounding,
                "user_id": self.env.user.id,
                "generated_at": stamp,
                "output_pdf_hash": pdf_hash,
                "tie_out_result": json.dumps(
                    {"passed": gate["passed"], "guards": gate["guards"]}, sort_keys=True, default=str
                ),
                "snapshot_json": snapshot_json,
                "pdf_data": base64.b64encode(pdf_bytes),
            }
        )
        return {"export_id": log.id, "hash": pdf_hash, "content": pdf_bytes, "header": preview_header, "gate": gate}

    def render_xlsx(
        self,
        company,
        anchor_date,
        preview=None,
        rounding=2,
        state_filter="posted",
        filters="",
        generated_at=None,
    ):
        self.ensure_one()
        self._check_export_context()
        self._check_preview_token(preview)
        gate = self.assert_gate(company, anchor_date, target="XLSX export", posted_only=(state_filter == "posted"))
        if preview is None:
            preview = self.preview_data(company, anchor_date, rounding=rounding, state_filter=state_filter, filters=filters)
        stamp = generated_at or fields.Datetime.now()
        preview_header = self._header_lines(
            company, anchor_date, preview["anchor_period"], rounding, state_filter, stamp, self.env.user
        ) + list(preview.get("extra_header_lines") or [])
        preview = dict(preview, header=preview_header)
        xlsx_bytes = self._render_xlsx_bytes(company, preview, stamp)
        xlsx_hash = hashlib.sha256(xlsx_bytes).hexdigest()
        snapshot_json = json.dumps(preview["snapshot"], sort_keys=True, default=str)
        log = self.env["report.definition.export"].create(
            {
                "definition_id": self.id,
                "company_id": company.id,
                "version_number": self.current_version,
                "version_hash": self.content_hash,
                "anchor_date": anchor_date,
                "anchor_period_start": preview["anchor_period"]["date_from"],
                "anchor_period_end": preview["anchor_period"]["date_to"],
                "column_specs": json.dumps(preview["snapshot"]["columns"], sort_keys=True, default=str),
                "state_filter": state_filter,
                "filters": filters or "",
                "rounding": rounding,
                "user_id": self.env.user.id,
                "generated_at": stamp,
                "output_xlsx_hash": xlsx_hash,
                "tie_out_result": json.dumps(
                    {"passed": gate["passed"], "guards": gate["guards"]}, sort_keys=True, default=str
                ),
                "snapshot_json": snapshot_json,
                "xlsx_data": base64.b64encode(xlsx_bytes),
            }
        )
        return {"export_id": log.id, "hash": xlsx_hash, "content": xlsx_bytes, "header": preview_header, "gate": gate}

    def rerender_export(self, export_id):
        """Re-render an issued export with its stored timestamp; the figures and hash must reproduce."""
        self.ensure_one()
        log = self.env["report.definition.export"].browse(export_id)
        if log.definition_id != self:
            raise UserError("The export log does not belong to this definition.")
        if log.version_number != self.current_version or log.version_hash != self.content_hash:
            raise UserError("Cannot re-render an issued version after the definition changed; export a new version instead.")
        anchor = log.anchor_date
        preview = self.preview_data(
            log.company_id, anchor, rounding=log.rounding, state_filter=log.state_filter, filters=log.filters
        )
        result = {}
        if log.output_pdf_hash:
            pdf = self.render_pdf(
                log.company_id,
                anchor,
                preview=preview,
                rounding=log.rounding,
                state_filter=log.state_filter,
                filters=log.filters,
                generated_at=log.generated_at,
            )
            if pdf["hash"] != log.output_pdf_hash:
                raise UserError("Re-render hash mismatch for the issued PDF export.")
            result["pdf_hash"] = pdf["hash"]
        if log.output_xlsx_hash:
            xlsx = self.render_xlsx(
                log.company_id,
                anchor,
                preview=preview,
                rounding=log.rounding,
                state_filter=log.state_filter,
                filters=log.filters,
                generated_at=log.generated_at,
            )
            if xlsx["hash"] != log.output_xlsx_hash:
                raise UserError("Re-render hash mismatch for the issued XLSX export.")
            result["xlsx_hash"] = xlsx["hash"]
        return result
