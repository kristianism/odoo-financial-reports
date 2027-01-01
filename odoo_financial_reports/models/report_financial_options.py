# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from odoo import models


class ReportFinancialOptions(models.TransientModel):
    _name = "report.financial.options"
    _inherit = ["report.financial.options.mixin"]
    _description = "Financial report options"
