# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Counterparty-classified cash flow engine.

Every liquidity (cash) journal line is allocated across the counterpart lines of its entry by counterpart
account type, with optional per-account or per-type category overrides (rules). One allocation dataset feeds
both the indirect presentation and the direct validation view. A move whose liquidity lines net to zero is a
transfer between cash accounts and is allocated to the other liquidity lines only, so it never inflates a
statement section.
"""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")

P_AND_L_TYPES = (
    "income",
    "income_other",
    "expense",
    "expense_other",
    "expense_direct_cost",
    "expense_depreciation",
)
DEPRECIATION_TYPES = ("expense_depreciation",)
WORKING_CAPITAL_TYPES = (
    "asset_receivable",
    "asset_prepayments",
    "asset_current",
    "liability_payable",
    "liability_current",
)
WORKING_CAPITAL_LABELS = {
    "asset_receivable": "Change in trade and other receivables",
    "asset_prepayments": "Change in prepayments",
    "asset_current": "Change in other current assets",
    "liability_payable": "Change in trade and other payables",
    "liability_current": "Change in other current liabilities",
}
INVESTING_TYPES = ("asset_fixed", "asset_non_current")
FINANCING_TYPES = ("equity", "equity_unaffected", "liability_non_current", "liability_credit_card")
CATEGORY_SELECTION = [
    ("operating", "Operating"),
    ("investing", "Investing"),
    ("financing", "Financing"),
]


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportCashFlowRule(models.Model):
    _name = "report.cash.flow.rule"
    _description = "Cash flow classification override"

    config_id = fields.Many2one("report.cash.flow.config", required=True, ondelete="cascade", index=True)
    account_id = fields.Many2one("account.account", string="Account")
    account_type = fields.Selection(
        selection=[
            ("asset_receivable", "Receivable"),
            ("asset_cash", "Bank and Cash"),
            ("asset_current", "Current Assets"),
            ("asset_non_current", "Non-current Assets"),
            ("asset_prepayments", "Prepayments"),
            ("asset_fixed", "Fixed Assets"),
            ("liability_payable", "Payable"),
            ("liability_credit_card", "Credit Card"),
            ("liability_current", "Current Liabilities"),
            ("liability_non_current", "Non-current Liabilities"),
            ("equity", "Equity"),
            ("income", "Income"),
            ("income_other", "Other Income"),
            ("expense", "Expense"),
            ("expense_other", "Other Expense"),
            ("expense_direct_cost", "Cost of Revenue"),
            ("expense_depreciation", "Depreciation"),
        ],
        string="Account type",
    )
    category = fields.Selection(CATEGORY_SELECTION, required=True, string="Category")


class ReportCashFlowConfig(models.Model):
    _name = "report.cash.flow.config"
    _description = "Cash flow configuration"

    name = fields.Char(compute="_compute_name", store=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    account_ids = fields.Many2many(
        "account.account",
        "report_cash_flow_config_account_rel",
        "config_id",
        "account_id",
        string="Cash and cash equivalents",
        help="Liquidity accounts. Empty means every account of type Bank and Cash for the company.",
    )
    rule_ids = fields.One2many("report.cash.flow.rule", "config_id", string="Overrides")

    @api.depends("company_id")
    def _compute_name(self):
        for config in self:
            config.name = f"Cash flow configuration - {config.company_id.display_name}"


def default_category(account_type):
    if account_type in INVESTING_TYPES:
        return "investing"
    if account_type in FINANCING_TYPES:
        return "financing"
    return "operating"


class ReportCashFlowEngine(models.AbstractModel):
    _name = "report.cash.flow.engine"
    _description = "Cash flow allocation service"

    @api.model
    def get_config(self, company):
        return self.env["report.cash.flow.config"].search([("company_id", "=", company.id)], limit=1)

    @api.model
    def get_liquidity_accounts(self, company, config=None):
        config = config or self.get_config(company)
        if config and config.account_ids:
            return config.account_ids
        return self.env["account.account"].search(
            [("account_type", "=", "asset_cash"), ("company_ids", "in", company.id)]
        )

    @api.model
    def classify(self, account_id, account_type, config=None):
        """Category for a counterpart account: account rule, then type rule, then type default."""
        if config:
            rules = config.rule_ids
            account_rule = rules.filtered(lambda r: r.account_id and r.account_id.id == account_id)[:1]
            if account_rule:
                return account_rule.category
            type_rule = rules.filtered(lambda r: r.account_type and r.account_type == account_type)[:1]
            if type_rule:
                return type_rule.category
        return default_category(account_type)

    @api.model
    def _allocate_lines(self, move_lines, liquidity_ids, classify):
        """Allocate one move's liquidity lines. move_lines: dicts with id, move_id, account_id, account_type, balance."""
        allocations = []
        liabilities = [line for line in move_lines if line["account_id"] in liquidity_ids]
        if not liabilities:
            return allocations
        counterparts = [
            line
            for line in move_lines
            if line["account_id"] not in liquidity_ids and line["account_type"] != "off_balance"
        ]
        net_liquidity = quantize(sum((Decimal(str(line["balance"])) for line in liabilities), Decimal("0")))
        transfer_only = net_liquidity == 0 or not counterparts
        if transfer_only:
            for line in liabilities:
                balance = quantize(line["balance"])
                others = [o for o in liabilities if o["id"] != line["id"]]
                total_other = sum((Decimal(str(o["balance"])) for o in others), Decimal("0"))
                if not others or total_other == 0:
                    if balance != 0:
                        raise UserError(
                            f"Liquidity line {line['id']} on move {line['move_id']} could not be allocated: "
                            "no counterpart lines."
                        )
                    continue
                allocated = Decimal("0")
                shares = []
                for other in others:
                    raw = (balance * Decimal(str(other["balance"])) / total_other).quantize(
                        CENTAVO, rounding=ROUND_HALF_UP
                    )
                    shares.append([other, raw])
                    allocated += raw
                residual = balance - allocated
                if residual and shares:
                    shares[0][1] += residual
                for other, amount in shares:
                    allocations.append(
                        {
                            "move_id": line["move_id"],
                            "liquidity_line_id": line["id"],
                            "liquidity_account_id": line["account_id"],
                            "counterpart_line_id": other["id"],
                            "counterpart_account_id": other["account_id"],
                            "counterpart_account_type": other["account_type"],
                            "category": "transfer",
                            "amount": amount,
                        }
                    )
            return allocations

        total_counter = sum((Decimal(str(c["balance"])) for c in counterparts), Decimal("0"))
        if total_counter == 0:
            raise UserError(
                f"Liquidity lines on move {move_lines[0]['move_id']} could not be allocated: counterpart lines net to zero."
            )
        for line in liabilities:
            balance = quantize(line["balance"])
            allocated = Decimal("0")
            shares = []
            for counterpart in counterparts:
                raw = (balance * Decimal(str(counterpart["balance"])) / total_counter).quantize(
                    CENTAVO, rounding=ROUND_HALF_UP
                )
                shares.append([counterpart, raw])
                allocated += raw
            residual = balance - allocated
            if residual and shares:
                shares[0][1] += residual
            for counterpart, amount in shares:
                allocations.append(
                    {
                        "move_id": line["move_id"],
                        "liquidity_line_id": line["id"],
                        "liquidity_account_id": line["account_id"],
                        "counterpart_line_id": counterpart["id"],
                        "counterpart_account_id": counterpart["account_id"],
                        "counterpart_account_type": counterpart["account_type"],
                        "category": classify(
                            counterpart["account_id"], counterpart["account_type"]
                        ),
                        "amount": amount,
                    }
                )
        return allocations

    @api.model
    def allocate(self, options, config=None):
        """Return the allocation dataset for the options period: every liquidity line allocated exactly once."""
        company = options.company_id
        config = config or self.get_config(company)
        liquidity_accounts = self.get_liquidity_accounts(company, config)
        liquidity_ids = set(liquidity_accounts.ids)
        if not liquidity_ids:
            return {"allocations": [], "liquidity_line_ids": []}
        states = tuple(self.env["report.financial.balance"]._get_states(options))
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT aml.id, aml.move_id, aml.account_id, aml.balance
            FROM account_move_line aml
            WHERE aml.company_id = %s
              AND aml.parent_state IN %s
              AND aml.date BETWEEN %s AND %s
              AND aml.account_id = ANY(%s)
            ORDER BY aml.move_id, aml.id
            """,
            (company.id, states, options.date_from, options.date_to, sorted(liquidity_ids)),
        )
        liquidity_rows = self.env.cr.fetchall()
        if not liquidity_rows:
            return {"allocations": [], "liquidity_line_ids": []}
        move_ids = sorted({row[1] for row in liquidity_rows})
        self.env.cr.execute(
            """
            SELECT aml.id, aml.move_id, aml.account_id, aa.account_type, aml.balance
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.move_id = ANY(%s)
            ORDER BY aml.move_id, aml.id
            """,
            (move_ids,),
        )
        lines_by_move = {}
        for line_id, move_id, account_id, account_type, balance in self.env.cr.fetchall():
            lines_by_move.setdefault(move_id, []).append(
                {
                    "id": line_id,
                    "move_id": move_id,
                    "account_id": account_id,
                    "account_type": account_type,
                    "balance": quantize(balance),
                }
            )
        allocations = []
        for move_id in sorted(lines_by_move):
            allocations.extend(
                self._allocate_lines(
                    lines_by_move[move_id],
                    liquidity_ids,
                    lambda account_id, account_type: self.classify(
                        account_id, account_type, config
                    ),
                )
            )
        allocations.sort(key=lambda a: (a["liquidity_line_id"], a["counterpart_line_id"]))
        return {
            "allocations": allocations,
            "liquidity_line_ids": [row[0] for row in liquidity_rows],
        }

    @api.model
    def get_cash_balances(self, options, config=None):
        """Opening and closing ledger balance of the liquidity accounts for the options period."""
        company = options.company_id
        config = config or self.get_config(company)
        liquidity_accounts = self.get_liquidity_accounts(company, config)
        if not liquidity_accounts:
            return {"opening": Decimal("0"), "closing": Decimal("0"), "movement": Decimal("0")}
        states = tuple(self.env["report.financial.balance"]._get_states(options))
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT
                COALESCE(SUM(aml.balance) FILTER (WHERE aml.date < %s), 0),
                COALESCE(SUM(aml.balance) FILTER (WHERE aml.date <= %s), 0)
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND aml.parent_state IN %s
              AND aa.account_type <> 'off_balance'
              AND aml.account_id = ANY(%s)
            """,
            (
                options.date_from,
                options.date_to,
                company.id,
                states,
                liquidity_accounts.ids,
            ),
        )
        row = self.env.cr.fetchone()
        opening = quantize(row[0] if row else 0)
        closing = quantize(row[1] if row else 0)
        return {"opening": opening, "closing": closing, "movement": closing - opening}
