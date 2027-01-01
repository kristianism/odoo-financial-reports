# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
from odoo import models


class ReportFinancialOptions(models.TransientModel):
    _name = "report.financial.options"
    _inherit = ["report.financial.options.mixin"]
    _description = "Financial report options"
