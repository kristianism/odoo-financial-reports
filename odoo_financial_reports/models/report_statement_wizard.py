# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Statement wizard: runs a native statement definition over the shared balance service.

Columns: month to date, year to date, prior-year month to date and prior-year year to date. The year start
comes from the company fiscal-year configuration. A balance sheet uses the same values as-of: its
month-to-date column is the balance at date_to and its prior-month-to-date column the balance at the
prior-year date. Each run builds its lines and an assertion block.
"""

from decimal import Decimal

from dateutil.relativedelta import relativedelta
from odoo import api, fields, models

from .report_statement_definition import evaluate_formula

INCOME_STATEMENT_TYPES = (
    "income",
    "income_other",
    "expense",
    "expense_other",
    "expense_direct_cost",
    "expense_depreciation",
)


class ReportStatementLine(models.TransientModel):
    _name = "report.statement.line"
    _description = "Financial statement line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("report.statement.wizard", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Row code")
    name = fields.Char(string="Row")
    line_type = fields.Selection(
        selection=[
            ("account_type", "Account types"),
            ("computed", "Computed"),
            ("section", "Section"),
        ],
        string="Type",
    )
    mtd = fields.Float(string="Month to date", digits=(16, 2))
    ytd = fields.Float(string="Year to date", digits=(16, 2))
    prior_mtd = fields.Float(string="Prior-year month to date", digits=(16, 2))
    prior_ytd = fields.Float(string="Prior-year year to date", digits=(16, 2))


class ReportStatementWizard(models.TransientModel):
    _name = "report.statement.wizard"
    _inherit = ["report.financial.options.mixin", "report.statement.export.mixin"]
    _description = "Financial statement"

    definition_id = fields.Many2one(
        "report.statement.definition",
        required=True,
        string="Definition",
        default=lambda self: self.env["report.statement.definition"]
        .search([("code", "=", "income_statement")], limit=1)
        .id,
    )
    ytd_date_from = fields.Date(compute="_compute_ytd_date_from", store=False, string="Year start")
    line_ids = fields.One2many("report.statement.line", "wizard_id", string="Lines")
    assertion_ids = fields.One2many("report.assertion", "statement_wizard_id", string="Assertions")
    preview_html = fields.Html(
        compute="_compute_preview_html", sanitize=False, sanitize_attributes=False, readonly=True, string="Statement preview"
    )

    @api.depends("company_id", "date_to")
    def _compute_ytd_date_from(self):
        for wizard in self:
            if wizard.company_id and wizard.date_to:
                dates = wizard.company_id.compute_fiscalyear_dates(wizard.date_to)
                wizard.ytd_date_from = dates.get("date_from")
            else:
                wizard.ytd_date_from = False

    def _scope_options(self, create=True):
        """Options records for each column scope: mtd, ytd, prior_mtd, prior_ytd."""
        self.ensure_one()
        options_model = self.env["report.financial.options"]
        base = {
            "company_id": self.company_id.id,
            "posted_only": self.posted_only,
            "rounding": self.rounding,
        }
        builder = options_model.create if create else options_model.new
        scopes = {"mtd": self}
        if self.ytd_date_from:
            scopes["ytd"] = builder(dict(base, date_from=self.ytd_date_from, date_to=self.date_to))
        else:
            scopes["ytd"] = self
        if self.comparative_date_from and self.comparative_date_to:
            scopes["prior_mtd"] = builder(
                dict(base, date_from=self.comparative_date_from, date_to=self.comparative_date_to)
            )
            prior_year_start = self.ytd_date_from - relativedelta(years=1) if self.ytd_date_from else False
            scopes["prior_ytd"] = builder(
                dict(
                    base,
                    date_from=prior_year_start or self.comparative_date_from,
                    date_to=self.comparative_date_to,
                )
            )
        else:
            scopes["prior_mtd"] = scopes["prior_ytd"] = self
        return scopes

    def _scope_balances(self, options):
        """Balance rows for one scope (per account: code, type, closing)."""
        return self.env["report.financial.balance"].get_account_balances(options)

    def _select_rows(self, balance_rows, def_line):
        """Accounts matched by an account-type row: account type range, optionally narrowed by code prefixes."""
        types = def_line._account_type_list()
        prefixes = tuple(def_line._account_prefix_list())
        equity_class = def_line.equity_class
        selected = []
        for row in balance_rows:
            if row["account_type"] not in types:
                continue
            if prefixes and not row["code"].startswith(prefixes):
                continue
            if equity_class:
                row_class = self.env["report.equity.classification"].classify_row(self.company_id, row)
                if row_class != equity_class:
                    continue
            selected.append(row)
        return selected

    def _type_totals_from_balances(self, balance_rows):
        totals = {}
        for row in balance_rows:
            totals[row["account_type"]] = totals.get(row["account_type"], Decimal("0")) + row["closing"]
        return totals


    def _preview_columns(self):
        self.ensure_one()
        if self.definition_id.statement_type == "balance_sheet":
            return ["Balance", "Prior year"]
        return ["Month to date", "Year to date", "Prior-year month", "Prior-year YTD"]

    def _preview_scope_map(self):
        if self.definition_id.statement_type == "balance_sheet":
            return [("mtd", 0), ("prior_mtd", 1)]
        return [("mtd", 0), ("ytd", 1), ("prior_mtd", 2), ("prior_ytd", 3)]

    def _collect_preview_rows(self):
        self.ensure_one()
        scopes = self._scope_options(create=False)
        balances = {name: self._scope_balances(options) for name, options in scopes.items()}
        scope_map = self._preview_scope_map()
        width = len(scope_map)
        values = {name: {} for name in scopes}
        rows = []
        for def_line in self.definition_id.line_ids.sorted(key=lambda row: (row.sequence, row.id)):
            amounts = {}
            for scope in scopes:
                if def_line.line_type == "account_type":
                    balance_scope = scope
                    if self.definition_id.statement_type == "balance_sheet" and def_line.code in (
                        "income_ledger",
                        "expense_ledger",
                    ):
                        balance_scope = {"mtd": "ytd", "prior_mtd": "prior_ytd"}.get(scope, scope)
                    raw = sum(
                        (row["closing"] for row in self._select_rows(balances[balance_scope], def_line)),
                        Decimal("0"),
                    )
                    amounts[scope] = -raw if def_line.sign == "flip" else raw
                elif def_line.line_type == "computed":
                    amounts[scope] = evaluate_formula(def_line.formula, values[scope])
                else:
                    amounts[scope] = Decimal("0")
                values[scope][def_line.code] = amounts[scope]
            if def_line.hidden:
                continue
            detail_accounts = []
            if def_line.line_type == "account_type":
                account_map = {}
                sign = Decimal("-1") if def_line.sign == "flip" else Decimal("1")
                for scope, col_index in scope_map:
                    for balance_row in self._select_rows(balances[scope], def_line):
                        entry = account_map.setdefault(
                            balance_row["account_id"],
                            {
                                "code": balance_row["code"],
                                "name": balance_row["name"],
                                "values": [Decimal("0")] * width,
                            },
                        )
                        entry["values"][col_index] += sign * balance_row["closing"]
                detail_accounts = [
                    {
                        "code": item["code"],
                        "name": item["name"],
                        "values": [float(value) for value in item["values"]],
                    }
                    for item in sorted(account_map.values(), key=lambda entry: (entry["code"], entry["name"]))
                    if any(value != 0 for value in item["values"])
                ]
            style = "line"
            if def_line.code == "gross_profit":
                style = "subtotal"
            elif def_line.code in ("net_income", "total_assets", "total_liabilities", "total_equity", "total_liabilities_equity"):
                style = "total"
            rows.append(
                {
                    "code": def_line.code,
                    "name": def_line.name,
                    "values": [float(amounts[scope]) for scope, _index in scope_map],
                    "accounts": detail_accounts,
                    "style": style,
                }
            )
        return rows

    def _statement_export_payload(self):
        self.ensure_one()
        company = self.company_id
        title = self.definition_id.name
        if self.definition_id.statement_type == "balance_sheet":
            period = "As at {}".format(self.date_to.strftime("%d %B %Y"))
        else:
            period = "For the period {} to {} (year to date from {})".format(
                self.date_from.strftime("%d %B %Y"), self.date_to.strftime("%d %B %Y"), self.ytd_date_from
            )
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
            "company": company,
            "title": title,
            "period": period,
            "basis": basis,
            "columns": self._preview_columns(),
            "rows": self._collect_preview_rows(),
            "assertions": assertions,
        }

    @api.depends("company_id", "definition_id", "date_from", "date_to", "posted_only", "rounding", "assertion_ids.state")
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
                empty_message="Change the period or definition, then click Refresh statement.",
            )

    def _generate_lines(self):
        self.ensure_one()
        scopes = self._scope_options()
        balances = {name: self._scope_balances(options) for name, options in scopes.items()}
        type_totals = {name: self._type_totals_from_balances(rows) for name, rows in balances.items()}
        values = {name: {} for name in scopes}
        commands = []
        sequence = 0
        for def_line in self.definition_id.line_ids.sorted(key=lambda row: (row.sequence, row.id)):
            amounts = {}
            for scope in scopes:
                if def_line.line_type == "account_type":
                    balance_scope = scope
                    if self.definition_id.statement_type == "balance_sheet" and def_line.code in (
                        "income_ledger",
                        "expense_ledger",
                    ):
                        balance_scope = {"mtd": "ytd", "prior_mtd": "prior_ytd"}.get(scope, scope)
                    raw = sum(
                        (row["closing"] for row in self._select_rows(balances[balance_scope], def_line)),
                        Decimal("0"),
                    )
                    amounts[scope] = -raw if def_line.sign == "flip" else raw
                elif def_line.line_type == "computed":
                    amounts[scope] = evaluate_formula(def_line.formula, values[scope])
                else:
                    amounts[scope] = Decimal("0")
                values[scope][def_line.code] = amounts[scope]
            if def_line.hidden:
                continue
            sequence += 10
            commands.append(
                (
                    0,
                    0,
                    {
                        "sequence": sequence,
                        "code": def_line.code,
                        "name": def_line.name,
                        "line_type": def_line.line_type,
                        "mtd": float(amounts["mtd"]),
                        "ytd": float(amounts["ytd"]),
                        "prior_mtd": float(amounts["prior_mtd"]),
                        "prior_ytd": float(amounts["prior_ytd"]),
                    },
                )
            )
        self.line_ids.unlink()
        self.write({"line_ids": commands})
        return type_totals

    def _build_assertions(self, type_totals):
        self.ensure_one()
        self.assertion_ids.unlink()
        assertion_model = self.env["report.assertion"]
        context = {
            "company_id": self.company_id.id,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "statement_wizard_id": self.id,
        }
        statement_type = self.definition_id.statement_type
        assertions = assertion_model.browse()
        if statement_type == "income_statement":
            net_line = self.line_ids.filtered(lambda row: row.code == "net_income")[:1]
            ledger_net = {
                scope: -sum((totals.get(key, Decimal("0")) for key in INCOME_STATEMENT_TYPES), Decimal("0"))
                for scope, totals in type_totals.items()
            }
            assertions |= assertion_model.check(
                "Net income equals the movement in income and expense accounts (month to date)",
                "ledger movement",
                float(ledger_net.get("mtd", Decimal("0"))),
                float(net_line.mtd if net_line else Decimal("0")),
                **context,
            )
            assertions |= assertion_model.check(
                "Net income equals the movement in income and expense accounts (year to date)",
                "ledger movement",
                float(ledger_net.get("ytd", Decimal("0"))),
                float(net_line.ytd if net_line else Decimal("0")),
                **context,
            )
        elif statement_type == "balance_sheet":
            assets_line = self.line_ids.filtered(lambda row: row.code == "total_assets")[:1]
            liabilities_line = self.line_ids.filtered(lambda row: row.code == "total_liabilities")[:1]
            equity_line = self.line_ids.filtered(lambda row: row.code == "total_equity")[:1]
            for column, date_value in (("mtd", self.date_to), ("prior_mtd", self.comparative_date_to)):
                if column == "prior_mtd" and not date_value:
                    continue
                expected = (liabilities_line[column] if liabilities_line else 0.0) + (
                    equity_line[column] if equity_line else 0.0
                )
                actual = assets_line[column] if assets_line else 0.0
                assertions |= assertion_model.check(
                    f"Assets equal liabilities and equity (as at {date_value})",
                    "ledger equation",
                    float(expected),
                    float(actual),
                    company_id=self.company_id.id,
                    date_from=date_value,
                    date_to=date_value,
                    statement_wizard_id=self.id,
                )
        return assertions

    def _reopen_action(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Financial Statement",
            "res_model": "report.statement.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_generate(self):
        self.ensure_one()
        type_totals = self._generate_lines()
        self._build_assertions(type_totals)
        return self._reopen_action()
