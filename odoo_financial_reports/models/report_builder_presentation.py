# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Row visibility rules, half-centavo zero threshold and whole-peso presentation."""

from decimal import ROUND_HALF_UP, Decimal

from odoo import fields, models

HALF_CENTAVO = Decimal("0.005")


class ReportDefinitionPresentation(models.Model):
    _inherit = "report.definition"

    hide_zero_rows = fields.Boolean(default=False, string="Hide zero rows")
    presentation_rounding = fields.Selection(
        selection=[("centavos", "Centavos"), ("whole_peso", "Whole pesos")],
        default="centavos",
        required=True,
        string="Presentation rounding",
    )

    def _effectively_zero(self, value):
        return abs(Decimal(str(value or 0))) < HALF_CENTAVO

    def present_amount(self, value, rounding=2):
        quantum = Decimal("1").scaleb(-int(rounding or 0))
        return float(Decimal(str(value or 0)).quantize(quantum, rounding=ROUND_HALF_UP))

    def _row_scope_account_ids(self, company, row, seen=None):
        seen = seen or set()
        if row.id in seen:
            return set()
        seen.add(row.id)
        if row.row_type == "data":
            return self._row_account_ids(row, company)
        keys = []
        if row.row_type == "subtotal":
            keys = [part.strip() for part in (row.subtotal_keys or "").split(",") if part.strip()]
        elif row.row_type == "formula":
            from .report_builder_row import parse_formula  # noqa: PLC0415

            _tokens, keys = parse_formula(row.formula)
        accounts = set()
        row_by_key = {item.key: item for item in self.row_ids}
        for key in keys:
            target = row_by_key.get(key)
            if target:
                accounts |= self._row_scope_account_ids(company, target, seen)
        return accounts

    def _row_has_movement(self, company, row, windows, posted_only=True):
        accounts = self._row_scope_account_ids(company, row)
        if not accounts:
            return False
        states = ("posted",) if posted_only else ("posted", "draft")
        for start, end in windows:
            count = self.env["account.move.line"].search_count(
                [
                    ("company_id", "=", company.id),
                    ("parent_state", "in", states),
                    ("account_id", "in", list(accounts)),
                    ("date", ">=", start),
                    ("date", "<=", end),
                ],
                limit=1,
            )
            if count:
                return True
        return False

    def _hidden_row_keys(self, company, anchor_date, preview, posted_only=True):
        hidden = []
        columns = preview.get("columns") or []
        if not columns:
            return hidden
        referenced = set()
        for row in self.row_ids:
            if row.row_type == "subtotal":
                referenced |= {part.strip() for part in (row.subtotal_keys or "").split(",") if part.strip()}
            elif row.row_type == "formula":
                from .report_builder_row import parse_formula  # noqa: PLC0415

                _tokens, keys = parse_formula(row.formula)
                referenced |= set(keys)
        column_info = {col["key"]: col for col in self.resolve_columns(company, anchor_date, posted_only=posted_only)["columns"]}
        windows = [
            (col["date_from"], col["date_to"])
            for col in column_info.values()
            if col["date_from"] and col["date_to"]
        ]
        windows = [(start, end) for start, end in windows]
        from datetime import date as date_type

        parsed_windows = [(date_type.fromisoformat(start), date_type.fromisoformat(end)) for start, end in windows]
        for row in self.row_ids:
            if row.row_type in ("header", "note"):
                continue
            if not (self.hide_zero_rows or row.hide_when_zero):
                continue
            if row.note:
                continue
            if row.key in referenced:
                continue
            all_zero = True
            for column in preview["columns"]:
                if column["no_data"] or column["rows"] is None:
                    all_zero = False
                    break
                match = next((item for item in column["rows"] if item["key"] == row.key), None)
                if match is None or not self._effectively_zero(match.get("display")):
                    all_zero = False
                    break
            if not all_zero:
                continue
            if self._row_has_movement(company, row, parsed_windows, posted_only=posted_only):
                continue
            hidden.append(row.key)
        return hidden
