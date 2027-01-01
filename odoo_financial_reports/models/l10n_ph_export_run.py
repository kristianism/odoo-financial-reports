# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Append-only PH export run records, reproducible file hashes and quarter lock state."""

import hashlib

from odoo import api, fields, models
from odoo.exceptions import UserError


class L10nPhPeriodLock(models.Model):
    _name = "l10n_ph.period.lock"
    _description = "PH filing period lock state"
    _order = "company_id, date_from desc, id desc"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    period_type = fields.Selection(
        selection=[("month", "Month"), ("quarter", "Quarter")], required=True, default="quarter"
    )
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    locked = fields.Boolean(default=False, string="Locked")
    locked_by_id = fields.Many2one("res.users", readonly=True)
    locked_at = fields.Datetime(readonly=True)

    _sql_constraints = [
        (
            "company_period_uniq",
            "unique(company_id, period_type, date_from, date_to)",
            "One lock record per company and period.",
        )
    ]

    def action_lock(self):
        for record in self:
            record.write({"locked": True, "locked_by_id": self.env.user.id, "locked_at": fields.Datetime.now()})
        return True

    def action_unlock(self):
        for record in self:
            record.write({"locked": False, "locked_by_id": False, "locked_at": False})
        return True

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for record in self:
            if record.date_from > record.date_to:
                raise UserError("The lock period start must not be later than the period end.")


class L10nPhExportRun(models.Model):
    _name = "l10n_ph.export.run"
    _description = "PH export run record (append-only)"
    _order = "company_id, filing_type, period_start, version desc, id desc"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    filing_type = fields.Char(required=True, index=True)
    schema_version = fields.Char(required=True)
    period_start = fields.Date(required=True)
    period_end = fields.Date(required=True)
    version = fields.Integer(required=True, default=1)
    control_total = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    assertion_result = fields.Text(string="Assertion result", default="pass")
    file_hash = fields.Char(required=True, string="SHA-256")
    file_name = fields.Char()
    generated_by_id = fields.Many2one("res.users", required=True, readonly=True)
    generated_at = fields.Datetime(required=True, readonly=True)
    period_locked = fields.Boolean(readonly=True, string="Generated while period locked")
    content_snapshot = fields.Text(readonly=True, string="Content snapshot")

    _sql_constraints = [
        (
            "filing_period_version_uniq",
            "unique(company_id, filing_type, period_start, period_end, version)",
            "Export run versions are unique per filing type and period.",
        )
    ]

    @api.model
    def compute_hash(self, content):
        if isinstance(content, str):
            content = content.encode("utf-8")
        return hashlib.sha256(content or b"").hexdigest()

    def verify_content(self, content):
        """Recompute the stored hash from re-rendered content."""
        self.ensure_one()
        return self.compute_hash(content) == self.file_hash

    @api.model
    def register(
        self,
        company,
        filing_type,
        schema_version,
        period_start,
        period_end,
        content,
        control_total=0.0,
        assertion_result="pass",
        file_name=False,
    ):
        """Create the next append-only version for a filing period; never edits a previous run."""
        domain = [
            ("company_id", "=", company.id),
            ("filing_type", "=", filing_type),
            ("period_start", "=", period_start),
            ("period_end", "=", period_end),
        ]
        previous = self.search(domain, order="version desc", limit=1)
        version = (previous.version or 0) + 1
        lock = self.env["l10n_ph.period.lock"].search(
            [
                ("company_id", "=", company.id),
                ("period_type", "=", "quarter"),
                ("date_from", "=", period_start),
                ("date_to", "=", period_end),
            ],
            limit=1,
        )
        file_hash = self.compute_hash(content)
        snapshot = content.decode("utf-8", "replace") if isinstance(content, bytes) else str(content or "")
        return self.create(
            {
                "company_id": company.id,
                "filing_type": filing_type,
                "schema_version": schema_version,
                "period_start": period_start,
                "period_end": period_end,
                "version": version,
                "control_total": control_total,
                "assertion_result": assertion_result,
                "file_hash": file_hash,
                "file_name": file_name or False,
                "generated_by_id": self.env.user.id,
                "generated_at": fields.Datetime.now(),
                "period_locked": bool(lock and lock.locked),
                "content_snapshot": snapshot,
            }
        )

    def write(self, values):
        raise UserError("Export run records are append-only; register a new version instead.")

    def unlink(self):
        raise UserError("Export run records are append-only and cannot be deleted.")
