# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Statement cross-tie suite.

Proves the four statements agree with each other, not only with the ledger:
1. Income statement net income ties to the balance sheet current-year result.
2. Income statement net income ties to the cash flow indirect profit line.
3. Cash flow net change in cash equals closing cash less opening cash.
4. Statement of changes in equity closing ties to balance sheet equity.

Each tie returns a code, a name, the expected and actual figures, the difference to 0.01 PHP and pass/fail,
so a failed tie names itself. The suite is evaluated on the statement wizard records, so tampering with a
shown statement line makes the matching tie fail.
"""

from decimal import Decimal

from odoo import api, models

from .report_cash_flow_engine import quantize

TIE_DEFINITIONS = [
    ("is_net_income_to_bs_movement", "Income statement net income ties to the balance sheet current-year result"),
    ("is_net_income_to_cf_profit", "Income statement net income ties to the cash flow profit for the period"),
    ("cf_net_change_to_cash", "Cash flow net change equals closing cash less opening cash"),
    ("sce_closing_to_bs_equity", "Statement of changes in equity closing ties to balance sheet equity"),
]


class ReportStatementCrossTie(models.AbstractModel):
    _name = "report.statement.cross.tie"
    _description = "Statement cross-tie suite"

    @api.model
    def build(self, options):
        """Generate the four statement wizards for the options period and return them by key."""
        env = self.env
        values = {
            "company_id": options.company_id.id,
            "date_from": options.date_from,
            "date_to": options.date_to,
            "posted_only": options.posted_only,
            "rounding": options.rounding,
        }
        definitions = env["report.statement.definition"]
        is_def = definitions.search([("code", "=", "income_statement")], limit=1)
        bs_def = definitions.search([("code", "=", "balance_sheet")], limit=1)
        is_wizard = env["report.statement.wizard"].create(dict(values, definition_id=is_def.id))
        is_wizard.action_generate()
        bs_wizard = env["report.statement.wizard"].create(dict(values, definition_id=bs_def.id))
        bs_wizard.action_generate()
        cf_wizard = env["report.cash.flow.wizard"].create(values)
        cf_wizard.action_generate()
        sce_wizard = env["report.sce.wizard"].create(values)
        sce_wizard.action_generate()
        return {"is": is_wizard, "bs": bs_wizard, "cf": cf_wizard, "sce": sce_wizard}

    @api.model
    def evaluate(self, records):
        """Return the four ties evaluated on the given statement records."""
        is_rows = {line.code: line for line in records["is"].line_ids}
        bs_rows = {line.code: line for line in records["bs"].line_ids}
        cf_lines = records["cf"].line_ids.filtered(lambda line: line.view == "indirect")
        cf_summary = {line.code: line for line in cf_lines if line.section == "summary"}
        cf_profit = cf_lines.filtered(lambda line: line.code == "profit_for_period")[:1]
        sce_rows = {line.code: line for line in records["sce"].line_ids}

        def value(mapping, code, field):
            if code not in mapping:
                return Decimal("0")
            return Decimal(str(mapping[code][field] or 0.0))

        expected_values = {
            "is_net_income_to_bs_movement": (
                value(is_rows, "net_income", "mtd"),
                value(bs_rows, "current_year_result", "mtd"),
            ),
            "is_net_income_to_cf_profit": (
                value(is_rows, "net_income", "mtd"),
                Decimal(str(cf_profit.amount)) if cf_profit else Decimal("0"),
            ),
            "cf_net_change_to_cash": (
                value(cf_summary, "net_change_cash", "amount"),
                value(cf_summary, "closing_cash", "amount") - value(cf_summary, "opening_cash", "amount"),
            ),
            "sce_closing_to_bs_equity": (
                value(sce_rows, "closing", "total"),
                value(bs_rows, "total_equity", "mtd"),
            ),
        }
        ties = []
        for code, name in TIE_DEFINITIONS:
            expected, actual = expected_values[code]
            expected = quantize(expected)
            actual = quantize(actual)
            difference = quantize(actual - expected)
            ties.append(
                {
                    "code": code,
                    "name": name,
                    "expected": expected,
                    "actual": actual,
                    "difference": difference,
                    "state": "pass" if difference == 0 else "fail",
                }
            )
        return ties

    @api.model
    def run(self, options):
        """Build all four statements for the period and return the tie results."""
        records = self.build(options)
        ties = self.evaluate(records)
        return {
            "ties": ties,
            "all_pass": all(tie["state"] == "pass" for tie in ties),
            "failed_count": len([tie for tie in ties if tie["state"] == "fail"]),
        }
