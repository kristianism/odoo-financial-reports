# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestCrossTie(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        # chart-like codes: equity split prefixes match, the rest avoid the l10n_ph chart codes
        cls.cash = Account.create({"name": "XT Cash", "code": "109900", "account_type": "asset_cash"})
        cls.ppe = Account.create({"name": "XT PPE", "code": "159900", "account_type": "asset_fixed"})
        cls.depreciation = Account.create(
            {"name": "XT Depreciation", "code": "519900", "account_type": "expense_depreciation"}
        )
        cls.loan = Account.create({"name": "XT Loan", "code": "259900", "account_type": "liability_non_current"})
        cls.capital = cls._equity_account("XT Capital", "300000", "share_capital")
        cls.apic = cls._equity_account("XT APIC", "300001", "share_premium")
        cls.retained = cls._equity_account("XT Retained", "300002", "retained_earnings")
        cls.revenue = Account.create({"name": "XT Revenue", "code": "409900", "account_type": "income"})
        cls.expense = Account.create({"name": "XT Expense", "code": "509900", "account_type": "expense"})
        cls.config = cls.env["report.cash.flow.config"].create(
            {"company_id": cls.company.id, "account_ids": [(6, 0, [cls.cash.id])]}
        )

    def _options(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
        }
        vals.update(kw)
        return self.env["report.financial.options"].create(vals)

    def _seed_acceptance(self):
        # opening 2026-01-01: capital 5000, retained 1000 (cash 6000)
        self._post_move(date(2025, 2, 1), [(self.cash, 5000, 0, "capital"), (self.capital, 0, 5000, "capital")])
        self._post_move(date(2025, 3, 1), [(self.cash, 1000, 0, "ret"), (self.retained, 0, 1000, "ret")])
        # period: revenue 800, expense 300, dividend 400, PPE purchase 600, depreciation 100, loan 1000
        self._post_move(date(2026, 2, 1), [(self.cash, 800, 0, "rev"), (self.revenue, 0, 800, "rev")])
        self._post_move(date(2026, 2, 10), [(self.expense, 300, 0, "exp"), (self.cash, 0, 300, "exp")])
        self._post_move(date(2026, 3, 1), [(self.retained, 400, 0, "div"), (self.cash, 0, 400, "div")])
        self._post_move(date(2026, 3, 5), [(self.ppe, 600, 0, "buy"), (self.cash, 0, 600, "buy")])
        self._post_move(date(2026, 3, 20), [(self.depreciation, 100, 0, "dep"), (self.ppe, 0, 100, "dep")])
        self._post_move(date(2026, 3, 25), [(self.cash, 1000, 0, "loan"), (self.loan, 0, 1000, "loan")])

    def test_all_four_ties_pass_on_the_acceptance_dataset(self):
        self._seed_acceptance()
        service = self.env["report.statement.cross.tie"]
        result = service.run(self._options())
        self.assertEqual(len(result["ties"]), 4)
        self.assertTrue(result["all_pass"])
        self.assertEqual(result["failed_count"], 0)
        codes = {tie["code"] for tie in result["ties"]}
        self.assertEqual(
            codes,
            {
                "is_net_income_to_bs_movement",
                "is_net_income_to_cf_profit",
                "cf_net_change_to_cash",
                "sce_closing_to_bs_equity",
            },
        )
        by_code = {tie["code"]: tie for tie in result["ties"]}
        for tie in result["ties"]:
            self.assertEqual(tie["state"], "pass")
            self.assertEqual(tie["difference"], Decimal("0.00"))
        # net income = 800 - 300 - 100 = 400
        self.assertEqual(by_code["is_net_income_to_bs_movement"]["expected"], Decimal("400.00"))
        self.assertEqual(by_code["is_net_income_to_bs_movement"]["actual"], Decimal("400.00"))
        self.assertEqual(by_code["is_net_income_to_cf_profit"]["expected"], Decimal("400.00"))
        self.assertEqual(by_code["is_net_income_to_cf_profit"]["actual"], Decimal("400.00"))
        # net change in cash = 800 - 300 - 400 - 600 + 1000 = 500
        self.assertEqual(by_code["cf_net_change_to_cash"]["expected"], Decimal("500.00"))
        self.assertEqual(by_code["cf_net_change_to_cash"]["actual"], Decimal("500.00"))
        # closing equity = 5000 + (1000 - 400 + 400) = 6000
        self.assertEqual(by_code["sce_closing_to_bs_equity"]["expected"], Decimal("6000.00"))
        self.assertEqual(by_code["sce_closing_to_bs_equity"]["actual"], Decimal("6000.00"))

    def test_inconsistent_scenario_fails_at_least_one_tie_and_names_it(self):
        self._seed_acceptance()
        service = self.env["report.statement.cross.tie"]
        records = service.build(self._options())
        # tamper with the cash flow net change line shown to the user
        net_change_line = records["cf"].line_ids.filtered(
            lambda line: line.view == "indirect" and line.section == "summary" and line.code == "net_change_cash"
        )
        net_change_line.amount = 999.0
        ties = {tie["code"]: tie for tie in service.evaluate(records)}
        failed = [tie for tie in ties.values() if tie["state"] == "fail"]
        self.assertTrue(failed)
        self.assertIn("cf_net_change_to_cash", ties)
        self.assertEqual(ties["cf_net_change_to_cash"]["state"], "fail")
        self.assertEqual(ties["cf_net_change_to_cash"]["difference"], Decimal("-499.00"))
        self.assertIn("Cash flow net change equals closing cash less opening cash", ties["cf_net_change_to_cash"]["name"])
        # the other three ties still pass: the failure is isolated and named
        self.assertEqual(ties["is_net_income_to_bs_movement"]["state"], "pass")
        self.assertEqual(ties["sce_closing_to_bs_equity"]["state"], "pass")

    def test_tampering_with_net_income_fails_the_income_ties(self):
        self._seed_acceptance()
        service = self.env["report.statement.cross.tie"]
        records = service.build(self._options())
        net_income_row = records["is"].line_ids.filtered(lambda line: line.code == "net_income")
        net_income_row.write({"mtd": 0.0})
        ties = {tie["code"]: tie for tie in service.evaluate(records)}
        self.assertEqual(ties["is_net_income_to_bs_movement"]["state"], "fail")
        self.assertEqual(ties["is_net_income_to_cf_profit"]["state"], "fail")
        self.assertEqual(ties["cf_net_change_to_cash"]["state"], "pass")
        self.assertEqual(ties["sce_closing_to_bs_equity"]["state"], "pass")
