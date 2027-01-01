# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Chart-independent equity class mapping by account group.

Equity accounts are classified by the account group configured for the company, falling back to the
account type (equity_unaffected to retained earnings, equity to other equity). No account code or
database identifier is referenced by the module data.
"""

from odoo import api, fields, models
from odoo.exceptions import ValidationError

EQUITY_CLASSES = [
    ("share_capital", "Share capital"),
    ("share_premium", "Share premium"),
    ("retained_earnings", "Retained earnings"),
    ("other_equity", "Other equity"),
]


class ReportEquityClassification(models.Model):
    _name = "report.equity.classification"
    _description = "Equity classification by account group"
    _order = "company_id, classification, id"

    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    account_group_id = fields.Many2one("account.group", required=True, string="Account group")
    classification = fields.Selection(EQUITY_CLASSES, required=True, string="Equity class")
    active = fields.Boolean(default=True)

    @api.constrains("company_id", "account_group_id")
    def _check_unique_group(self):
        for record in self:
            duplicates = self.search_count(
                [
                    ("company_id", "=", record.company_id.id),
                    ("account_group_id", "=", record.account_group_id.id),
                    ("active", "=", True),
                    ("id", "!=", record.id),
                ]
            )
            if duplicates:
                raise ValidationError("Each account group maps to one equity class per company.")

    @api.model
    def classify_row(self, company, row):
        """Classify an account balance row of a company by its account.group, then by account type."""
        group_id = row.get("group_id")
        if group_id:
            mapping = self.search(
                [
                    ("company_id", "=", company.id),
                    ("account_group_id", "=", group_id),
                    ("active", "=", True),
                ],
                limit=1,
            )
            if mapping:
                return mapping.classification
        if row.get("account_type") == "equity_unaffected":
            return "retained_earnings"
        return "other_equity"
