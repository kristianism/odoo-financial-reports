# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Open items wizard: partner balances with debit and credit residuals shown separately."""

from decimal import Decimal

from odoo import fields, models

from .report_financial_aging import ACCOUNT_TYPE_MAP


class ReportOpenItemsLine(models.TransientModel):
    _name = "report.open.items.line"
    _description = "Open items line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("report.open.items", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    account_id = fields.Many2one("account.account", string="Account")
    code = fields.Char(string="Account code")
    account_name = fields.Char(string="Account name")
    partner_id = fields.Many2one("res.partner", string="Partner")
    partner_name = fields.Char(string="Partner name")
    item_count = fields.Integer(string="Items")
    debit_residual = fields.Float(string="Debit balance", digits=(16, 2))
    credit_residual = fields.Float(string="Credit balance", digits=(16, 2))
    net = fields.Float(string="Net", digits=(16, 2))


class ReportOpenItems(models.TransientModel):
    _name = "report.open.items"
    _inherit = ["report.financial.options.mixin"]
    _description = "Open items report"

    account_type = fields.Selection(
        selection=[
            ("all", "Receivables and payables"),
            ("receivable", "Receivables"),
            ("payable", "Payables"),
        ],
        default="all",
        required=True,
        string="Control accounts",
    )
    line_ids = fields.One2many("report.open.items.line", "wizard_id", string="Partners")
    assertion_ids = fields.One2many("report.assertion", "open_items_id", string="Assertions")

    def _generate_lines(self):
        self.ensure_one()
        service = self.env["report.financial.aging"]
        rows = service.get_partner_balances(self, self.account_type)
        commands = []
        for index, row in enumerate(rows, start=1):
            commands.append(
                (
                    0,
                    0,
                    {
                        "sequence": index * 10,
                        "account_id": row["account_id"],
                        "code": row["code"],
                        "account_name": row["account_name"],
                        "partner_id": row["partner_id"],
                        "partner_name": row["partner_name"],
                        "item_count": row["item_count"],
                        "debit_residual": float(row["debit_residual"]),
                        "credit_residual": float(row["credit_residual"]),
                        "net": float(row["net"]),
                    },
                )
            )
        self.line_ids.unlink()
        self.write({"line_ids": commands})

    def _build_assertions(self):
        """Per control account: net open items tie to the GL balance, debit and credit kept apart."""
        self.ensure_one()
        self.assertion_ids.unlink()
        aging_service = self.env["report.financial.aging"]
        balance_service = self.env["report.financial.balance"]
        rows = aging_service.get_partner_balances(self, self.account_type)
        by_account = {}
        for row in rows:
            by_account[row["account_id"]] = by_account.get(row["account_id"], Decimal("0")) + row["net"]
        allowed_types = ACCOUNT_TYPE_MAP[self.account_type]
        accounts = {}
        for gl_row in balance_service.get_account_balances(self):
            if gl_row["account_type"] in allowed_types or gl_row["account_id"] in by_account:
                accounts[gl_row["account_id"]] = gl_row
        assertion_model = self.env["report.assertion"]
        assertions = assertion_model.browse()
        for account_id, gl_row in sorted(accounts.items(), key=lambda kv: (kv[1]["code"], kv[0])):
            actual = by_account.pop(account_id, Decimal("0"))
            assertions |= assertion_model.check(
                f"Open items tie to GL control account {gl_row['code']} {gl_row['name']}",
                "GL control account",
                float(gl_row["closing"]),
                float(actual),
                company_id=self.company_id.id,
                date_from=self.date_from,
                date_to=self.date_to,
                open_items_id=self.id,
            )
        for account_id, actual in sorted(by_account.items()):
            assertions |= assertion_model.check(
                f"Open items tie to GL control account account {account_id}",
                "GL control account",
                0.0,
                float(actual),
                company_id=self.company_id.id,
                date_from=self.date_from,
                date_to=self.date_to,
                open_items_id=self.id,
            )
        return assertions

    def action_generate(self):
        self.ensure_one()
        self._generate_lines()
        self._build_assertions()
        return {
            "type": "ir.actions.act_window",
            "name": "Open Items",
            "res_model": "report.open.items",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }
