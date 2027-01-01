# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Cash flow wizard: builds the indirect presentation and the direct validation from one allocation dataset."""

from decimal import Decimal

from odoo import api, fields, models

from .report_cash_flow_engine import (
    DEPRECIATION_TYPES,
    P_AND_L_TYPES,
    WORKING_CAPITAL_LABELS,
    WORKING_CAPITAL_TYPES,
    quantize,
)


class ReportCashFlowLine(models.TransientModel):
    _name = "report.cash.flow.line"
    _description = "Cash flow statement line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("report.cash.flow.wizard", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    view = fields.Selection(
        selection=[("indirect", "Indirect presentation"), ("direct", "Direct validation")],
        string="View",
    )
    section = fields.Selection(
        selection=[
            ("operating", "Operating"),
            ("investing", "Investing"),
            ("financing", "Financing"),
            ("summary", "Summary"),
        ],
        string="Section",
    )
    code = fields.Char(string="Code")
    name = fields.Char(string="Line")
    amount = fields.Float(digits=(16, 2))
    subtotal = fields.Boolean(string="Subtotal")


class ReportCashFlowWizard(models.TransientModel):
    _name = "report.cash.flow.wizard"
    _inherit = ["report.financial.options.mixin", "report.statement.export.mixin"]
    _description = "Cash flow statement"

    config_id = fields.Many2one("report.cash.flow.config", string="Configuration")
    line_ids = fields.One2many("report.cash.flow.line", "wizard_id", string="Lines")
    assertion_ids = fields.One2many("report.assertion", "cash_flow_id", string="Assertions")
    preview_html = fields.Html(
        compute="_compute_preview_html", sanitize=False, sanitize_attributes=False, readonly=True, string="Cash flow preview"
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get("ofr_skip_autogenerate"):
            for record in records:
                if not record.line_ids:
                    record.action_generate()
        return records

    def _cash_flow_rows(self, view):
        self.ensure_one()
        rows = []
        labels = {
            "operating": "Operating activities",
            "investing": "Investing activities",
            "financing": "Financing activities",
            "summary": "Cash summary",
        }
        last_section = None
        for line in self.line_ids.filtered(lambda item: item.view == view).sorted(key=lambda item: (item.sequence, item.id)):
            if line.section != last_section:
                rows.append(
                    {
                        "code": "",
                        "name": labels.get(line.section, line.section or ""),
                        "values": [],
                        "accounts": [],
                        "style": "section",
                    }
                )
                last_section = line.section
            rows.append(
                {
                    "code": line.code or "",
                    "name": line.name or "",
                    "values": [line.amount or 0.0],
                    "accounts": [],
                    "style": "subtotal" if line.subtotal else "line",
                }
            )
        return rows

    def _statement_export_payload(self):
        self.ensure_one()
        rows = self._cash_flow_rows("indirect")
        direct = self._cash_flow_rows("direct")
        if direct:
            rows.append({"code": "", "name": "Direct validation", "values": [], "accounts": [], "style": "section"})
            rows.extend(direct)
        rounding_label = "Whole pesos" if self.rounding == "1" else "Centavos"
        basis = "Posted entries only; {} draft entries excluded (PHP {:.2f}) | Rounding: {} | Configuration: {}".format(
            self.draft_count,
            self.draft_amount,
            rounding_label,
            self.config_id.name if self.config_id else "company default",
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
            "title": "Statement of Cash Flows",
            "period": "For the period {} to {}".format(self.date_from.strftime("%d %B %Y"), self.date_to.strftime("%d %B %Y")),
            "basis": basis,
            "columns": ["Amount"],
            "rows": rows,
            "assertions": assertions,
        }

    @api.depends("company_id", "date_from", "date_to", "posted_only", "rounding", "config_id", "assertion_ids.state")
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
                empty_message="Refresh the statement after choosing the period and cash flow configuration.",
            )

    def _get_config(self, engine):
        self.ensure_one()
        return self.config_id or engine.get_config(self.company_id)

    def _account_names(self, account_ids):
        accounts = self.env["account.account"].with_company(self.company_id).browse(sorted(account_ids))
        return {row["id"]: row for row in accounts.read(["code", "name"])}

    def _group_allocations(self, allocations, category, account_names):
        grouped = {}
        for allocation in allocations:
            if allocation["category"] != category:
                continue
            account_id = allocation["counterpart_account_id"]
            entry = grouped.setdefault(
                account_id,
                {
                    "code": account_names.get(account_id, {}).get("code") or "",
                    "name": account_names.get(account_id, {}).get("name") or str(account_id),
                    "amount": Decimal("0"),
                },
            )
            entry["amount"] += allocation["amount"]
        return [grouped[key] for key in sorted(grouped, key=lambda k: (grouped[k]["code"], k))]

    def _statement_lines(self, allocations, indirect_activities, direct_activities, cash, net_change, account_names):
        """Return a list of line value dicts for both views and both sections."""
        lines = []

        def add(view, section, code, name, amount, subtotal=False):
            lines.append(
                {
                    "view": view,
                    "section": section,
                    "code": code,
                    "name": name,
                    "amount": float(quantize(amount)),
                    "subtotal": subtotal,
                }
            )

        # indirect operating activities: profit, depreciation add-back and working capital changes
        for code, name, amount in indirect_activities:
            add("indirect", "operating", code, name, amount)
        add(
            "indirect",
            "operating",
            "operating_subtotal",
            "Net cash from operating activities",
            sum((value for _code, _name, value in indirect_activities), Decimal("0")),
            subtotal=True,
        )
        # investing and financing: same allocation groups in both views (gross counterpart lines)
        for view in ("indirect", "direct"):
            for section in ("investing", "financing"):
                groups = direct_activities[section]
                for index, group in enumerate(groups, start=1):
                    add(
                        view,
                        section,
                        f"{section[:3]}_{index}",
                        group["name"],
                        group["amount"],
                    )
                add(
                    view,
                    section,
                    f"{section}_subtotal",
                    f"Net cash from {section} activities",
                    sum((g["amount"] for g in groups), Decimal("0")),
                    subtotal=True,
                )
        # direct operating activities: allocation groups by counterpart account
        operating_groups = direct_activities["operating"]
        for index, group in enumerate(operating_groups, start=1):
            add("direct", "operating", f"operating_{index}", group["name"], group["amount"])
        add(
            "direct",
            "operating",
            "operating_subtotal",
            "Net cash from operating activities",
            sum((g["amount"] for g in operating_groups), Decimal("0")),
            subtotal=True,
        )
        for view in ("indirect", "direct"):
            add(view, "summary", "net_change_cash", "Net increase (decrease) in cash", net_change)
            add(view, "summary", "opening_cash", "Cash at beginning of period", cash["opening"])
            add(view, "summary", "closing_cash", "Cash at end of period", cash["closing"])
        return lines

    def action_generate(self):
        self.ensure_one()
        engine = self.env["report.cash.flow.engine"]
        config = self._get_config(engine)
        data = engine.allocate(self, config)
        allocations = data["allocations"]
        cash = engine.get_cash_balances(self, config)
        balances = self.env["report.financial.balance"].get_account_balances(self)
        account_names = self._account_names({a["counterpart_account_id"] for a in allocations})

        # indirect operating activities from the ledger
        profit = -sum(
            (row["movement"] for row in balances if row["account_type"] in P_AND_L_TYPES), Decimal("0")
        )
        depreciation = sum(
            (row["movement"] for row in balances if row["account_type"] in DEPRECIATION_TYPES), Decimal("0")
        )
        indirect_activities = [
            ("profit_for_period", "Profit for the period", profit),
            ("add_depreciation", "Add back depreciation", depreciation),
        ]
        for account_type in WORKING_CAPITAL_TYPES:
            movement = sum(
                (row["movement"] for row in balances if row["account_type"] == account_type), Decimal("0")
            )
            if movement:
                indirect_activities.append(
                    (f"change_{account_type}", WORKING_CAPITAL_LABELS[account_type], -movement)
                )

        direct_activities = {
            category: self._group_allocations(allocations, category, account_names)
            for category in ("operating", "investing", "financing")
        }
        net_change = sum(
            (a["amount"] for a in allocations if a["category"] in ("operating", "investing", "financing")),
            Decimal("0"),
        )
        net_change = quantize(net_change)
        line_values = self._statement_lines(
            allocations, indirect_activities, direct_activities, cash, net_change, account_names
        )
        commands = []
        for view in ("indirect", "direct"):
            sequence = 0
            for values in line_values:
                if values["view"] != view:
                    continue
                sequence += 10
                values = dict(values)
                values["sequence"] = sequence
                commands.append((0, 0, values))
        self.line_ids.unlink()
        self.write({"line_ids": commands})

        self.assertion_ids.unlink()
        context = {
            "company_id": self.company_id.id,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "cash_flow_id": self.id,
        }
        assertion_model = self.env["report.assertion"]
        assertion_model.check(
            "Net change in cash equals closing cash less opening cash",
            "cash balances",
            float(cash["closing"] - cash["opening"]),
            float(net_change),
            **context,
        )
        assertion_model.check(
            "Allocated liquidity lines equal the movement of the cash accounts",
            "liquidity accounts movement",
            float(cash["movement"]),
            float(net_change),
            **context,
        )
        return {
            "type": "ir.actions.act_window",
            "name": "Statement of Cash Flows",
            "res_model": "report.cash.flow.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }
