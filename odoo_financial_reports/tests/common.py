# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.tests.common import TransactionCase


class FinancialReportCase(TransactionCase):
    """Shared synthetic fixtures: one company, its journal, four accounts and a helper to post moves."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.journal = cls.env["account.journal"].create(
            {
                "name": "FR Test Journal",
                "code": "FRTJ",
                "type": "general",
                "company_id": cls.company.id,
            }
        )
        Account = cls.env["account.account"].with_company(cls.company)
        cls.asset_account = Account.create(
            {"name": "FR Test Bank", "code": "FRT1000", "account_type": "asset_cash"}
        )
        cls.equity_account = Account.create(
            {"name": "FR Test Equity", "code": "FRT3000", "account_type": "equity"}
        )
        cls.income_account = Account.create(
            {"name": "FR Test Revenue", "code": "FRT4000", "account_type": "income"}
        )
        cls.expense_account = Account.create(
            {"name": "FR Test Expense", "code": "FRT5000", "account_type": "expense"}
        )

    # ---- helpers -----------------------------------------------------------------
    @classmethod
    def _equity_account(cls, name, code, classification):
        """Equity account classified by an account group (chart-independent mapping)."""
        group = cls.env["account.group"].with_company(cls.company).create(
            {
                "name": "{} group".format(name),
                "code_prefix_start": code,
                "code_prefix_end": code,
            }
        )
        account = cls.env["account.account"].with_company(cls.company).create(
            {"name": name, "code": code, "account_type": "equity"}
        )
        cls.env["report.equity.classification"].create(
            {
                "company_id": cls.company.id,
                "account_group_id": group.id,
                "classification": classification,
            }
        )
        return account


    def _options(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
        }
        vals.update(kw)
        return self.env["report.financial.options"].create(vals)

    def _post_move(self, day, lines, company=None, journal=None, post=True):
        """Create a journal entry. lines is a list of (account, debit, credit, label)."""
        company = company or self.company
        move = (
            self.env["account.move"]
            .with_company(company)
            .create(
                {
                    "move_type": "entry",
                    "journal_id": (journal or self.journal).id,
                    "date": day,
                    "line_ids": [
                        (
                            0,
                            0,
                            {
                                "account_id": account.id,
                                "debit": debit,
                                "credit": credit,
                                "name": label,
                            },
                        )
                        for account, debit, credit, label in lines
                    ],
                }
            )
        )
        if post:
            move.action_post()
        return move

    def _rows_by_account(self, options):
        service = self.env["report.financial.balance"]
        return {row["account_id"]: row for row in service.get_account_balances(options)}
