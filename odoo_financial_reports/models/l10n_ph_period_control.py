# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""PH period control (carry-forward inputs and prior version) and prior-version comparison."""

import json
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from odoo import fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class L10nPhPeriodControl(models.Model):
    _name = "l10n_ph.period.control"
    _description = "PH quarterly period control (carry-forward and prior version)"
    _order = "company_id, date_from desc, id desc"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    excess_input_vat_carried = fields.Monetary(readonly=True, string="Excess input VAT carried")
    tax_credits = fields.Monetary(readonly=True, string="Tax credits carried")
    prior_version_filed = fields.Integer(readonly=True, string="Prior version filed")
    prior_run_id = fields.Many2one("l10n_ph.export.run", readonly=True, string="Prior run")
    last_computed_at = fields.Datetime(readonly=True)
    last_computed_by_id = fields.Many2one("res.users", readonly=True)

    _sql_constraints = [
        ("company_period_control_uniq", "unique(company_id, date_from, date_to)", "One control record per company and quarter.")
    ]

    def _posted_totals(self, company, start, end):
        output_vat = Decimal("0")
        input_vat = Decimal("0")
        lines = self.env["account.move.line"].search(
            [
                ("company_id", "=", company.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", start),
                ("date", "<=", end),
                ("move_id.move_type", "in", ("out_invoice", "out_refund", "in_invoice", "in_refund")),
                ("tax_line_id", "!=", False),
            ]
        )
        for line in lines:
            classification = self.env["report.tax.classification"].search(
                [("tax_id", "=", line.tax_line_id.id)], limit=1
            )
            if not classification or classification.vat_classification != "taxable":
                continue
            if line.move_id.move_type in ("out_invoice", "out_refund"):
                output_vat += quantize(abs(line.balance))
            else:
                input_vat += quantize(abs(line.balance))
        return output_vat, input_vat

    def _compute_values(self):
        self.ensure_one()
        prev_end = self.date_from - timedelta(days=1)
        month = self.date_from.month - 3
        year = self.date_from.year
        if month <= 0:
            month += 12
            year -= 1
        prev_start = date(year, month, 1)
        prev_output, prev_input = self._posted_totals(self.company_id, prev_start, prev_end)
        excess = max(prev_input - prev_output, Decimal("0"))
        previous_control = self.search(
            [
                ("company_id", "=", self.company_id.id),
                ("date_from", "=", prev_start),
                ("date_to", "=", prev_end),
            ],
            limit=1,
        )
        credits = quantize(previous_control.tax_credits) if previous_control else Decimal("0")
        runs = self.env["l10n_ph.export.run"].search(
            [
                ("company_id", "=", self.company_id.id),
                ("filing_type", "in", ("2550q", "vat2550q")),
                ("period_start", "=", self.date_from),
                ("period_end", "=", self.date_to),
            ],
            order="version desc, id desc",
        )
        return {
            "excess_input_vat_carried": float(excess),
            "tax_credits": float(credits),
            "prior_version_filed": runs[:1].version if runs else 0,
            "prior_run_id": runs[:1].id if runs else False,
        }

    def action_compute(self):
        for control in self:
            control.write(control._compute_values())
            control.write(
                {
                    "last_computed_at": fields.Datetime.now(),
                    "last_computed_by_id": self.env.user.id,
                }
            )
        return True

    def action_reopen(self):
        """Recompute the control from posted data; stored export runs are never changed."""
        return self.action_compute()

    def tie_check(self):
        for control in self:
            values = control._compute_values()
            for field_name, expected in values.items():
                if field_name == "prior_run_id":
                    continue
                stored = control[field_name]
                if field_name in ("excess_input_vat_carried", "tax_credits"):
                    same = abs(quantize(stored) - quantize(expected)) == 0
                else:
                    same = stored == expected
                if not same:
                    raise UserError(
                        "Period control tie failed for {}: {} stored {} versus recomputed {}.".format(
                            field_name, control.date_from, stored, expected
                        )
                    )
        return True


class L10nPhExportVersionCompareLine(models.TransientModel):
    _name = "l10n_ph.export.version.compare.line"
    _description = "Prior-version comparison line"
    _order = "document, field_name, id"

    compare_id = fields.Many2one("l10n_ph.export.version.compare", required=True, ondelete="cascade", index=True)
    document = fields.Char(string="Document / key")
    field_name = fields.Char(string="Field / line")
    prior_value = fields.Float()
    current_value = fields.Float()
    delta = fields.Float()


class L10nPhExportVersionCompare(models.TransientModel):
    _name = "l10n_ph.export.version.compare"
    _description = "Compare two export versions line by line"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    filing_type = fields.Char(required=True)
    period_start = fields.Date(required=True)
    period_end = fields.Date(required=True)
    prior_run_id = fields.Many2one("l10n_ph.export.run", readonly=True)
    current_run_id = fields.Many2one("l10n_ph.export.run", readonly=True)
    line_ids = fields.One2many("l10n_ph.export.version.compare.line", "compare_id", string="Deltas")
    tie_summary = fields.Text(readonly=True)

    def _parse(self, run):
        text = run.content_snapshot or ""
        try:
            data = json.loads(text)
        except Exception:
            data = None
        if isinstance(data, list):
            result = {}
            for item in data:
                if isinstance(item, dict):
                    doc = str(item.get("document") or item.get("name") or item.get("id") or "")
                    result[doc] = item
            return result
        return None

    def action_compare(self):
        for compare in self:
            prior = compare.prior_run_id
            current = compare.current_run_id
            if not (prior and current):
                runs = self.env["l10n_ph.export.run"].search(
                    [
                        ("company_id", "=", compare.company_id.id),
                        ("filing_type", "=", compare.filing_type),
                        ("period_start", "=", compare.period_start),
                        ("period_end", "=", compare.period_end),
                    ],
                    order="version desc, id desc",
                    limit=2,
                )
                if len(runs) < 2:
                    raise UserError("At least two export versions are needed for comparison.")
                current = runs[0]
                prior = runs[1]
            compare.write({"prior_run_id": prior.id, "current_run_id": current.id})
            prior_data = compare._parse(prior)
            current_data = compare._parse(current)
            if prior_data is not None and current_data is not None:
                documents = sorted(set(prior_data) | set(current_data))
                for document in documents:
                    before = prior_data.get(document, {})
                    after = current_data.get(document, {})
                    numeric_keys = sorted(
                        {
                            key
                            for key, value in list(before.items()) + list(after.items())
                            if isinstance(value, (int, float)) and not isinstance(value, bool)
                        }
                    )
                    for key in numeric_keys:
                        prior_value = float(before.get(key, 0.0) or 0.0)
                        current_value = float(after.get(key, 0.0) or 0.0)
                        delta = current_value - prior_value
                        if delta != 0:
                            self.env["l10n_ph.export.version.compare.line"].create(
                                {
                                    "compare_id": compare.id,
                                    "document": document,
                                    "field_name": key,
                                    "prior_value": prior_value,
                                    "current_value": current_value,
                                    "delta": delta,
                                }
                            )
            else:
                prior_lines = set((prior.content_snapshot or "").splitlines())
                current_lines = set((current.content_snapshot or "").splitlines())
                for index, line in enumerate(sorted(prior_lines - current_lines), start=1):
                    self.env["l10n_ph.export.version.compare.line"].create(
                        {"compare_id": compare.id, "document": "prior", "field_name": line, "prior_value": 1.0, "current_value": 0.0, "delta": -1.0}
                    )
                for line in sorted(current_lines - prior_lines):
                    self.env["l10n_ph.export.version.compare.line"].create(
                        {"compare_id": compare.id, "document": "current", "field_name": line, "prior_value": 0.0, "current_value": 1.0, "delta": 1.0}
                    )
            changed_documents = sorted({line.document for line in compare.line_ids if line.document})
            compare.tie_summary = "Compared version {} against version {} for {} ({} to {}); {} changed lines in documents: {}.".format(
                prior.version,
                current.version,
                compare.filing_type,
                compare.period_start,
                compare.period_end,
                len(compare.line_ids),
                ", ".join(changed_documents) or "none",
            )
        return True
