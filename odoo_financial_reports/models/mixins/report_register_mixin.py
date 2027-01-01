# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Schedule register base: company, source document link, GL tie account, period and as-of date."""

from odoo import fields, models


class ReportRegisterMixin(models.AbstractModel):
    """Shared register fields: company, source document link, GL tie account and period."""

    _name = "report.register.mixin"
    _description = "Schedule register base"

    name = fields.Char(required=True, string="Reference")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    source_move_id = fields.Many2one("account.move", string="Source document")
    gl_account_id = fields.Many2one("account.account", required=True, string="GL account")
    date_from = fields.Date(required=True, string="Period from")
    date_to = fields.Date(required=True, string="Period to")
    as_of_date = fields.Date(required=True, default=fields.Date.context_today, string="As at")

    def _source_reference(self):
        """Source document identifier carried by every schedule line."""
        self.ensure_one()
        if self.source_move_id:
            return f"{self.source_move_id._name},{self.source_move_id.id}"
        return f"{self._name},{self.id}"
