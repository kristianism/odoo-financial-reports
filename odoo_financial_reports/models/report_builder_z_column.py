# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Report definition columns: as-of or movement dates, relative to the company fiscal-year anchor."""

import calendar
from datetime import date

from odoo import api, fields, models
from odoo.exceptions import ValidationError


def _quote_year(day, years=1):
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(month=2, day=28, year=day.year - years)


def _fiscal_year_end(company, anchor_date):
    month = int(company.fiscalyear_last_month or 12)
    last_day = int(company.fiscalyear_last_day or calendar.monthrange(anchor_date.year, month)[1])
    last_day = min(last_day, calendar.monthrange(anchor_date.year, month)[1])
    fy_end = date(anchor_date.year, month, last_day)
    if anchor_date > fy_end:
        next_year = anchor_date.year + 1
        last_day = int(company.fiscalyear_last_day or calendar.monthrange(next_year, month)[1])
        last_day = min(last_day, calendar.monthrange(next_year, month)[1])
        fy_end = date(next_year, month, last_day)
    year = fy_end.year - 1
    start_month = month + 1
    start_year = year
    if start_month > 12:
        start_month = 1
        start_year = fy_end.year
    return date(start_year, start_month, 1), fy_end


class ReportDefinitionColumn(models.Model):
    _name = "report.definition.column"
    _description = "Financial report definition column"
    _order = "definition_id, sequence, id"

    definition_id = fields.Many2one("report.definition", required=True, ondelete="cascade", index=True)
    key = fields.Char(required=True)
    label = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    column_type = fields.Selection(
        selection=[
            ("as_of", "As of date"),
            ("opening", "Opening balance"),
            ("movement", "Movement period"),
            ("closing", "Closing balance"),
            ("budget", "Budget"),
        ],
        required=True,
        default="as_of",
    )
    date_mode = fields.Selection(
        selection=[("explicit", "Literal dates"), ("relative", "Relative to anchor period")],
        required=True,
        default="relative",
    )
    date_from = fields.Date(string="Literal start")
    date_to = fields.Date(string="Literal end")
    shift_years = fields.Integer(
        default=0,
        help="0 = anchor period, -1 = derived prior year from the same relative dates minus one year.",
    )
    is_prior_year = fields.Boolean(compute="_compute_is_prior_year", store=False)
    range_mode = fields.Selection(
        selection=[("single", "Single period"), ("monthly", "Monthly matrix"), ("quarterly", "Quarterly matrix")],
        default="single",
        required=True,
        string="Range expansion",
    )
    budget_source_id = fields.Many2one("report.budget.source", string="Budget source")

    _sql_constraints = [
        ("definition_column_key_uniq", "unique(definition_id, key)", "Column keys are unique within a definition.")
    ]

    @api.depends("shift_years")
    def _compute_is_prior_year(self):
        for column in self:
            column.is_prior_year = column.shift_years == -1

    @api.constrains(
        "definition_id",
        "key",
        "column_type",
        "date_mode",
        "date_from",
        "date_to",
        "shift_years",
        "range_mode",
        "budget_source_id",
    )
    def _check_column(self):
        for column in self:
            if column.column_type == "budget" and not column.budget_source_id:
                raise ValidationError(
                    "Budget column {} cannot be added without a declared budget source; declare a budget source first.".format(
                        column.key
                    )
                )
            if column.column_type != "budget" and column.budget_source_id:
                raise ValidationError("Only a budget column may reference a budget source (column {}).".format(column.key))
            if column.budget_source_id and column.budget_source_id.company_id and column.budget_source_id.company_id != column.definition_id.company_id:
                raise ValidationError("Budget source company must match the definition company.")
            if column.range_mode != "single" and column.column_type != "movement":
                raise ValidationError("Multi-range columns require movement semantics (column {}).".format(column.key))
            if column.date_mode == "explicit":
                if not (column.date_from and column.date_to):
                    raise ValidationError("Explicit column {} requires both a start date and an end date.".format(column.key))
                if column.date_from > column.date_to:
                    raise ValidationError(
                        "Column {}: literal date range start {} is after end {}.".format(
                            column.key, column.date_from, column.date_to
                        )
                    )
                if column.column_type == "as_of" and column.date_from != column.date_to:
                    raise ValidationError("As-of column {} requires a single point date.".format(column.key))
            else:
                if column.shift_years not in (0, -1):
                    raise ValidationError("Column {}: only anchor period (0) or derived prior year (-1) is supported.".format(column.key))
                if column.shift_years == -1 and column.column_type == "as_of":
                    pass

    def _resolve_dates(self, company, anchor_date):
        self.ensure_one()
        if self.date_mode == "explicit":
            start, end = self.date_from, self.date_to
            if self.shift_years == -1:
                start, end = _quote_year(start), _quote_year(end)
        else:
            fy_start, fy_end = _fiscal_year_end(company, anchor_date)
            if self.column_type == "as_of":
                start = end = anchor_date
            else:
                start, end = fy_start, fy_end
            if self.shift_years == -1:
                start, end = _quote_year(start), _quote_year(end)
        if start and end and start > end:
            raise ValidationError("Column {}: resolved date range start {} is after end {}.".format(self.key, start, end))
        return start, end


class ReportDefinitionColumns(models.Model):
    _inherit = "report.definition"

    column_ids = fields.One2many("report.definition.column", "definition_id", string="Columns")

    def _column_has_data(self, company, column, start, end, posted_only=True):
        states = ("posted",) if posted_only else ("posted", "draft")
        domain = [
            ("company_id", "=", company.id),
            ("parent_state", "in", states),
        ]
        if column.column_type in ("as_of", "opening", "closing"):
            domain.append(("date", "<=", end))
        else:
            domain += [("date", ">=", start), ("date", "<=", end)]
        return self.env["account.move.line"].search_count(domain, limit=1) > 0

    def _resolved_column_entry(self, company, column, key, label, column_type, start, end, posted_only, budget_source=False):
        from datetime import timedelta

        if column_type == "opening":
            point = start - timedelta(days=1)
            display_start = display_end = point
            exact = "opening at {}".format(point)
        elif column_type == "closing":
            display_start = display_end = end
            exact = "closing at {}".format(end)
        elif column_type == "as_of":
            display_start = display_end = end
            exact = "as of {}".format(end)
        elif column_type == "movement":
            display_start, display_end = start, end
            exact = "{} to {}".format(start, end)
        else:
            display_start, display_end = start, end
            exact = "budget from {}".format(budget_source.name if budget_source else "declared source")
        if budget_source:
            has_data = False
            flag = "Budget source declared: {}".format(budget_source.name)
        elif column_type == "opening":
            has_data = True
            flag = ""
        else:
            has_data = self._column_has_data(company, column, display_start, display_end, posted_only=posted_only)
            flag = "No data for source period" if not has_data else ""
        return {
            "key": key,
            "label": label,
            "column_type": column_type,
            "date_from": str(display_start) if display_start else False,
            "date_to": str(display_end) if display_end else False,
            "exact_dates": exact,
            "shift_years": column.shift_years,
            "is_prior_year": column.shift_years == -1,
            "no_data": not has_data,
            "flag": flag,
        }

    def _range_segments(self, column, start, end):
        from datetime import timedelta

        if column.range_mode == "monthly":
            cursor = start
            while cursor <= end:
                last_day = calendar.monthrange(cursor.year, cursor.month)[1]
                segment_end = min(end, date(cursor.year, cursor.month, last_day))
                yield "{}".format(cursor.strftime("%Y_%m")), cursor.strftime("%Y-%m"), cursor, segment_end
                cursor = segment_end + timedelta(days=1)
        else:
            cursor = start
            while cursor <= end:
                quarter = (cursor.month - 1) // 3 + 1
                last_month = quarter * 3
                last_day = calendar.monthrange(cursor.year, last_month)[1]
                segment_end = min(end, date(cursor.year, last_month, last_day))
                yield "{}Q{}".format(cursor.year, quarter), "{} Q{}".format(cursor.year, quarter), cursor, segment_end
                cursor = segment_end + timedelta(days=1)

    def resolve_columns(self, company, anchor_date, posted_only=True):
        self.ensure_one()
        fy_start, fy_end = _fiscal_year_end(company, anchor_date)
        resolved = []
        for column in self.column_ids.sorted(key=lambda item: (item.sequence, item.id)):
            start, end = column._resolve_dates(company, anchor_date)
            if column.column_type == "budget":
                resolved.append(
                    self._resolved_column_entry(
                        company, column, column.key, column.label, "budget", start, end, posted_only, budget_source=column.budget_source_id
                    )
                )
                continue
            if column.range_mode in ("monthly", "quarterly"):
                for suffix, label_suffix, segment_start, segment_end in self._range_segments(column, start, end):
                    resolved.append(
                        self._resolved_column_entry(
                            company,
                            column,
                            "{}_{}".format(column.key, suffix),
                            "{} {}".format(column.label, label_suffix),
                            "movement",
                            segment_start,
                            segment_end,
                            posted_only,
                        )
                    )
                continue
            resolved.append(
                self._resolved_column_entry(
                    company, column, column.key, column.label, column.column_type, start, end, posted_only
                )
            )
        return {
            "anchor_date": str(anchor_date),
            "anchor_period": {"date_from": str(fy_start), "date_to": str(fy_end)},
            "columns": resolved,
            "mixed_types": len({col["column_type"] for col in resolved}) > 1,
        }

    def column_additive_total(self, company, anchor_date):
        """Refuse adding as-of and movement columns in one additive total."""
        self.ensure_one()
        info = self.resolve_columns(company, anchor_date)
        if info["mixed_types"]:
            raise ValidationError(
                "Cannot sum as_of and movement columns in one additive total; they are different column semantics."
            )
        return info

    def resolve_matrix(self, company, anchor_date, posted_only=True, additive=False):
        """Resolve every column for every row; a column applies one semantics to all rows."""
        self.ensure_one()
        info = self.resolve_columns(company, anchor_date, posted_only=posted_only)
        if additive and info["mixed_types"]:
            raise ValidationError(
                "Cannot sum as_of and movement columns in one additive total; they are different column semantics."
            )
        rows = []
        for column in info["columns"]:
            if column["no_data"]:
                rows.append({"column": column, "values": None, "unassigned": []})
                continue
            if column["column_type"] in ("as_of", "opening", "closing"):
                amount_field = "closing"
                start_date = date(1900, 1, 1)
                end_date = date.fromisoformat(column["date_to"])
            else:
                amount_field = "movement"
                start_date = date.fromisoformat(column["date_from"])
                end_date = date.fromisoformat(column["date_to"])
            result = self.resolve_rows(
                company,
                start_date,
                end_date,
                amount_field=amount_field,
                posted_only=posted_only,
            )
            rows.append(
                {
                    "column": column,
                    "values": {row["key"]: row for row in result["rows"]},
                    "unassigned": result["unassigned"],
                    "excluded": result.get("excluded") or [],
                    "selected_raw": result["selected_raw"],
                }
            )
        return {
            "anchor_date": info["anchor_date"],
            "anchor_period": info["anchor_period"],
            "columns": info["columns"],
            "matrix": rows,
            "mixed_types": info["mixed_types"],
            "additive_total_allowed": not info["mixed_types"],
        }
