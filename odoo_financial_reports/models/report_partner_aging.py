# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Partner aging wizard: buckets with a separate missing-maturity bucket and a GL tie per control account."""

from decimal import Decimal

from odoo import fields, models

from .report_financial_aging import ACCOUNT_TYPE_MAP, BUCKET_LABELS, BUCKET_SEQUENCE


class ReportPartnerAgingLine(models.TransientModel):
    _name = "report.partner.aging.line"
    _description = "Partner aging line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("report.partner.aging", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    account_id = fields.Many2one("account.account", string="Account")
    code = fields.Char(string="Account code")
    account_name = fields.Char(string="Account name")
    partner_id = fields.Many2one("res.partner", string="Partner")
    partner_name = fields.Char(string="Partner name")
    bucket = fields.Char(string="Bucket key")
    bucket_label = fields.Char(string="Bucket")
    item_count = fields.Integer(string="Items")
    amount = fields.Float(digits=(16, 2))


class ReportPartnerAging(models.TransientModel):
    _name = "report.partner.aging"
    _inherit = ["report.financial.options.mixin"]
    _description = "Partner aging"

    account_type = fields.Selection(
        selection=[("receivable", "Receivables"), ("payable", "Payables")],
        default="receivable",
        required=True,
        string="Control accounts",
    )
    line_ids = fields.One2many("report.partner.aging.line", "wizard_id", string="Buckets")
    assertion_ids = fields.One2many("report.assertion", "partner_aging_id", string="Assertions")

    def _generate_lines(self):
        self.ensure_one()
        service = self.env["report.financial.aging"]
        items = service.get_open_items(self, self.account_type)
        aggregated = {}
        for item in items:
            key = (item["account_id"], item["partner_id"], item["bucket"])
            entry = aggregated.setdefault(
                key,
                {
                    "account_id": item["account_id"],
                    "code": item["code"],
                    "account_name": item["account_name"],
                    "partner_id": item["partner_id"],
                    "partner_name": item["partner_name"],
                    "bucket": item["bucket"],
                    "bucket_label": item["bucket_label"],
                    "item_count": 0,
                    "amount": Decimal("0"),
                },
            )
            entry["item_count"] += 1
            entry["amount"] += item["amount_residual"]
        ordered = sorted(
            aggregated.values(),
            key=lambda r: (
                r["code"],
                r["partner_name"] or "",
                BUCKET_SEQUENCE.get(r["bucket"], 0),
                r["partner_id"] or 0,
            ),
        )
        commands = []
        for index, row in enumerate(ordered, start=1):
            row = dict(row)
            row["sequence"] = index * 10
            row["amount"] = float(row["amount"])
            commands.append((0, 0, row))
        self.line_ids.unlink()
        self.write({"line_ids": commands})

    def _build_assertions(self):
        """One assertion per control account: the bucket totals (signed residuals) tie to the GL balance."""
        self.ensure_one()
        self.assertion_ids.unlink()
        aging_service = self.env["report.financial.aging"]
        balance_service = self.env["report.financial.balance"]
        items = aging_service.get_open_items(self, self.account_type)
        by_account = {}
        for item in items:
            by_account[item["account_id"]] = by_account.get(item["account_id"], Decimal("0")) + item[
                "amount_residual"
            ]
        gl_rows = balance_service.get_account_balances(self)
        accounts = {}
        for row in gl_rows:
            if row["account_type"] in ACCOUNT_TYPE_MAP[self.account_type] or row["account_id"] in by_account:
                accounts[row["account_id"]] = row
        assertion_model = self.env["report.assertion"]
        assertions = assertion_model.browse()
        for account_id, row in sorted(accounts.items(), key=lambda kv: (kv[1]["code"], kv[0])):
            expected = row["closing"]
            actual = by_account.pop(account_id, Decimal("0"))
            assertions |= assertion_model.check(
                f"Aging ties to GL control account {row['code']} {row['name']}",
                "GL control account",
                float(expected),
                float(actual),
                company_id=self.company_id.id,
                date_from=self.date_from,
                date_to=self.date_to,
                partner_aging_id=self.id,
            )
        # open items on an account the GL rows did not list are still asserted (GL balance 0)
        for account_id, actual in sorted(by_account.items()):
            assertions |= assertion_model.check(
                f"Aging ties to GL control account account {account_id}",
                "GL control account",
                0.0,
                float(actual),
                company_id=self.company_id.id,
                date_from=self.date_from,
                date_to=self.date_to,
                partner_aging_id=self.id,
            )
        return assertions

    def action_generate(self):
        self.ensure_one()
        self._generate_lines()
        self._build_assertions()
        return {
            "type": "ir.actions.act_window",
            "name": "Partner Aging",
            "res_model": "report.partner.aging",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def _bucket_sequence(self, bucket):
        return BUCKET_SEQUENCE.get(bucket, 0)

    def _bucket_labels(self):
        return BUCKET_LABELS
