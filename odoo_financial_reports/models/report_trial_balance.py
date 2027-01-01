# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Trial balance wizard: our own report with prior-year comparatives, assertions and certification."""

from decimal import Decimal

from odoo import api, fields, models


class ReportTrialBalanceLine(models.TransientModel):
    _name = "report.trial.balance.line"
    _description = "Trial balance line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("report.trial.balance", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    account_id = fields.Many2one("account.account", string="Account")
    code = fields.Char(string="Code")
    name = fields.Char(string="Name")
    account_type = fields.Char(string="Type")
    mode = fields.Char(string="Mode")
    opening = fields.Float(digits=(16, 2))
    movement_debit = fields.Float(digits=(16, 2))
    movement_credit = fields.Float(digits=(16, 2))
    closing = fields.Float(digits=(16, 2))
    prior_closing = fields.Float(digits=(16, 2))
    change = fields.Float(digits=(16, 2))


class ReportTrialBalance(models.TransientModel):
    _name = "report.trial.balance"
    _inherit = ["report.financial.options.mixin"]
    _description = "Trial balance"

    line_ids = fields.One2many("report.trial.balance.line", "wizard_id", string="Lines")
    assertion_ids = fields.One2many("report.assertion", "trial_balance_id", string="Assertions")
    total_movement_debit = fields.Float(compute="_compute_totals", digits=(16, 2))
    total_movement_credit = fields.Float(compute="_compute_totals", digits=(16, 2))
    total_closing_debit = fields.Float(compute="_compute_totals", digits=(16, 2))
    total_closing_credit = fields.Float(compute="_compute_totals", digits=(16, 2))

    @api.depends("line_ids.movement_debit", "line_ids.movement_credit", "line_ids.closing")
    def _compute_totals(self):
        for wizard in self:
            lines = list(wizard.line_ids)
            wizard.total_movement_debit = sum(line.movement_debit for line in lines)
            wizard.total_movement_credit = sum(line.movement_credit for line in lines)
            wizard.total_closing_debit = sum(line.closing for line in lines if line.closing > 0)
            wizard.total_closing_credit = -sum(line.closing for line in lines if line.closing < 0)

    def _get_prior_options(self):
        self.ensure_one()
        return self.env["report.financial.options"].create(
            {
                "company_id": self.company_id.id,
                "date_from": self.comparative_date_from,
                "date_to": self.comparative_date_to,
                "posted_only": self.posted_only,
                "rounding": self.rounding,
            }
        )

    def _generate_lines(self):
        """Compute the trial balance lines from the shared balance service, with prior-year columns."""
        self.ensure_one()
        service = self.env["report.financial.balance"]
        rows = service.get_account_balances(self)
        turnover = service.get_account_turnover(self)
        prior_rows = service.get_account_balances(self._get_prior_options())
        prior = {r["account_id"]: r["closing"] for r in prior_rows}
        commands = []
        sequence = 0
        for row in rows:
            sequence += 10
            account_turnover = turnover.get(
                row["account_id"], {"debit": Decimal("0"), "credit": Decimal("0")}
            )
            prior_closing = prior.get(row["account_id"], Decimal("0"))
            commands.append(
                (
                    0,
                    0,
                    {
                        "sequence": sequence,
                        "account_id": row["account_id"],
                        "code": row["code"],
                        "name": row["name"],
                        "account_type": row["account_type"],
                        "mode": row["mode"],
                        "opening": float(row["opening"]),
                        "movement_debit": float(account_turnover["debit"]),
                        "movement_credit": float(account_turnover["credit"]),
                        "closing": float(row["closing"]),
                        "prior_closing": float(prior_closing),
                        "change": float(row["closing"] - prior_closing),
                    },
                )
            )
        self.line_ids.unlink()
        self.write({"line_ids": commands})

    def _build_assertions(self):
        """Compute the trial balance assertion block: debits = credits and the accounting equation."""
        self.ensure_one()
        self.assertion_ids.unlink()
        service = self.env["report.financial.balance"]
        turnover = service.get_account_turnover(self)
        total_debit = sum((t["debit"] for t in turnover.values()), Decimal("0"))
        total_credit = sum((t["credit"] for t in turnover.values()), Decimal("0"))
        context = {
            "company_id": self.company_id.id,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "trial_balance_id": self.id,
        }
        assertion_model = self.env["report.assertion"]
        debits = assertion_model.check(
            "Total debits equal total credits",
            "ledger turnover",
            float(total_debit),
            float(total_credit),
            **context,
        )
        type_totals = service.get_cumulative_type_totals(self)
        assets = sum((v for t, v in type_totals.items() if t.startswith("asset_")), Decimal("0"))
        liabilities = -sum((v for t, v in type_totals.items() if t.startswith("liability_")), Decimal("0"))
        equity = -sum((v for t, v in type_totals.items() if t.startswith("equity")), Decimal("0"))
        income = -sum((v for t, v in type_totals.items() if t.startswith("income")), Decimal("0"))
        expense = sum((v for t, v in type_totals.items() if t.startswith("expense")), Decimal("0"))
        expected = liabilities + equity + (income - expense)
        equation = assertion_model.check(
            "Assets equal liabilities plus equity plus income less expense",
            "ledger equation",
            float(expected),
            float(assets),
            **context,
        )
        return debits | equation

    def _reopen_action(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Trial Balance",
            "res_model": "report.trial.balance",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_generate(self):
        """Populate lines and assertions from the ledger."""
        self.ensure_one()
        self._generate_lines()
        self._build_assertions()
        return self._reopen_action()

    def action_certify(self):
        """Require a passing assertion block, then store the certification hash."""
        self.ensure_one()
        self._generate_lines()
        assertions = self._build_assertions()
        self.env["report.assertion"].require_pass(assertions)
        lines = self.line_ids.sorted(key=lambda line: (line.code or "", line.account_id.id or 0))
        payload_rows = [
            [
                line.code or "",
                line.account_type or "",
                f"{line.opening:.2f}",
                f"{line.movement_debit:.2f}",
                f"{line.movement_credit:.2f}",
                f"{line.closing:.2f}",
                f"{line.prior_closing:.2f}",
                f"{line.change:.2f}",
            ]
            for line in lines
        ]
        from .report_certification import canonical_hash

        total_debit = sum((Decimal(str(line.movement_debit)) for line in lines), Decimal("0"))
        total_credit = sum((Decimal(str(line.movement_credit)) for line in lines), Decimal("0"))
        payload = {
            "report_type": "trial_balance",
            "company_id": self.company_id.id,
            "date_from": str(self.date_from),
            "date_to": str(self.date_to),
            "posted_only": bool(self.posted_only),
            "rows": payload_rows,
        }
        cert = self.env["report.certification"].create(
            {
                "report_type": "trial_balance",
                "company_id": self.company_id.id,
                "date_from": self.date_from,
                "date_to": self.date_to,
                "posted_only": self.posted_only,
                "content_hash": canonical_hash(payload),
                "line_count": len(lines),
                "total_debit": float(total_debit),
                "total_credit": float(total_credit),
                "user_id": self.env.user.id,
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": "Certification",
            "res_model": "report.certification",
            "res_id": cert.id,
            "view_mode": "form",
            "target": "current",
        }
