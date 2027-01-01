# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Native statement definitions: rows, account-type selectors, display signs and computed formulas.

Definitions ship as module data, so a fresh database has the statements without manual configuration.
Account rows trace to account.account.account_type keys, never to hardcoded account codes.
"""

import ast
from decimal import Decimal

from odoo import fields, models
from odoo.exceptions import UserError

ACCOUNT_TYPE_VALUES = [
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
    ("equity_unaffected", "Current Year Earnings"),
    ("income", "Income"),
    ("income_other", "Other Income"),
    ("expense", "Expense"),
    ("expense_other", "Other Expense"),
    ("expense_direct_cost", "Cost of Revenue"),
    ("expense_depreciation", "Depreciation"),
    ("off_balance", "Off-Balance"),
]


def evaluate_formula(expression, values):
    """Safe arithmetic over declared row codes: +, -, *, /, parentheses and numeric constants only."""
    if not expression or not expression.strip():
        raise UserError("A computed row needs a formula.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as error:
        raise UserError(f"The formula is not valid: {expression}") from error

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.BinOp):
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    return Decimal("0")
                return left / right
            raise UserError("Unsupported operator in a formula.")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -_eval(node.operand)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return _eval(node.operand)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return Decimal(str(node.value))
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise UserError(f"Unknown row code in formula: {node.id}")
            return values[node.id]
        raise UserError("Unsupported syntax in a formula.")

    result = _eval(tree)
    return result if isinstance(result, Decimal) else Decimal(str(result))


class ReportStatementDefinition(models.Model):
    _name = "report.statement.definition"
    _description = "Financial statement definition"

    code = fields.Char(required=True, string="Code")
    name = fields.Char(required=True, string="Name")
    statement_type = fields.Selection(
        selection=[
            ("income_statement", "Statement of Comprehensive Income"),
            ("balance_sheet", "Statement of Financial Position"),
            ("sce", "Statement of Changes in Equity"),
        ],
        required=True,
        string="Statement",
    )
    is_statutory = fields.Boolean(default=True, string="Statutory")
    line_ids = fields.One2many("report.statement.definition.line", "definition_id", string="Rows")


class ReportStatementDefinitionLine(models.Model):
    _name = "report.statement.definition.line"
    _description = "Financial statement definition row"
    _order = "sequence, id"

    definition_id = fields.Many2one(
        "report.statement.definition", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    code = fields.Char(required=True, string="Row code")
    name = fields.Char(required=True, string="Row name")
    line_type = fields.Selection(
        selection=[
            ("account_type", "Account types"),
            ("computed", "Computed"),
            ("section", "Section"),
        ],
        default="account_type",
        required=True,
        string="Type",
    )
    account_types = fields.Char(
        string="Account types", help="Comma separated account.account.account_type keys selected by this row."
    )
    account_prefixes = fields.Char(
        string="Account code prefixes",
        help="Optional comma separated code prefixes narrowing an account-type row.",
    )
    equity_class = fields.Selection(
        selection=[
            ("share_capital", "Share capital"),
            ("share_premium", "Share premium"),
            ("retained_earnings", "Retained earnings"),
            ("other_equity", "Other equity"),
        ],
        string="Equity class",
        help="Classify accounts by the company account-group mapping instead of codes.",
    )
    hidden = fields.Boolean(
        default=False,
        string="Hidden",
        help="Computed for formulas and totals but not printed as a row.",
    )
    sign = fields.Selection(
        selection=[("as_is", "As ledger sign"), ("flip", "Flip sign for display")],
        default="as_is",
        required=True,
        string="Display sign",
    )
    formula = fields.Char(string="Formula", help="Expression over row codes, e.g. revenue - cost_of_sales")

    def _account_type_list(self):
        return [key.strip() for key in (self.account_types or "").split(",") if key.strip()]

    def _account_prefix_list(self):
        return [key.strip() for key in (self.account_prefixes or "").split(",") if key.strip()]
