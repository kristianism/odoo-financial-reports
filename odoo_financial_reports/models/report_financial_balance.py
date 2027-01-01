# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""One balance service for every report.

All figures come from posted (or explicitly draft-inclusive) journal items filtered by company and date at
query level. As-of versus for-the-period is derived from account.account.account_type, never from a list
of account codes. Off-balance accounts are excluded by rule before any tie.
"""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, models

# Balance-sheet types: the reported figure is the balance as at a date.
BALANCE_SHEET_TYPES = (
    "asset_receivable",
    "asset_cash",
    "asset_current",
    "asset_non_current",
    "asset_prepayments",
    "asset_fixed",
    "liability_payable",
    "liability_credit_card",
    "liability_current",
    "liability_non_current",
    "equity",
    "equity_unaffected",
)

# Income and expense types: the reported figure is the movement over the period.
INCOME_TYPES = (
    "income",
    "income_other",
    "expense",
    "expense_other",
    "expense_direct_cost",
    "expense_depreciation",
)

EXCLUDED_TYPES = ("off_balance",)

CENTAVO = Decimal("0.01")


def quantize(amount):
    """Quantize to centavos, half up, so float artifacts never leak into a tie."""
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportFinancialBalance(models.AbstractModel):
    _name = "report.financial.balance"
    _description = "Financial report balance service"

    @api.model
    def get_mode(self, account_type):
        """Return 'as_of' for balance-sheet types, 'movement' for income and expense, False otherwise."""
        if account_type in BALANCE_SHEET_TYPES:
            return "as_of"
        if account_type in INCOME_TYPES:
            return "movement"
        return False

    @api.model
    def get_draft_stats(self, options):
        """Count and total debit of draft journal items dated inside the report period."""
        if not options.company_id or not options.date_from or not options.date_to:
            return {"count": 0, "amount": Decimal("0")}
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT COUNT(DISTINCT am.id), COALESCE(SUM(aml.debit), 0)
            FROM account_move am
            JOIN account_move_line aml ON aml.move_id = am.id
            WHERE am.company_id = %s
              AND am.state = 'draft'
              AND am.date BETWEEN %s AND %s
            """,
            (options.company_id.id, options.date_from, options.date_to),
        )
        row = self.env.cr.fetchone()
        return {"count": int(row[0] or 0), "amount": quantize(row[1] or 0)}

    @api.model
    def _get_states(self, options):
        return ["posted"] if options.posted_only else ["posted", "draft"]

    @api.model
    def get_account_balances(self, options):
        """Return one row per account with opening, movement and closing, honouring the account type mode.

        For an as_of account the row is the balance at a date: opening before date_from, movement inside the
        period, closing at date_to. For a movement account the row is the period movement: opening 0,
        movement and closing both the sum over the period.
        """
        states = tuple(self._get_states(options))
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT aml.account_id,
                   COALESCE(SUM(aml.balance) FILTER (WHERE aml.date < %s), 0),
                   COALESCE(SUM(aml.balance) FILTER (WHERE aml.date BETWEEN %s AND %s), 0),
                   COALESCE(SUM(aml.balance) FILTER (WHERE aml.date <= %s), 0)
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND aml.date <= %s
              AND aml.parent_state IN %s
              AND aa.account_type NOT IN %s
            GROUP BY aml.account_id
            """,
            (
                options.date_from,
                options.date_from,
                options.date_to,
                options.date_to,
                options.company_id.id,
                options.date_to,
                states,
                EXCLUDED_TYPES,
            ),
        )
        raw = self.env.cr.fetchall()
        if not raw:
            return []

        account_ids = [r[0] for r in raw]
        accounts = (
            self.env["account.account"]
            .with_company(options.company_id)
            .browse(account_ids)
        )
        info = {}
        for account in accounts.read(["code", "name", "account_type", "group_id"]):
            group = account["group_id"]
            info[account["id"]] = {
                "code": account["code"] or "",
                "name": account["name"] or "",
                "account_type": account["account_type"] or "",
                "group_id": group[0] if group else False,
                "group_name": group[1] if group else "",
            }

        rows = []
        for account_id, opening, movement, closing in raw:
            meta = info.get(account_id)
            if not meta:
                continue
            mode = self.get_mode(meta["account_type"])
            if not mode:
                continue
            opening_d = quantize(opening)
            movement_d = quantize(movement)
            closing_d = quantize(closing)
            if mode == "movement":
                opening_d = Decimal("0")
                closing_d = movement_d
            rows.append(
                {
                    "account_id": account_id,
                    "code": meta["code"],
                    "name": meta["name"],
                    "account_type": meta["account_type"],
                    "group_id": meta["group_id"],
                    "group_name": meta["group_name"],
                    "mode": mode,
                    "opening": opening_d,
                    "movement": movement_d,
                    "closing": closing_d,
                }
            )
        rows.sort(key=lambda r: (r["code"], r["account_id"]))
        return rows

    @api.model
    def aggregate(self, rows, key):
        """Sum opening, movement and closing of rows grouped by the given key."""
        totals = {}
        for row in rows:
            bucket = totals.setdefault(
                row.get(key),
                {
                    "opening": Decimal("0"),
                    "movement": Decimal("0"),
                    "closing": Decimal("0"),
                    "account_count": 0,
                },
            )
            bucket["opening"] += row["opening"]
            bucket["movement"] += row["movement"]
            bucket["closing"] += row["closing"]
            bucket["account_count"] += 1
        return totals

    @api.model
    def get_type_totals(self, options):
        """Totals per account type for the options scope."""
        rows = self.get_account_balances(options)
        totals = self.aggregate(rows, "account_type")
        return dict(sorted(totals.items()))

    @api.model
    def get_group_totals(self, options):
        """Totals per account.group (prefix group) for the options scope, ordered by group name."""
        rows = self.get_account_balances(options)
        totals = self.aggregate(rows, "group_id")
        names = {}
        for row in rows:
            names[row["group_id"]] = row["group_name"]
        result = []
        for group_id, values in totals.items():
            entry = dict(values)
            entry["group_id"] = group_id
            entry["group_name"] = names.get(group_id, "")
            result.append(entry)
        result.sort(key=lambda r: (r["group_name"], r["group_id"] or 0))
        return result

    @api.model
    def get_account_turnover(self, options):
        """Gross debit and credit turnover per account inside the period, keyed by account id."""
        states = tuple(self._get_states(options))
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT aml.account_id,
                   COALESCE(SUM(aml.debit), 0),
                   COALESCE(SUM(aml.credit), 0)
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND aml.date BETWEEN %s AND %s
              AND aml.parent_state IN %s
              AND aa.account_type NOT IN %s
            GROUP BY aml.account_id
            """,
            (options.company_id.id, options.date_from, options.date_to, states, EXCLUDED_TYPES),
        )
        return {row[0]: {"debit": quantize(row[1]), "credit": quantize(row[2])} for row in self.env.cr.fetchall()}

    @api.model
    def get_journal_turnover(self, options):
        """Gross debit and credit turnover per journal inside the period, ordered by code."""
        states = tuple(self._get_states(options))
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT aml.journal_id,
                   COALESCE(SUM(aml.debit), 0),
                   COALESCE(SUM(aml.credit), 0)
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND aml.date BETWEEN %s AND %s
              AND aml.parent_state IN %s
              AND aa.account_type NOT IN %s
            GROUP BY aml.journal_id
            """,
            (options.company_id.id, options.date_from, options.date_to, states, EXCLUDED_TYPES),
        )
        raw = self.env.cr.fetchall()
        journals = {
            j.id: j
            for j in self.env["account.journal"]
            .with_company(options.company_id)
            .browse([row[0] for row in raw])
        }
        rows = []
        for journal_id, debit, credit in raw:
            journal = journals.get(journal_id)
            rows.append(
                {
                    "journal_id": journal_id,
                    "code": journal.code if journal else "",
                    "name": journal.name if journal else "",
                    "debit": quantize(debit),
                    "credit": quantize(credit),
                }
            )
        rows.sort(key=lambda r: (r["code"], r["journal_id"]))
        return rows

    @api.model
    def get_cumulative_type_totals(self, options):
        """Signed cumulative balance per account type from inception up to date_to, honouring state."""
        states = tuple(self._get_states(options))
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT aa.account_type, COALESCE(SUM(aml.balance), 0)
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND aml.date <= %s
              AND aml.parent_state IN %s
              AND aa.account_type NOT IN %s
            GROUP BY aa.account_type
            """,
            (options.company_id.id, options.date_to, states, EXCLUDED_TYPES),
        )
        return {row[0]: quantize(row[1]) for row in self.env.cr.fetchall()}
