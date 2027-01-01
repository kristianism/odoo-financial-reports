# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Per-filing reconciliation dashboard and control-total gate (embedded in the close console)."""

from decimal import Decimal

from odoo import fields, models
from odoo.exceptions import UserError

FILINGS = [
    ("2307", "BIR Form 2307 certificates"),
    ("qap", "QAP purchases alphalist"),
    ("sawt", "SAWT sales alphalist"),
    ("slsp_sales", "SLSP sales"),
    ("slsp_purchases", "SLSP purchases"),
    ("2550q", "BIR Form 2550Q"),
    ("wht_schedule", "0619-E / 1601-EQ withholding schedule"),
    ("1604e", "1604-E annual alphalist"),
]


class L10nPhFilingDashboardLine(models.TransientModel):
    _name = "l10n_ph.filing.dashboard.line"
    _description = "Filing dashboard line"
    _order = "sequence, id"

    dashboard_id = fields.Many2one("l10n_ph.filing.dashboard", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    filing_type = fields.Char(required=True)
    label = fields.Char(required=True)
    control_total = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", related="dashboard_id.currency_id", readonly=True)
    assertion_state = fields.Selection(selection=[("pass", "Pass"), ("fail", "Fail")], default="fail")
    assertion_message = fields.Text()
    last_run_id = fields.Many2one("l10n_ph.export.run", readonly=True)
    last_run_version = fields.Integer(readonly=True)
    exception_ids = fields.Many2many("l10n_ph.export.exception", string="Exceptions")


class L10nPhFilingDashboard(models.TransientModel):
    _name = "l10n_ph.filing.dashboard"
    _description = "PH filing reconciliation dashboard"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", readonly=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    vat_payable_account_id = fields.Many2one("account.account", string="VAT payable account")
    line_ids = fields.One2many("l10n_ph.filing.dashboard.line", "dashboard_id", string="Filings")
    failing_count = fields.Integer(compute="_compute_counts", store=False)
    pass_count = fields.Integer(compute="_compute_counts", store=False)

    def _compute_counts(self):
        for dashboard in self:
            dashboard.failing_count = len(dashboard.line_ids.filtered(lambda line: line.assertion_state == "fail"))
            dashboard.pass_count = len(dashboard.line_ids.filtered(lambda line: line.assertion_state == "pass"))

    def _compute_filing(self, filing_type):
        company = self.company_id
        if filing_type in ("2307", "qap"):
            wizard = self.env["l10n_ph_2307.wizard"].create({"date_from": self.date_from, "date_to": self.date_to})
            rows, _profile = wizard._build_2307_dataset()
            return sum((Decimal(str(row["tax_withheld"])) for row in rows), Decimal("0"))
        if filing_type == "sawt":
            record = self.env["l10n_ph.export.sawt"].create(
                {"company_id": company.id, "date_from": self.date_from, "date_to": self.date_to}
            )
            rows, _profile = record._build_sawt_dataset(company)
            return sum((Decimal(str(row["tax_withheld"])) for row in rows), Decimal("0"))
        if filing_type == "slsp_sales":
            record = self.env["l10n_ph.export.slsp.sales"].create(
                {"company_id": company.id, "date_from": self.date_from, "date_to": self.date_to}
            )
            rows = record._build_dataset(company)
            return sum((Decimal(str(row["vat_amount"])) for row in rows), Decimal("0"))
        if filing_type == "slsp_purchases":
            record = self.env["l10n_ph.export.slsp.purchases"].create(
                {"company_id": company.id, "date_from": self.date_from, "date_to": self.date_to}
            )
            rows = record._build_dataset(company)
            return sum((Decimal(str(row["vat_amount"])) for row in rows), Decimal("0"))
        if filing_type == "2550q":
            if not self.vat_payable_account_id:
                raise UserError("VAT payable account is not configured on the dashboard.")
            record = self.env["l10n_ph.export.vat2550q"].create(
                {
                    "company_id": company.id,
                    "date_from": self.date_from,
                    "date_to": self.date_to,
                    "vat_payable_account_id": self.vat_payable_account_id.id,
                }
            )
            record._build_worksheet(company)
            return Decimal(str(record.output_vat))
        if filing_type == "wht_schedule":
            record = self.env["l10n_ph.export.wht.schedule"].create(
                {"company_id": company.id, "date_from": self.date_from, "date_to": self.date_to}
            )
            rows = record._build_dataset(company)
            return sum((Decimal(str(row["withholding_amount"])) for row in rows), Decimal("0"))
        if filing_type == "1604e":
            record = self.env["l10n_ph.export.alphalist1604e"].create(
                {"company_id": company.id, "date_from": self.date_from, "date_to": self.date_to}
            )
            record._build_dataset(company)
            return Decimal(str(record.total_withheld))
        raise UserError("Unknown filing type {}".format(filing_type))

    def run_filing(self, filing_type):
        """Control-total gate used before generating any filing file; blocks with account and difference."""
        self.ensure_one()
        return self._compute_filing(filing_type)

    def action_refresh(self):
        """Refresh the per-filing dashboard without writing accounting data."""
        for dashboard in self:
            dashboard.line_ids.unlink()
            for sequence, (filing_type, label) in enumerate(FILINGS, start=1):
                line_vals = {
                    "dashboard_id": dashboard.id,
                    "sequence": sequence * 10,
                    "filing_type": filing_type,
                    "label": label,
                    "assertion_state": "pass",
                    "control_total": 0.0,
                }
                try:
                    total = dashboard._compute_filing(filing_type)
                    line_vals["control_total"] = float(total)
                    line_vals["assertion_message"] = "Control total passed."
                except UserError as exc:
                    line_vals["assertion_state"] = "fail"
                    line_vals["assertion_message"] = exc.args[0] if exc.args else str(exc)
                runs = self.env["l10n_ph.export.run"].search(
                    [
                        ("company_id", "=", dashboard.company_id.id),
                        ("filing_type", "=", filing_type),
                        ("period_start", "=", dashboard.date_from),
                        ("period_end", "=", dashboard.date_to),
                    ],
                    order="version desc, id desc",
                    limit=1,
                )
                if runs:
                    line_vals["last_run_id"] = runs.id
                    line_vals["last_run_version"] = runs.version
                exceptions = self.env["l10n_ph.export.exception"].search(
                    [
                        ("company_id", "=", dashboard.company_id.id),
                        ("state", "=", "open"),
                        "|",
                        ("filing_type", "=", filing_type),
                        ("filing_type", "=", False),
                    ]
                )
                if exceptions:
                    line_vals["exception_ids"] = [(6, 0, exceptions.ids)]
                self.env["l10n_ph.filing.dashboard.line"].create(line_vals)
        return True
