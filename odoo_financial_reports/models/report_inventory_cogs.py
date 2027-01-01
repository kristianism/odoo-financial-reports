# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Inventory valuation and COGS reconciliation.

By product category the stock at cost (products' total value at the report date) is compared with the GL
balance of the category stock valuation account, and stock moves in the period without a posted account
move are listed. The COGS roll-forward uses the ledger: opening inventory + purchases debits - closing
inventory must equal the posted cost of sales movement, and gross margin is revenue minus cost of sales.
Periodic valuation makes COGS a calculated number; when the cost accounts are not fully mapped the
margin is blank (never zero). The wizard posts nothing.
"""

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")
EPSILON = 1e-6


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportInventoryValuationLine(models.TransientModel):
    _name = "report.inventory.valuation.line"
    _description = "Inventory valuation line"
    _order = "category_name, id"

    wizard_id = fields.Many2one("report.inventory.cogs.wizard", required=True, ondelete="cascade", index=True)
    category_id = fields.Many2one("product.category", string="Category")
    category_name = fields.Char(string="Category name")
    valuation_account_id = fields.Many2one("account.account", string="Valuation account")
    stock_at_cost = fields.Monetary(currency_field="currency_id", string="Stock at cost")
    gl_balance = fields.Monetary(currency_field="currency_id", string="GL inventory balance")
    difference = fields.Monetary(currency_field="currency_id")
    tie_state = fields.Selection(selection=[("pass", "Pass"), ("fail", "Fail")], string="Tie")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportInventoryUnpostedLine(models.TransientModel):
    _name = "report.inventory.unposted.line"
    _description = "Inventory unposted move line"
    _order = "date desc, id desc"

    wizard_id = fields.Many2one("report.inventory.cogs.wizard", required=True, ondelete="cascade", index=True)
    stock_move_id = fields.Many2one("stock.move", string="Stock move")
    reference = fields.Char(string="Reference")
    product_name = fields.Char(string="Product")
    date = fields.Date(string="Date")
    quantity = fields.Float(string="Quantity", digits=(16, 4))
    value = fields.Monetary(currency_field="currency_id", string="Value")
    reason = fields.Char(string="Reason")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportInventoryCogsWizard(models.TransientModel):
    _name = "report.inventory.cogs.wizard"
    _inherit = ["report.financial.options.mixin"]
    _description = "Inventory valuation and COGS reconciliation"

    inventory_account_ids = fields.Many2many(
        "account.account", "report_inv_cogs_inventory_rel", "wizard_id", "account_id",
        string="Inventory (stock valuation) accounts",
    )
    purchases_account_ids = fields.Many2many(
        "account.account", "report_inv_cogs_purchases_rel", "wizard_id", "account_id",
        string="Purchases accounts",
    )
    cogs_account_ids = fields.Many2many(
        "account.account", "report_inv_cogs_cogs_rel", "wizard_id", "account_id",
        string="Cost of sales accounts",
    )
    revenue_account_ids = fields.Many2many(
        "account.account", "report_inv_cogs_revenue_rel", "wizard_id", "account_id",
        string="Revenue accounts",
    )
    category_line_ids = fields.One2many(
        "report.inventory.valuation.line", "wizard_id", string="Valuation by category"
    )
    unposted_line_ids = fields.One2many(
        "report.inventory.unposted.line", "wizard_id", string="Unposted moves"
    )
    stock_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_stock_tie", store=False, string="Stock at cost"
    )
    gl_inventory_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_stock_tie", store=False, string="GL inventory"
    )
    stock_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_stock_tie", store=False
    )
    stock_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_stock_tie",
        store=False,
        string="Stock tie",
    )
    opening_inventory = fields.Monetary(
        currency_field="currency_id", compute="_compute_rollforward", store=False
    )
    purchases = fields.Monetary(
        currency_field="currency_id", compute="_compute_rollforward", store=False
    )
    closing_inventory = fields.Monetary(
        currency_field="currency_id", compute="_compute_rollforward", store=False
    )
    posted_cogs = fields.Monetary(
        currency_field="currency_id", compute="_compute_rollforward", store=False
    )
    cogs_rollforward_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_rollforward", store=False
    )
    cogs_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_rollforward",
        store=False,
        string="COGS tie",
    )
    revenue = fields.Monetary(
        currency_field="currency_id", compute="_compute_rollforward", store=False
    )
    gross_margin = fields.Monetary(
        currency_field="currency_id", compute="_compute_rollforward", store=False, string="Gross margin"
    )
    gross_margin_display = fields.Char(
        compute="_compute_rollforward", store=False, string="Gross margin display"
    )
    cost_resolved = fields.Boolean(compute="_compute_rollforward", store=False)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from > wizard.date_to:
                raise ValidationError("The period start must not be later than the period end.")

    def _ledger_sum(self, account_ids, date_from=None, date_to=None):
        """Balance sum (debit positive) or, with date_from, the net balance movement in the period."""
        self.ensure_one()
        if not account_ids:
            return Decimal("0.00")
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        if date_from:
            self.env.cr.execute(
                """
                SELECT COALESCE(SUM(aml.balance), 0)
                FROM account_move_line aml
                JOIN account_move am ON am.id = aml.move_id
                WHERE aml.company_id = %s AND aml.account_id IN %s AND am.state IN %s
                  AND aml.date BETWEEN %s AND %s
                """,
                (self.company_id.id, tuple(account_ids), states, date_from, date_to),
            )
        else:
            self.env.cr.execute(
                """
                SELECT COALESCE(SUM(aml.balance), 0)
                FROM account_move_line aml
                JOIN account_move am ON am.id = aml.move_id
                WHERE aml.company_id = %s AND aml.account_id IN %s AND am.state IN %s
                  AND aml.date <= %s
                """,
                (self.company_id.id, tuple(account_ids), states, date_to),
            )
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    def _ledger_debits(self, account_ids, date_from, date_to):
        self.ensure_one()
        if not account_ids:
            return Decimal("0.00")
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.debit), 0)
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            WHERE aml.company_id = %s AND aml.account_id IN %s AND am.state IN %s
              AND aml.date BETWEEN %s AND %s
            """,
            (self.company_id.id, tuple(account_ids), states, date_from, date_to),
        )
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    def action_generate(self):
        """Build the category valuation lines and the unposted stock moves; no ledger write."""
        for wizard in self:
            wizard.category_line_ids.unlink()
            wizard.unposted_line_ids.unlink()
            company = wizard.company_id
            accounts_by_product = company._get_accounts_by_product()
            gl_by_account = company.stock_accounting_value(accounts_by_product=accounts_by_product, at_date=wizard.date_to)
            per_category = {}
            for product, accounts in accounts_by_product.items():
                category = product.categ_id
                valuation_account = accounts["valuation"]
                value = product.with_company(company).with_context(to_date=wizard.date_to).total_value
                key = (category.id, valuation_account.id if valuation_account else 0)
                entry = per_category.setdefault(
                    key,
                    {
                        "category_id": category.id,
                        "category_name": category.display_name or "",
                        "valuation_account_id": valuation_account.id if valuation_account else False,
                        "stock": 0.0,
                        "account": valuation_account,
                    },
                )
                entry["stock"] += value or 0.0
            category_commands = []
            for key in sorted(per_category, key=lambda k: per_category[k]["category_name"]):
                entry = per_category[key]
                account = entry["account"]
                stock_cost = quantize(entry["stock"])
                gl_balance = quantize(gl_by_account.get(account, 0.0)) if account else Decimal("0.00")
                difference = quantize(stock_cost - gl_balance)
                category_commands.append(
                    (
                        0,
                        0,
                        {
                            "category_id": entry["category_id"],
                            "category_name": entry["category_name"],
                            "valuation_account_id": entry["valuation_account_id"],
                            "stock_at_cost": float(stock_cost),
                            "gl_balance": float(gl_balance),
                            "difference": float(difference),
                            "tie_state": "pass" if difference == 0 else "fail",
                        },
                    )
                )
            wizard.write({"category_line_ids": category_commands})
            moves = self.env["stock.move"].search(
                [
                    ("company_id", "=", wizard.company_id.id),
                    ("state", "=", "done"),
                    ("date", ">=", wizard.date_from),
                    ("date", "<=", wizard.date_to),
                ],
                order="date desc, id desc",
            )
            unposted_commands = []
            for move in moves:
                move_account = getattr(move, "account_move_id", False)
                if move_account and move_account.state == "posted":
                    continue
                reason = "No account move" if not move_account else f"Account move {move_account.name} is {move_account.state}"
                unposted_commands.append(
                    (
                        0,
                        0,
                        {
                            "stock_move_id": move.id,
                            "reference": move.reference or move.name or "",
                            "product_name": move.product_id.display_name or "",
                            "date": wizard._as_date(move.date),
                            "quantity": move.quantity or 0.0,
                            "value": float(quantize(getattr(move, "value", 0.0))),
                            "reason": reason,
                        },
                    )
                )
            wizard.write({"unposted_line_ids": unposted_commands})
        return True

    @staticmethod
    def _as_date(value):
        if value and hasattr(value, "date") and callable(value.date):
            return value.date()
        return value or False

    @api.depends("category_line_ids.stock_at_cost", "category_line_ids.gl_balance")
    def _compute_stock_tie(self):
        for wizard in self:
            stock_total = Decimal("0")
            gl_total = Decimal("0")
            for line in wizard.category_line_ids:
                stock_total += quantize(line.stock_at_cost)
                gl_total += quantize(line.gl_balance)
            wizard.stock_total = float(stock_total)
            wizard.gl_inventory_total = float(gl_total)
            wizard.stock_difference = float(quantize(stock_total - gl_total))
            all_pass = all(line.tie_state == "pass" for line in wizard.category_line_ids)
            wizard.stock_state = "pass" if all_pass else "fail"

    @api.depends(
        "inventory_account_ids",
        "purchases_account_ids",
        "cogs_account_ids",
        "revenue_account_ids",
        "company_id",
        "date_from",
        "date_to",
        "posted_only",
    )
    def _compute_rollforward(self):
        for wizard in self:
            opening = (
                wizard._ledger_sum(wizard.inventory_account_ids.ids, date_to=wizard.date_from - timedelta(days=1))
                if wizard.date_from
                else Decimal("0.00")
            )
            closing = wizard._ledger_sum(wizard.inventory_account_ids.ids, date_to=wizard.date_to)
            purchases = wizard._ledger_debits(
                wizard.purchases_account_ids.ids, wizard.date_from, wizard.date_to
            )
            cogs = wizard._ledger_sum(
                wizard.cogs_account_ids.ids, date_from=wizard.date_from, date_to=wizard.date_to
            )
            revenue = quantize(
                -wizard._ledger_sum(
                    wizard.revenue_account_ids.ids, date_from=wizard.date_from, date_to=wizard.date_to
                )
            )
            rollforward_difference = quantize(opening + purchases - closing - cogs)
            wizard.opening_inventory = float(opening)
            wizard.purchases = float(purchases)
            wizard.closing_inventory = float(closing)
            wizard.posted_cogs = float(cogs)
            wizard.cogs_rollforward_difference = float(rollforward_difference)
            wizard.cogs_state = "pass" if rollforward_difference == 0 else "fail"
            wizard.revenue = float(revenue)
            resolved = bool(wizard.cogs_account_ids and wizard.inventory_account_ids)
            wizard.cost_resolved = resolved
            if resolved:
                margin = quantize(revenue - cogs)
                wizard.gross_margin = float(margin)
                wizard.gross_margin_display = f"{margin:.2f}"
            else:
                wizard.gross_margin = False
                wizard.gross_margin_display = ""
