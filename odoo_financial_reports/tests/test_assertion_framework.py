# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestAssertionFramework(FinancialReportCase):
    def setUp(self):
        super().setUp()
        self.Assertion = self.env["report.assertion"]

    def test_difference_is_quantised_to_centavo(self):
        assertion = self.Assertion.check("centavo tolerance", "ledger", 100.00, 100.004)
        self.assertEqual(assertion.difference, 0.0)
        self.assertEqual(assertion.state, "pass")

    def test_assertion_fails_on_any_nonzero_difference(self):
        assertion = self.Assertion.check("one centavo off", "ledger", 100.00, 100.01)
        self.assertEqual(assertion.difference, 0.01)
        self.assertEqual(assertion.state, "fail")

    def test_posting_one_extra_line_breaks_the_assertion_with_expected_difference(self):
        self._post_move(
            date(2026, 2, 1),
            [(self.asset_account, 500, 0, "sale"), (self.income_account, 0, 500, "sale")],
        )
        options = self._options()
        service = self.env["report.financial.balance"]
        assets_before = sum(r["closing"] for r in service.get_account_balances(options) if r["account_type"] == "asset_cash")
        first = self.Assertion.check("assets tie", "cash control", 500.00, assets_before)
        self.assertEqual(first.state, "pass")

        self._post_move(
            date(2026, 2, 2),
            [(self.asset_account, 125, 0, "extra"), (self.income_account, 0, 125, "extra")],
        )
        assets_after = sum(
            r["closing"] for r in service.get_account_balances(options) if r["account_type"] == "asset_cash"
        )
        second = self.Assertion.check("assets tie", "cash control", 500.00, assets_after)
        self.assertEqual(second.difference, 125.0)
        self.assertEqual(second.state, "fail")

    def test_report_cannot_render_without_assertion_block(self):
        with self.assertRaises(UserError):
            self.Assertion.require_pass(self.Assertion.browse())

    def test_report_cannot_render_with_a_failing_assertion(self):
        assertion = self.Assertion.check("broken", "ledger", 10.00, 11.00)
        with self.assertRaises(UserError):
            self.Assertion.require_pass(assertion)

    def test_report_renders_when_all_assertions_pass(self):
        a1 = self.Assertion.check("a", "ledger", 10.00, 10.00)
        a2 = self.Assertion.check("b", "ledger", 20.00, 20.00)
        self.assertTrue(self.Assertion.require_pass(a1 | a2))

    def test_views_list_assertions_with_state(self):
        data = self.env["report.assertion"].get_view(view_type="list")
        self.assertIn("state", data["arch"])

    def test_assertion_records_expected_actual_and_target(self):
        assertion = self.Assertion.check("balance check", "trial balance", 100.00, 100.01)
        self.assertEqual(assertion.name, "balance check")
        self.assertEqual(assertion.tie_target, "trial balance")
        self.assertAlmostEqual(assertion.expected, 100.00)
        self.assertAlmostEqual(assertion.actual, 100.01)
