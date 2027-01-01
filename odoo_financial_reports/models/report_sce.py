# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Statement of Changes in Equity from posted equity movements and the net income line.

Equity is presented in four classes mapped by the company's account-group equity classification:
share capital, share premium, retained earnings and other equity. Every row is computed: opening balance at the period
start, prior-period adjustments from the register, net income from income and expense accounts, and the
remaining equity movements split into distributions (dividends) and transfers so the closing column ties to
the balance sheet equity lines per class.
"""

from datetime import date, timedelta
from decimal import Decimal

from odoo import api, fields, models

from .report_cash_flow_engine import P_AND_L_TYPES, quantize

SCE_CLASSES = [
    ("share_capital", "Share capital"),
    ("share_premium", "Share premium"),
    ("retained_earnings", "Retained earnings"),
    ("other_equity", "Other equity"),
]
SCE_CLASS_KEYS = [key for key, _label in SCE_CLASSES]
EQUITY_ACCOUNT_TYPES = ("equity", "equity_unaffected")
OPENING_OPTIONS_DATE = date(2000, 1, 1)


class ReportSceLine(models.TransientModel):
    _name = "report.sce.line"
    _description = "Statement of changes in equity line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("report.sce.wizard", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Row code")
    name = fields.Char(string="Row")
    share_capital = fields.Float(digits=(16, 2))
    share_premium = fields.Float(digits=(16, 2))
    retained_earnings = fields.Float(digits=(16, 2))
    other_equity = fields.Float(digits=(16, 2))
    total = fields.Float(digits=(16, 2))
    subtotal = fields.Boolean(string="Subtotal")


class ReportSceWizard(models.TransientModel):
    _name = "report.sce.wizard"
    _inherit = ["report.financial.options.mixin", "report.statement.export.mixin"]
    _description = "Statement of Changes in Equity"

    line_ids = fields.One2many("report.sce.line", "wizard_id", string="Lines")
    assertion_ids = fields.One2many("report.assertion", "sce_wizard_id", string="Assertions")
    preview_html = fields.Html(
        compute="_compute_preview_html", sanitize=False, sanitize_attributes=False, readonly=True, string="Equity statement preview"
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get("ofr_skip_autogenerate"):
            for record in records:
                if not record.line_ids:
                    record.action_generate()
        return records

    def _equity_account_details(self):
        self.ensure_one()
        options = self.env["report.financial.options"].new(
            {
                "company_id": self.company_id.id,
                "date_from": OPENING_OPTIONS_DATE,
                "date_to": self.date_to,
                "posted_only": self.posted_only,
                "rounding": self.rounding,
            }
        )
        class_index = {"share_capital": 0, "share_premium": 1, "retained_earnings": 2, "other_equity": 3}
        accounts = []
        for row in self.env["report.financial.balance"].get_account_balances(options):
            if row["account_type"] not in EQUITY_ACCOUNT_TYPES:
                continue
            account_class = self.env["report.equity.classification"].classify_row(self.company_id, row)
            amount = float(-quantize(row["closing"])) if row["closing"] else 0.0
            if not amount:
                continue
            values = [0.0, 0.0, 0.0, 0.0, amount]
            values[class_index[account_class]] = amount
            accounts.append({"code": row["code"], "name": row["name"], "values": values})
        return sorted(accounts, key=lambda item: (item["code"], item["name"]))

    def _sce_rows(self):
        self.ensure_one()
        rows = []
        for line in self.line_ids.sorted(key=lambda item: (item.sequence, item.id)):
            rows.append(
                {
                    "code": line.code or "",
                    "name": line.name or "",
                    "values": [
                        float(line.share_capital or 0),
                        float(line.share_premium or 0),
                        float(line.retained_earnings or 0),
                        float(line.other_equity or 0),
                        float(line.total or 0),
                    ],
                    "accounts": self._equity_account_details() if line.code == "closing" else [],
                    "style": "subtotal" if line.subtotal else "line",
                }
            )
        return rows

    def _statement_export_payload(self):
        self.ensure_one()
        rounding_label = "Whole pesos" if self.rounding == "1" else "Centavos"
        basis = "Posted entries only; {} draft entries excluded (PHP {:.2f}) | Rounding: {}".format(
            self.draft_count, self.draft_amount, rounding_label
        )
        assertions = [
            {
                "name": row.name,
                "expected": row.expected,
                "actual": row.actual,
                "difference": row.difference,
                "state": row.state,
            }
            for row in self.assertion_ids
        ]
        return {
            "company": self.company_id,
            "title": "Statement of Changes in Equity",
            "period": "For the period {} to {}".format(self.date_from.strftime("%d %B %Y"), self.date_to.strftime("%d %B %Y")),
            "basis": basis,
            "columns": ["Share capital", "Share premium", "Retained earnings", "Other equity", "Total"],
            "rows": self._sce_rows(),
            "assertions": assertions,
        }

    @api.depends("company_id", "date_from", "date_to", "posted_only", "rounding", "assertion_ids.state")
    def _compute_preview_html(self):
        from .report_a_paper import statement_html  # noqa: PLC0415

        for wizard in self:
            payload = wizard._statement_export_payload()
            wizard.preview_html = statement_html(
                payload["company"],
                payload["title"],
                payload["period"],
                payload["basis"],
                payload["columns"],
                payload["rows"],
                assertions=payload["assertions"],
                empty_message="Refresh the statement after choosing the period.",
            )

    def _equity_balances(self, as_of_date):
        """Display (credit positive) balance per equity class at the given date."""
        service = self.env["report.financial.balance"]
        options = self.env["report.financial.options"].create(
            {
                "company_id": self.company_id.id,
                "date_from": OPENING_OPTIONS_DATE,
                "date_to": as_of_date,
                "posted_only": self.posted_only,
                "rounding": self.rounding,
            }
        )
        result = {key: Decimal("0") for key in SCE_CLASS_KEYS}
        for row in service.get_account_balances(options):
            if row["account_type"] in EQUITY_ACCOUNT_TYPES:
                row_class = self.env["report.equity.classification"].classify_row(self.company_id, row)
                result[row_class] += -row["closing"]
        return {key: quantize(value) for key, value in result.items()}

    def _net_income(self):
        service = self.env["report.financial.balance"]
        rows = service.get_account_balances(self)
        return quantize(
            -sum((row["movement"] for row in rows if row["account_type"] in P_AND_L_TYPES), Decimal("0"))
        )

    def _balance_sheet_classes(self):
        """Equity lines per class from the Balance Sheet definition, current column."""
        definition = self.env["report.statement.definition"].search([("code", "=", "balance_sheet")], limit=1)
        if not definition:
            return {key: Decimal("0") for key in SCE_CLASS_KEYS}
        wizard = self.env["report.statement.wizard"].create(
            {
                "company_id": self.company_id.id,
                "date_from": self.date_from,
                "date_to": self.date_to,
                "definition_id": definition.id,
                "posted_only": self.posted_only,
                "rounding": self.rounding,
            }
        )
        wizard.action_generate()
        rows = {line.code: line for line in wizard.line_ids}

        def value(code):
            return Decimal(str(rows[code].mtd)) if code in rows else Decimal("0")

        return {
            "share_capital": quantize(value("share_capital")),
            "share_premium": quantize(value("additional_paid_in_capital")),
            "retained_earnings": quantize(value("retained_earnings") + value("current_year_result")),
            "other_equity": quantize(value("other_equity")),
        }

    def action_generate(self):
        self.ensure_one()
        opening = self._equity_balances(self.date_from - timedelta(days=1))
        closing_ledger = self._equity_balances(self.date_to)
        adjustments, register_total = self.env["report.prior.period.adjustment"].get_period_effects(
            self.company_id, self.date_from, self.date_to
        )
        net_income = self._net_income()
        targets = {}
        for key in SCE_CLASS_KEYS:
            targets[key] = quantize(closing_ledger[key] + (net_income if key == "retained_earnings" else Decimal("0")))
        dividends = {key: Decimal("0") for key in SCE_CLASS_KEYS}
        transfers = {key: Decimal("0") for key in SCE_CLASS_KEYS}
        for key in SCE_CLASS_KEYS:
            remaining = quantize(
                targets[key]
                - opening[key]
                - adjustments[key]
                - (net_income if key == "retained_earnings" else Decimal("0"))
            )
            if key == "retained_earnings":
                dividends[key] = quantize(min(remaining, Decimal("0")))
                transfers[key] = quantize(remaining - dividends[key])
            else:
                transfers[key] = remaining

        rows = [
            ("opening_as_reported", "Opening balance as previously reported", opening, False),
            ("prior_period_adjustment", "Prior-period adjustments", adjustments, False),
            (
                "restated_opening",
                "Restated opening balance",
                {key: opening[key] + adjustments[key] for key in SCE_CLASS_KEYS},
                True,
            ),
            ("net_income", "Net income for the period", {"retained_earnings": net_income}, False),
            ("dividends", "Dividends and distributions", dividends, False),
            ("transfers", "Other transfers", transfers, False),
            ("closing", "Closing balance", targets, True),
        ]
        commands = []
        sequence = 0
        for code, name, values, subtotal in rows:
            sequence += 10
            line_vals = {"sequence": sequence, "code": code, "name": name, "subtotal": subtotal}
            for key in SCE_CLASS_KEYS:
                line_vals[key] = float(quantize(values.get(key, Decimal("0"))))
            line_vals["total"] = float(sum((Decimal(str(line_vals[key])) for key in SCE_CLASS_KEYS), Decimal("0")))
            commands.append((0, 0, line_vals))
        self.line_ids.unlink()
        self.write({"line_ids": commands})

        # assertions
        self.assertion_ids.unlink()
        assertion_model = self.env["report.assertion"]
        context = {
            "company_id": self.company_id.id,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "sce_wizard_id": self.id,
        }
        closing_line = self.line_ids.filtered(lambda row: row.code == "closing")[:1]
        for class_key, class_label in SCE_CLASSES:
            expected = self._balance_sheet_classes()[class_key]
            actual = Decimal(str(closing_line[class_key])) if closing_line else Decimal("0")
            assertion_model.check(
                f"Closing {class_label} equals the balance sheet equity lines",
                "balance sheet equity",
                float(expected),
                float(actual),
                **context,
            )
        adjustment_line = self.line_ids.filtered(lambda row: row.code == "prior_period_adjustment")[:1]
        actual_adjustment = Decimal(str(adjustment_line.total)) if adjustment_line else Decimal("0")
        assertion_model.check(
            "Prior-period adjustment row equals the prior-period adjustment register total",
            "prior-period adjustment register",
            float(register_total),
            float(actual_adjustment),
            **context,
        )
        return {
            "type": "ir.actions.act_window",
            "name": "Statement of Changes in Equity",
            "res_model": "report.sce.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }
