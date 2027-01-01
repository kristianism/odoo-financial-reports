# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Declarative PH filing export layout and generic fixed-width/delimited renderer with round-trip check."""

from odoo import api, fields, models
from odoo.exceptions import UserError


class L10nPhExportSchema(models.Model):
    _name = "l10n_ph.export.schema"
    _description = "PH export schema"
    _order = "filing_type, effective_date desc, version desc"

    name = fields.Char(required=True)
    filing_type = fields.Char(required=True, index=True)
    version = fields.Char(required=True)
    effective_date = fields.Date(required=True, default=fields.Date.context_today)
    active = fields.Boolean(default=True)
    delimiter = fields.Char(default="|", required=True)
    line_terminator = fields.Char(default="\\n", required=True, string="Line terminator")
    encoding = fields.Char(default="utf-8", required=True)
    record_prefix = fields.Char(default="", string="Record prefix")
    line_ids = fields.One2many("l10n_ph.export.schema.line", "schema_id", string="Columns")

    _sql_constraints = [
        (
            "filing_version_uniq",
            "unique(filing_type, version)",
            "A filing type has one schema per version.",
        )
    ]

    @api.model
    def resolve(self, filing_type, filing_date):
        schema = self.search(
            [
                ("filing_type", "=", filing_type),
                ("active", "=", True),
                ("effective_date", "<=", filing_date),
            ],
            order="effective_date desc, version desc",
            limit=1,
        )
        if not schema:
            raise UserError("No active export schema for {} on {}.".format(filing_type, filing_date))
        return schema

    def _terminator(self):
        self.ensure_one()
        raw = self.line_terminator or "\\n"
        return {"\\n": "\n", "\\r\\n": "\r\n", "\\t": "\t"}.get(raw, raw)


class L10nPhExportSchemaLine(models.Model):
    _name = "l10n_ph.export.schema.line"
    _description = "PH export schema column"
    _order = "schema_id, sequence, id"

    schema_id = fields.Many2one("l10n_ph.export.schema", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    field_path = fields.Char(required=True, help="Dotted path into a row, for example record.tin.")
    label = fields.Char(required=True)
    max_length = fields.Integer()
    padding = fields.Char(default=" ", help="Pad character used when the value is shorter than max length.")
    alignment = fields.Selection(selection=[("left", "Left"), ("right", "Right")], default="left")
    required = fields.Boolean(default=False)
    transform = fields.Selection(
        selection=[("none", "None"), ("upper", "Uppercase"), ("strip", "Trim"), ("numeric", "Digits only")],
        default="none",
    )
    default_value = fields.Char(string="Default")


class L10nPhExportRenderer(models.AbstractModel):
    _name = "l10n_ph.export.renderer"
    _description = "Generic PH export renderer and round-trip verifier"

    @api.model
    def _lookup(self, row, path):
        value = row
        for part in (path or "").split("."):
            if isinstance(value, dict) and part in value:
                value = value[part]
            else:
                return None
        return value

    @api.model
    def _cell(self, line, row):
        value = self._lookup(row, line.field_path)
        if value is None or value is False:
            value = line.default_value or ""
        text = str(value)
        transform = line.transform or "none"
        if transform == "upper":
            text = text.upper()
        elif transform == "strip":
            text = text.strip()
        elif transform == "numeric":
            text = "".join(ch for ch in text if ch.isdigit())
        if line.required and not text:
            raise UserError("Export blocked: column {} ({} ) is required.".format(line.label, line.field_path))
        if line.max_length:
            if len(text) > line.max_length:
                raise UserError(
                    "Export blocked: column {} ({}) value is longer than the {} character maximum.".format(
                        line.label, line.field_path, line.max_length
                    )
                )
            pad = line.padding if line.padding is not None else " "
            if line.alignment == "right":
                if (pad or " ") == "0" and text.startswith("-"):
                    text = "-" + text[1:].rjust(max(line.max_length - 1, 0), "0")
                else:
                    text = text.rjust(line.max_length, pad or " ")
            else:
                text = text.ljust(line.max_length, pad or " ")
        return text

    @api.model
    def _prepare(self, schema, rows):
        lines = schema.line_ids.sorted(key=lambda line: (line.sequence, line.id))
        prepared = []
        for row_number, row in enumerate(rows, start=1):
            try:
                prepared.append([self._cell(line, row) for line in lines])
            except UserError as exc:
                raise UserError("Row {}: {}".format(row_number, exc.args[0])) from exc
        return lines, prepared

    @api.model
    def render(self, schema, rows):
        lines, prepared = self._prepare(schema, rows)
        terminator = schema._terminator()
        prefix = schema.record_prefix or ""
        text = "".join(prefix + schema.delimiter.join(cells) + terminator for cells in prepared)
        self.verify_round_trip(text, schema, rows)
        return text

    @api.model
    def verify_round_trip(self, text, schema, rows):
        lines, expected_rows = self._prepare(schema, rows)
        terminator = schema._terminator()
        prefix = schema.record_prefix or ""
        raw_lines = text.split(terminator)
        if raw_lines and raw_lines[-1] == "":
            raw_lines.pop()
        if len(raw_lines) != len(expected_rows):
            raise UserError(
                "Round-trip mismatch: expected {} rows, read {}.".format(len(expected_rows), len(raw_lines))
            )
        for row_number, (raw_line, expected) in enumerate(zip(raw_lines, expected_rows), start=1):
            if prefix and not raw_line.startswith(prefix):
                raise UserError(
                    "Round-trip mismatch at row {}, record prefix: expected {!r}, read {!r}.".format(
                        row_number, prefix, raw_line[: len(prefix)]
                    )
                )
            cells = raw_line[len(prefix) :].split(schema.delimiter)
            if len(cells) != len(lines):
                raise UserError(
                    "Round-trip mismatch at row {}: expected {} columns, read {}.".format(
                        row_number, len(lines), len(cells)
                    )
                )
            for column_number, (line, expected_cell, read_cell) in enumerate(zip(lines, expected, cells), start=1):
                if read_cell != expected_cell:
                    raise UserError(
                        "Round-trip mismatch at row {}, column {} ({}): expected {!r}, read {!r}.".format(
                            row_number, column_number, line.label, expected_cell, read_cell
                        )
                    )
        return True
