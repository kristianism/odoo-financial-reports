# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import time
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase

BUDGETS = {
    "trial_balance": 25.0,
    "income_statement": 25.0,
    "balance_sheet": 25.0,
    "reconciliation_panel": 35.0,
    "flux_sheet": 25.0,
}


@tagged("post_install", "-at_install")
class TestVolumePerformance(FinancialReportCase):
    def _bulk_lines(self):
        move = self._post_move(
            date(2026, 1, 1),
            [(self.asset_account, 10.0, 0.0, "vol a"), (self.income_account, 0.0, 10.0, "vol i")],
        )
        asset_line = move.line_ids.filtered(lambda line: line.account_id == self.asset_account)[:1]
        income_line = move.line_ids.filtered(lambda line: line.account_id == self.income_account)[:1]
        self.env.flush_all()
        sql = """
            INSERT INTO account_move_line (
                id, move_id, account_id, company_id, currency_id, date, debit, credit, balance,
                amount_currency, amount_residual, name, display_type, parent_state,
                create_uid, write_uid, create_date, write_date, sequence
            )
            SELECT nextval(pg_get_serial_sequence('account_move_line', 'id')),
                   t.move_id, t.account_id, t.company_id, t.currency_id,
                   DATE '2026-01-01' + mod(g, 31),
                   %s, %s, %s, %s, %s,
                   t.name, t.display_type, t.parent_state, t.create_uid, t.write_uid,
                   now(), now(), t.sequence
            FROM account_move_line t CROSS JOIN generate_series(1, %s) g
            WHERE t.id = %s
        """
        for template, debit, credit, balance in (
            (asset_line, 10.0, 0.0, 10.0),
            (income_line, 0.0, 10.0, -10.0),
        ):
            self.env.cr.execute(
                sql,
                (
                    debit,
                    credit,
                    balance,
                    balance,
                    balance,
                    50000,
                    template.id,
                ),
            )
        self.env.invalidate_all()
        self.env.cr.execute(
            "SELECT COUNT(*) FROM account_move_line WHERE company_id = %s AND date BETWEEN %s AND %s",
            (self.company.id, date(2026, 1, 1), date(2026, 1, 31)),
        )
        return self.env.cr.fetchone()[0]

    def test_reports_render_within_budget_on_100k_journal_items(self):
        count = self._bulk_lines()
        self.assertGreaterEqual(count, 100000)
        timings = {}
        tb = self.env["report.trial.balance"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
                "posted_only": True,
            }
        )
        start = time.monotonic()
        tb._generate_lines()
        timings["trial_balance"] = round(time.monotonic() - start, 2)
        for key, definition_code in (("income_statement", "income_statement"), ("balance_sheet", "balance_sheet")):
            definition = self.env["report.statement.definition"].search(
                [("code", "=", definition_code)], limit=1
            )
            wizard = self.env["report.statement.wizard"].create(
                {
                    "company_id": self.company.id,
                    "date_from": date(2026, 1, 1),
                    "date_to": date(2026, 1, 31),
                    "definition_id": definition.id,
                    "posted_only": True,
                }
            )
            start = time.monotonic()
            wizard.action_generate()
            timings[key] = round(time.monotonic() - start, 2)
        panel = self.env["report.reconciliation.panel.wizard"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        start = time.monotonic()
        panel.action_generate()
        timings["reconciliation_panel"] = round(time.monotonic() - start, 2)
        self.company.write({"flux_review_threshold": 100.0})
        sheet = self.env["report.flux.sheet"].create(
            {
                "name": "Volume flux",
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        start = time.monotonic()
        sheet.action_generate()
        timings["flux_sheet"] = round(time.monotonic() - start, 2)
        print("VOLUME_PERF lines={} timings={}".format(count, timings))
        for key, budget in BUDGETS.items():
            self.assertLessEqual(
                timings[key],
                budget,
                "{} took {}s, budget {}s on {} journal items".format(timings[key], budget, timings[key], count),
            )
