# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Bank reconciliation status, residual items and the subledger tie-out panel.

For each bank journal the panel compares the GL balance of the journal liquidity account with the
balance_end_real of the latest bank statement dated on or before the report date. Residual (unreconciled)
bank statement lines are listed with age and owner; the suspense accounts of the company and its bank
journals are asserted to zero. The subledger tie-out lists open receivable and payable residuals per
partner and compares their sum with the GL control account balance. The panel posts nothing.
"""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .report_financial_aging import ACCOUNT_TYPE_MAP

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportBankStatusLine(models.TransientModel):
    _name = "report.bank.status.line"
    _description = "Bank reconciliation status line"
    _order = "sequence, id"

    wizard_id = fields.Many2one(
        "report.reconciliation.panel.wizard", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    journal_id = fields.Many2one("account.journal", string="Bank journal")
    journal_name = fields.Char(string="Journal")
    liquidity_account_id = fields.Many2one("account.account", string="Liquidity account")
    statement_date = fields.Date(string="Statement date")
    gl_balance = fields.Monetary(currency_field="currency_id", string="GL liquidity")
    statement_balance_end_real = fields.Monetary(currency_field="currency_id", string="Statement balance")
    difference = fields.Monetary(currency_field="currency_id")
    tie_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")], string="Tie"
    )
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportBankResidualLine(models.TransientModel):
    _name = "report.bank.residual.line"
    _description = "Bank residual item"
    _order = "age_days desc, id"

    wizard_id = fields.Many2one(
        "report.reconciliation.panel.wizard", required=True, ondelete="cascade", index=True
    )
    journal_id = fields.Many2one("account.journal", string="Bank journal")
    journal_name = fields.Char(string="Journal")
    statement_line_id = fields.Many2one("account.bank.statement.line", string="Statement line")
    name = fields.Char(string="Item")
    partner_id = fields.Many2one("res.partner", string="Partner")
    owner_name = fields.Char(string="Owner")
    date = fields.Date(string="Date")
    amount = fields.Monetary(currency_field="currency_id")
    amount_residual = fields.Monetary(currency_field="currency_id", string="Residual")
    age_days = fields.Integer(string="Age (days)")
    over_30 = fields.Boolean(string="Over 30 days")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportSubledgerTieLine(models.TransientModel):
    _name = "report.subledger.tie.line"
    _description = "Subledger tie-out line"
    _order = "side, partner_name, id"

    wizard_id = fields.Many2one(
        "report.reconciliation.panel.wizard", required=True, ondelete="cascade", index=True
    )
    side = fields.Selection(
        selection=[("receivable", "Receivable"), ("payable", "Payable")], string="Side"
    )
    partner_id = fields.Many2one("res.partner", string="Partner")
    partner_name = fields.Char(string="Partner name")
    residual_amount = fields.Monetary(currency_field="currency_id", string="Residual")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportReconciliationPanelWizard(models.TransientModel):
    _name = "report.reconciliation.panel.wizard"
    _inherit = ["report.financial.options.mixin"]
    _description = "Bank reconciliation and subledger tie-out panel"

    bank_line_ids = fields.One2many(
        "report.bank.status.line", "wizard_id", string="Bank reconciliation status"
    )
    residual_line_ids = fields.One2many(
        "report.bank.residual.line", "wizard_id", string="Residual items"
    )
    subledger_line_ids = fields.One2many(
        "report.subledger.tie.line", "wizard_id", string="Subledger tie-out"
    )
    bank_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_bank_controls", store=False
    )
    bank_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_bank_controls",
        store=False,
        string="Bank tie",
    )
    suspense_balance = fields.Monetary(
        currency_field="currency_id", compute="_compute_bank_controls", store=False
    )
    suspense_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_bank_controls",
        store=False,
        string="Suspense zero",
    )
    aged_over_30_count = fields.Integer(compute="_compute_bank_controls", store=False)
    aged_over_30_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_bank_controls", store=False
    )
    receivable_residual_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_subledger_tie", store=False
    )
    receivable_gl_balance = fields.Monetary(
        currency_field="currency_id", compute="_compute_subledger_tie", store=False
    )
    receivable_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_subledger_tie", store=False
    )
    receivable_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_subledger_tie",
        store=False,
        string="Receivable tie",
    )
    payable_residual_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_subledger_tie", store=False
    )
    payable_gl_balance = fields.Monetary(
        currency_field="currency_id", compute="_compute_subledger_tie", store=False
    )
    payable_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_subledger_tie", store=False
    )
    payable_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_subledger_tie",
        store=False,
        string="Payable tie",
    )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from > wizard.date_to:
                raise ValidationError("The period start must not be later than the period end.")

    def _ledger_balance(self, account_ids, date_until):
        self.ensure_one()
        if not account_ids:
            return Decimal("0.00")
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.balance), 0)
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            WHERE aml.company_id = %s
              AND aml.account_id IN %s
              AND am.state IN %s
              AND aml.date <= %s
            """,
            (self.company_id.id, tuple(account_ids), states, date_until),
        )
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    def _control_gl_balance(self, account_types):
        self.ensure_one()
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.balance), 0)
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND am.state IN %s
              AND aml.date <= %s
              AND aa.account_type IN %s
            """,
            (self.company_id.id, states, self.date_to, tuple(account_types)),
        )
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    def action_generate(self):
        """Build the bank status, residual items and subledger tie-out rows; no ledger write."""
        for wizard in self:
            wizard.bank_line_ids.unlink()
            wizard.residual_line_ids.unlink()
            wizard.subledger_line_ids.unlink()
            journals = self.env["account.journal"].search(
                [("company_id", "=", wizard.company_id.id), ("type", "=", "bank")],
                order="name, id",
            )
            bank_commands = []
            sequence = 0
            for journal in journals:
                sequence += 10
                liquidity = journal.default_account_id
                gl_balance = wizard._ledger_balance(liquidity.ids, wizard.date_to)
                statement = self.env["account.bank.statement"].search(
                    [("journal_id", "=", journal.id), ("date", "<=", wizard.date_to)],
                    order="date desc, id desc",
                    limit=1,
                )
                # balance_end_real is defined as balance_start plus the posted statement line amounts
                statement_balance = (
                    quantize(statement.balance_start) + quantize(sum(statement.line_ids.mapped("amount")))
                    if statement
                    else Decimal("0.00")
                )
                difference = quantize(gl_balance - statement_balance)
                bank_commands.append(
                    (
                        0,
                        0,
                        {
                            "sequence": sequence,
                            "journal_id": journal.id,
                            "journal_name": journal.name,
                            "liquidity_account_id": liquidity.id,
                            "statement_date": statement.date if statement else False,
                            "gl_balance": float(gl_balance),
                            "statement_balance_end_real": float(statement_balance),
                            "difference": float(difference),
                            "tie_state": "pass" if difference == 0 else "fail",
                        },
                    )
                )
            wizard.write({"bank_line_ids": bank_commands})
            statement_lines = self.env["account.bank.statement.line"].search(
                [
                    ("journal_id.company_id", "=", wizard.company_id.id),
                    ("date", "<=", wizard.date_to),
                    ("is_reconciled", "=", False),
                ],
                order="date asc, id asc",
            )
            residual_commands = []
            for line in statement_lines:
                age_days = (wizard.date_to - line.date).days
                owner = line.partner_id.display_name if line.partner_id else line.create_uid.name
                residual_commands.append(
                    (
                        0,
                        0,
                        {
                            "journal_id": line.journal_id.id,
                            "journal_name": line.journal_id.name,
                            "statement_line_id": line.id,
                            "name": line.payment_ref or "",
                            "partner_id": line.partner_id.id,
                            "owner_name": owner or "",
                            "date": line.date,
                            "amount": float(quantize(line.amount)),
                            "amount_residual": float(quantize(line.amount_residual)),
                            "age_days": age_days,
                            "over_30": age_days > 30,
                        },
                    )
                )
            wizard.write({"residual_line_ids": residual_commands})
            aging = self.env["report.financial.aging"]
            subledger_commands = []
            for side in ("receivable", "payable"):
                items = aging.get_open_items(wizard, side)
                per_partner = {}
                names = {}
                for item in items:
                    partner_id = item["partner_id"]
                    names[partner_id] = item["partner_name"]
                    per_partner[partner_id] = per_partner.get(partner_id, Decimal("0")) + item["amount_residual"]
                for partner_id in sorted(per_partner, key=lambda pid: (names.get(pid) or "", pid or 0)):
                    subledger_commands.append(
                        (
                            0,
                            0,
                            {
                                "side": side,
                                "partner_id": partner_id,
                                "partner_name": names.get(partner_id) or "",
                                "residual_amount": float(quantize(per_partner[partner_id])),
                            },
                        )
                    )
            wizard.write({"subledger_line_ids": subledger_commands})
        return True

    @api.depends(
        "bank_line_ids.difference",
        "bank_line_ids.tie_state",
        "residual_line_ids.over_30",
        "residual_line_ids.amount_residual",
        "company_id",
        "date_to",
        "posted_only",
    )
    def _compute_bank_controls(self):
        for wizard in self:
            difference = Decimal("0")
            all_pass = True
            for line in wizard.bank_line_ids:
                difference += quantize(line.difference)
                if line.tie_state != "pass":
                    all_pass = False
            wizard.bank_difference = float(quantize(difference))
            wizard.bank_state = "pass" if all_pass else "fail"
            aged_count = 0
            aged_total = Decimal("0")
            for line in wizard.residual_line_ids:
                if line.over_30:
                    aged_count += 1
                    aged_total += quantize(line.amount)
            wizard.aged_over_30_count = aged_count
            wizard.aged_over_30_total = float(quantize(aged_total))
            suspense_accounts = set()
            if wizard.company_id.account_journal_suspense_account_id:
                suspense_accounts.add(wizard.company_id.account_journal_suspense_account_id.id)
            for journal in self.env["account.journal"].search(
                [("company_id", "=", wizard.company_id.id), ("type", "=", "bank")]
            ):
                if journal.suspense_account_id:
                    suspense_accounts.add(journal.suspense_account_id.id)
            suspense = wizard._ledger_balance(sorted(suspense_accounts), wizard.date_to)
            wizard.suspense_balance = float(suspense)
            wizard.suspense_state = "pass" if suspense == 0 else "fail"

    @api.depends(
        "subledger_line_ids.side",
        "subledger_line_ids.residual_amount",
        "company_id",
        "date_to",
        "posted_only",
    )
    def _compute_subledger_tie(self):
        for wizard in self:
            totals = {"receivable": Decimal("0"), "payable": Decimal("0")}
            for line in wizard.subledger_line_ids:
                if line.side in totals:
                    totals[line.side] += quantize(line.residual_amount)
            receivable_gl = wizard._control_gl_balance(ACCOUNT_TYPE_MAP["receivable"])
            payable_gl = wizard._control_gl_balance(ACCOUNT_TYPE_MAP["payable"])
            receivable_total = quantize(totals["receivable"])
            payable_total = quantize(totals["payable"])
            receivable_difference = quantize(receivable_gl - receivable_total)
            payable_difference = quantize(payable_gl - payable_total)
            wizard.receivable_residual_total = float(receivable_total)
            wizard.receivable_gl_balance = float(receivable_gl)
            wizard.receivable_difference = float(receivable_difference)
            wizard.receivable_state = "pass" if receivable_difference == 0 else "fail"
            wizard.payable_residual_total = float(payable_total)
            wizard.payable_gl_balance = float(payable_gl)
            wizard.payable_difference = float(payable_difference)
            wizard.payable_state = "pass" if payable_difference == 0 else "fail"
