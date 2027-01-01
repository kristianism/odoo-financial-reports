# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Certification records: a stored, reproducible hash of the figures as issued."""

import hashlib
import json
from decimal import Decimal

from odoo import api, fields, models

from .report_financial_balance import quantize


def canonical_hash(payload):
    """Deterministic sha256 of a canonical JSON payload, independent of dict ordering."""
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class ReportCertification(models.Model):
    _name = "report.certification"
    _description = "Financial report certification"
    _order = "id desc"

    name = fields.Char(compute="_compute_name", store=True)
    report_type = fields.Selection(
        selection=[
            ("trial_balance", "Trial Balance"),
            ("general_ledger", "General Ledger"),
            ("journal_ledger", "Journal Ledger"),
        ],
        required=True,
        string="Report",
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    date_from = fields.Date(required=True, string="Date from")
    date_to = fields.Date(required=True, string="Date to")
    posted_only = fields.Boolean(default=True, string="Posted only")
    content_hash = fields.Char(required=True, size=64, string="Content hash")
    line_count = fields.Integer(default=0, string="Lines")
    total_debit = fields.Monetary(currency_field="currency_id", string="Total debits")
    total_credit = fields.Monetary(currency_field="currency_id", string="Total credits")
    currency_id = fields.Many2one("res.currency", compute="_compute_currency", store=False)
    user_id = fields.Many2one(
        "res.users", default=lambda self: self.env.user, string="Certified by"
    )

    @api.depends("report_type", "company_id", "date_from", "date_to")
    def _compute_name(self):
        labels = dict(self._fields["report_type"].selection)
        for cert in self:
            cert.name = "{} {} {} … {}".format(
                labels.get(cert.report_type, cert.report_type or "Report"),
                cert.company_id.display_name or "",
                cert.date_from or "",
                cert.date_to or "",
            ).strip()

    @api.depends("company_id")
    def _compute_currency(self):
        for cert in self:
            cert.currency_id = cert.company_id.currency_id

    @api.model
    def _turnover_totals(self, options):
        service = self.env["report.financial.balance"]
        account_turnover = service.get_account_turnover(options)
        debit = sum((t["debit"] for t in account_turnover.values()), Decimal("0"))
        credit = sum((t["credit"] for t in account_turnover.values()), Decimal("0"))
        return quantize(debit), quantize(credit), account_turnover

    @api.model
    def _create_certificate(self, report_type, options, payload_rows, total_debit, total_credit):
        payload = {
            "report_type": report_type,
            "company_id": options.company_id.id,
            "date_from": str(options.date_from),
            "date_to": str(options.date_to),
            "posted_only": bool(options.posted_only),
            "rows": payload_rows,
        }
        return self.create(
            {
                "report_type": report_type,
                "company_id": options.company_id.id,
                "date_from": options.date_from,
                "date_to": options.date_to,
                "posted_only": options.posted_only,
                "content_hash": canonical_hash(payload),
                "line_count": len(payload_rows),
                "total_debit": float(total_debit),
                "total_credit": float(total_credit),
                "user_id": self.env.user.id,
            }
        )

    @api.model
    def certify_general_ledger(self, options):
        """Certify the wrapped OCA general ledger movement against the trial balance movement."""
        service = self.env["report.financial.balance"]
        total_debit, total_credit, _turnover = self._turnover_totals(options)
        rows = service.get_account_balances(options)
        payload_rows = sorted(
            [[r["code"], r["account_type"], f"{r['movement']:.2f}"] for r in rows],
            key=lambda r: (r[0], r[1]),
        )
        assertion = self.env["report.assertion"].check(
            "General ledger movement ties to trial balance movement",
            "ledger turnover",
            float(total_debit),
            float(total_credit),
            company_id=options.company_id.id,
            date_from=options.date_from,
            date_to=options.date_to,
        )
        self.env["report.assertion"].require_pass(assertion)
        return self._create_certificate("general_ledger", options, payload_rows, total_debit, total_credit)

    @api.model
    def certify_journal_ledger(self, options):
        """Certify the wrapped OCA journal ledger movement against the trial balance movement."""
        service = self.env["report.financial.balance"]
        tb_debit, tb_credit, _turnover = self._turnover_totals(options)
        journals = service.get_journal_turnover(options)
        journal_debit = quantize(sum((j["debit"] for j in journals), Decimal("0")))
        journal_credit = quantize(sum((j["credit"] for j in journals), Decimal("0")))
        payload_rows = sorted(
            [[j["code"], f"{j['debit']:.2f}", f"{j['credit']:.2f}"] for j in journals],
            key=lambda r: r[0],
        )
        assertion = self.env["report.assertion"].check(
            "Journal ledger movement ties to trial balance movement",
            "ledger turnover",
            float(tb_debit),
            float(journal_debit),
            company_id=options.company_id.id,
            date_from=options.date_from,
            date_to=options.date_to,
        )
        credit_assertion = self.env["report.assertion"].check(
            "Journal ledger credit movement ties to trial balance movement",
            "ledger turnover",
            float(tb_credit),
            float(journal_credit),
            company_id=options.company_id.id,
            date_from=options.date_from,
            date_to=options.date_to,
        )
        self.env["report.assertion"].require_pass(assertion | credit_assertion)
        return self._create_certificate(
            "journal_ledger", options, payload_rows, journal_debit, journal_credit
        )
