# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestFixedAssetRollforward(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.fa_account = Account.create(
            {"name": "FA Cost", "code": "159100", "account_type": "asset_non_current"}
        )
        cls.accum_account = Account.create(
            {"name": "FA Accumulated Depreciation", "code": "159200", "account_type": "asset_non_current"}
        )
        cls.dep_expense = Account.create({"name": "FA Depreciation Expense", "code": "669100", "account_type": "expense"})
        cls.disposal_loss = Account.create({"name": "FA Disposal Loss", "code": "669200", "account_type": "expense"})
        cls.disposal_gain = Account.create({"name": "FA Disposal Gain", "code": "469100", "account_type": "income_other"})
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "general")], limit=1
        )
        if not journal:
            journal = cls.env["account.journal"].create(
                {"name": "FA Journal", "code": "FAJ", "type": "general", "company_id": cls.company.id}
            )
        cls.fa_journal = journal
        cls.fa_group = cls.env["account.asset.group"].create(
            {"name": "Equipment", "company_id": cls.company.id}
        )
        cls.profile = cls.env["account.asset.profile"].create(
            {
                "name": "Equipment Monthly",
                "company_id": cls.company.id,
                "account_asset_id": cls.fa_account.id,
                "account_depreciation_id": cls.accum_account.id,
                "account_expense_depreciation_id": cls.dep_expense.id,
                "journal_id": journal.id,
                "group_ids": [(6, 0, [cls.fa_group.id])],
                "method": "linear",
                "method_time": "number",
                "method_period": "month",
                "method_number": 24,
                "prorata": False,
            }
        )
        # keep manual acquisition journal entries from auto-creating draft assets through the profile link
        cls.fa_account.asset_profile_id = False

    def _asset(self, name, purchase_value, date_start, method_number):
        asset = self.env["account.asset"].create(
            {
                "name": name,
                "profile_id": self.profile.id,
                "purchase_value": purchase_value,
                "date_start": date_start,
                "method_time": "number",
                "method_number": method_number,
                "method_period": "month",
                "prorata": False,
            }
        )
        asset.compute_depreciation_board()
        asset.validate()
        return asset

    def _post_acquisition(self, day, amount):
        return self._post_move(
            day, [(self.fa_account, amount, 0, "asset acquisition"), (self.asset_account, 0, amount, "bank")]
        )

    def _post_depreciation(self, asset, upto=None, start=None, end=None):
        posted = 0
        for line in asset.depreciation_line_ids:
            if line.type != "depreciate" or line.move_id:
                continue
            if upto and line.line_date > upto:
                continue
            if start and line.line_date < start:
                continue
            if end and line.line_date > end:
                continue
            line.create_move()
            posted += 1
        asset.invalidate_recordset()
        return posted

    @staticmethod
    def _accumulated(asset, until):
        total = Decimal("0")
        for line in asset.depreciation_line_ids:
            if line.type == "depreciate" and line.move_check and line.line_date <= until:
                total += Decimal(str(line.amount))
        return total.quantize(Decimal("0.01"))

    def test_rollforward_with_addition_disposal_and_full_month_charge(self):
        # Asset A: held before the period (opening), 600 over 24 months; 2025 charged (300 accumulated)
        asset_a = self._asset("Asset A", 600.0, date(2025, 1, 1), 24)
        self._post_acquisition(date(2025, 1, 1), 600.0)
        self._post_depreciation(asset_a, upto=date(2025, 12, 31))
        # Asset B: addition in the period, 1200 over 12 months; full-month charges Jan-Mar 2026 (100 each)
        asset_b = self._asset("Asset B", 1200.0, date(2026, 1, 1), 12)
        self._post_acquisition(date(2026, 1, 1), 1200.0)
        posted_b = self._post_depreciation(asset_b, start=date(2026, 1, 1), end=date(2026, 3, 31))
        self.assertEqual(posted_b, 3)
        # Asset C: held before the period and disposed in the period (early removal at 2026-02-15)
        asset_c = self._asset("Asset C", 240.0, date(2025, 1, 1), 24)
        self._post_acquisition(date(2025, 1, 1), 240.0)
        self._post_depreciation(asset_c, upto=date(2025, 12, 31))
        removal_wizard = (
            self.env["account.asset.remove"]
            .with_context(active_id=asset_c.id, active_ids=[asset_c.id], early_removal=True)
            .create(
                {
                    "date_remove": date(2026, 1, 31),
                    "sale_value": 0.0,
                    "posting_regime": "gain_loss_on_sale",
                    "account_plus_value_id": self.disposal_gain.id,
                    "account_min_value_id": self.disposal_loss.id,
                }
            )
        )
        removal_wizard.remove()
        asset_c.invalidate_recordset()
        removal_line = asset_c.depreciation_line_ids.filtered(lambda line: line.type == "remove")[:1]
        self.assertTrue(removal_line.move_id)
        if removal_line.move_id.state != "posted":
            removal_line.move_id.with_context(allow_asset=True).action_post()

        assets = self.env["account.asset"].with_context(active_test=False).search(
            [("company_id", "=", self.company.id)]
        )
        expected_opening = Decimal("0")
        expected_additions = Decimal("0")
        expected_disposals = Decimal("0")
        expected_charge = Decimal("0")
        for asset in assets:
            cost = Decimal(str(asset.purchase_value)).quantize(Decimal("0.01"))
            removed = asset.date_remove if asset.state == "removed" and asset.date_remove else False
            if asset.date_start < date(2026, 1, 1) and not (removed and removed < date(2026, 1, 1)):
                expected_opening += cost - self._accumulated(asset, date(2025, 12, 31))
            if date(2026, 1, 1) <= asset.date_start <= date(2026, 3, 31):
                expected_additions += cost
            for line in asset.depreciation_line_ids:
                if (
                    line.type == "depreciate"
                    and line.move_check
                    and date(2026, 1, 1) <= line.line_date <= date(2026, 3, 31)
                ):
                    expected_charge += Decimal(str(line.amount))
            if removed and date(2026, 1, 1) <= removed <= date(2026, 3, 31):
                expected_disposals += cost - self._accumulated(asset, removed)
        expected_opening = expected_opening.quantize(Decimal("0.01"))
        expected_additions = expected_additions.quantize(Decimal("0.01"))
        expected_disposals = expected_disposals.quantize(Decimal("0.01"))
        expected_charge = expected_charge.quantize(Decimal("0.01"))
        self.assertEqual(expected_opening, Decimal("420.00"))
        self.assertEqual(expected_additions, Decimal("1200.00"))
        self.assertGreaterEqual(expected_charge, Decimal("300.00"))

        wizard = self.env["report.fixed.asset.rollforward.wizard"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 3, 31),
            }
        )
        wizard.action_generate()
        self.assertEqual(len(wizard.line_ids), 1)
        line = wizard.line_ids[0]
        self.assertEqual(line.asset_class, "Equipment")
        self.assertEqual(line.asset_count, 3)
        self.assertEqual(Decimal(str(line.opening)).quantize(Decimal("0.01")), expected_opening)
        self.assertEqual(Decimal(str(line.additions)).quantize(Decimal("0.01")), expected_additions)
        self.assertEqual(Decimal(str(line.disposals)).quantize(Decimal("0.01")), expected_disposals)
        self.assertEqual(Decimal(str(line.depreciation)).quantize(Decimal("0.01")), expected_charge)
        # opening + additions - disposals - depreciation = closing
        closing_expected = expected_opening + expected_additions - expected_disposals - expected_charge
        self.assertEqual(Decimal(str(line.closing)).quantize(Decimal("0.01")), closing_expected)
        self.assertEqual(closing_expected, Decimal("1200.00"))
        # per-asset charge total equals posted depreciation equals accumulated depreciation credits
        self.assertEqual(Decimal(str(wizard.charge_total)).quantize(Decimal("0.01")), expected_charge)
        self.assertEqual(Decimal(str(wizard.posted_depreciation)).quantize(Decimal("0.01")), expected_charge)
        self.assertEqual(Decimal(str(wizard.accumulated_credit)).quantize(Decimal("0.01")), expected_charge)
        self.assertEqual(wizard.charge_difference, 0.0)
        self.assertEqual(wizard.accumulated_difference, 0.0)
        # closing net book value ties to the ledger
        self.assertEqual(wizard.nbv_difference, 0.0)
        self.assertEqual(wizard.nbv_state, "pass")
        self.assertEqual(Decimal(str(wizard.ledger_nbv)).quantize(Decimal("0.01")), closing_expected)
        self.assertEqual(Decimal(str(wizard.total_closing)).quantize(Decimal("0.01")), closing_expected)

    def test_oca_asset_report_is_wrapped_not_replaced(self):
        oca_action = self.env.ref("account_asset_management.wiz_account_asset_report_action")
        self.assertEqual(oca_action.res_model, "wiz.account.asset.report")
        ours = self.env.ref("odoo_financial_reports.action_report_fixed_asset_rollforward")
        self.assertNotEqual(oca_action.id, ours.id)
        self.assertEqual(ours.res_model, "report.fixed.asset.rollforward.wizard")
        self.assertFalse(
            self.env.ref("odoo_financial_reports.menu_report_fixed_asset_rollforward_assets", raise_if_not_found=False)
        )
        self.assertEqual(
            self.env.ref("odoo_financial_reports.menu_report_fixed_asset_rollforward").parent_id,
            self.env.ref("odoo_financial_reports.menu_financial_reports_accounting"),
        )
