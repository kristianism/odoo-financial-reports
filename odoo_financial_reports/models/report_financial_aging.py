# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Aging and open items service.

Open receivable and payable items are posted journal items with a non-zero residual on an account of type
asset_receivable or liability_payable, dated on or before the report date. Each item lands in exactly one
aging bucket on the report date; a missing due date gets its own bucket and is never treated as current.
Debit and credit residuals are kept apart so contra balances are shown, not netted.
"""

from decimal import Decimal

from odoo import api, models

from .report_financial_balance import quantize

BUCKETS = [
    ("current", "Current"),
    ("1_30", "1-30 days"),
    ("31_60", "31-60 days"),
    ("61_90", "61-90 days"),
    ("90_plus", "Over 90 days"),
    ("no_due_date", "No due date"),
]
BUCKET_LABELS = dict(BUCKETS)
BUCKET_SEQUENCE = {key: index * 10 for index, (key, _label) in enumerate(BUCKETS)}
ACCOUNT_TYPE_MAP = {
    "receivable": ("asset_receivable",),
    "payable": ("liability_payable",),
    "all": ("asset_receivable", "liability_payable"),
}


class ReportFinancialAging(models.AbstractModel):
    _name = "report.financial.aging"
    _description = "Aging and open items service"

    @api.model
    def bucket_for(self, date_to, date_maturity):
        """One bucket per item: days overdue measured from the due date, missing due date on its own."""
        if not date_maturity:
            return "no_due_date"
        days = (date_to - date_maturity).days
        if days <= 0:
            return "current"
        if days <= 30:
            return "1_30"
        if days <= 60:
            return "31_60"
        if days <= 90:
            return "61_90"
        return "90_plus"

    @api.model
    def get_open_items(self, options, account_type="receivable"):
        """Every open item once, with its aging bucket on options.date_to; deterministic ordering."""
        balance_service = self.env["report.financial.balance"]
        states = tuple(balance_service._get_states(options))
        account_types = ACCOUNT_TYPE_MAP.get(account_type, ACCOUNT_TYPE_MAP["receivable"])
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT aml.id, aml.account_id, aml.partner_id, aml.date, aml.date_maturity, aml.amount_residual
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND aml.parent_state IN %s
              AND aml.date <= %s
              AND aa.account_type IN %s
              AND COALESCE(aml.amount_residual, 0) <> 0
            """,
            (options.company_id.id, states, options.date_to, account_types),
        )
        raw = self.env.cr.fetchall()
        if not raw:
            return []
        account_ids = sorted({row[1] for row in raw if row[1]})
        partner_ids = sorted({row[2] for row in raw if row[2]})
        accounts = self.env["account.account"].with_company(options.company_id).browse(account_ids)
        partners = self.env["res.partner"].browse(partner_ids)
        account_info = {a["id"]: a for a in accounts.read(["code", "name"])}
        partner_info = {p["id"]: p for p in partners.read(["name"])}
        items = []
        for move_line_id, account_id, partner_id, move_date, date_maturity, residual in raw:
            account = account_info.get(account_id, {})
            partner = partner_info.get(partner_id, {})
            bucket = self.bucket_for(options.date_to, date_maturity)
            items.append(
                {
                    "move_line_id": move_line_id,
                    "account_id": account_id,
                    "code": account.get("code") or "",
                    "account_name": account.get("name") or "",
                    "partner_id": partner_id,
                    "partner_name": partner.get("name") or "",
                    "date": move_date,
                    "date_maturity": date_maturity,
                    "amount_residual": quantize(residual),
                    "bucket": bucket,
                    "bucket_label": BUCKET_LABELS.get(bucket, bucket),
                }
            )
        items.sort(
            key=lambda i: (i["code"], i["partner_name"] or "", i["date"] or "", i["move_line_id"])
        )
        return items

    @api.model
    def get_partner_balances(self, options, account_type="receivable"):
        """Per account and partner, debit and credit residuals kept apart, never netted."""
        items = self.get_open_items(options, account_type)
        rows = {}
        for item in items:
            key = (item["account_id"], item["partner_id"])
            entry = rows.setdefault(
                key,
                {
                    "account_id": item["account_id"],
                    "code": item["code"],
                    "account_name": item["account_name"],
                    "partner_id": item["partner_id"],
                    "partner_name": item["partner_name"],
                    "item_count": 0,
                    "debit_residual": Decimal("0"),
                    "credit_residual": Decimal("0"),
                    "net": Decimal("0"),
                },
            )
            entry["item_count"] += 1
            if item["amount_residual"] > 0:
                entry["debit_residual"] += item["amount_residual"]
            else:
                entry["credit_residual"] += -item["amount_residual"]
            entry["net"] += item["amount_residual"]
        result = list(rows.values())
        result.sort(key=lambda r: (r["code"], r["partner_name"] or "", r["partner_id"] or 0))
        return result
