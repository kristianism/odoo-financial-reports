# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date
from decimal import Decimal

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportFinancialOptions(FinancialReportCase):
    def test_comparative_dates_are_prior_year(self):
        options = self._options(date_from=date(2026, 1, 1), date_to=date(2026, 3, 31))
        self.assertEqual(options.comparative_date_from, date(2025, 1, 1))
        self.assertEqual(options.comparative_date_to, date(2025, 3, 31))

    def test_comparative_leap_year_is_prior_year_not_raise(self):
        options = self._options(date_from=date(2024, 2, 29), date_to=date(2024, 2, 29))
        self.assertEqual(options.comparative_date_from, date(2023, 2, 28))

    def test_dates_must_be_ordered(self):
        with self.assertRaises(ValidationError):
            self._options(date_from=date(2026, 4, 1), date_to=date(2026, 1, 1))

    def test_currency_is_company_currency(self):
        options = self._options()
        self.assertEqual(options.currency_id, self.company.currency_id)

    def test_rounding_is_applied_at_presentation(self):
        whole = self._options(rounding="1")
        self.assertEqual(whole.round_amount(Decimal("1234.49")), Decimal("1234"))
        self.assertEqual(whole.round_amount(Decimal("1234.50")), Decimal("1235"))
        centavos = self._options(rounding="0.01")
        self.assertEqual(centavos.round_amount(Decimal("1234.499")), Decimal("1234.50"))

    def test_draft_stats_report_drafts_in_period(self):
        self._post_move(
            date(2026, 2, 10),
            [(self.asset_account, 100, 0, "draft a"), (self.income_account, 0, 100, "draft b")],
            post=False,
        )
        options = self._options()
        self.assertEqual(options.draft_count, 1)
        self.assertEqual(options.draft_amount, 100.0)

    def test_draft_stats_ignore_posted_and_other_periods(self):
        self._post_move(
            date(2026, 2, 10),
            [(self.asset_account, 100, 0, "posted"), (self.income_account, 0, 100, "posted")],
            post=True,
        )
        self._post_move(
            date(2025, 6, 1),
            [(self.asset_account, 50, 0, "old draft"), (self.income_account, 0, 50, "old draft")],
            post=False,
        )
        options = self._options()
        self.assertEqual(options.draft_count, 0)
        self.assertEqual(options.draft_amount, 0.0)

    def test_draft_count_cannot_be_hidden_by_posted_only(self):
        self._post_move(
            date(2026, 2, 10),
            [(self.asset_account, 100, 0, "draft a"), (self.income_account, 0, 100, "draft b")],
            post=False,
        )
        options = self._options(posted_only=False)
        self.assertFalse(options.posted_only)
        self.assertEqual(options.draft_count, 1)
        self.assertIn("draft_count", self.env["report.financial.options"]._fields)

    def test_within_is_inclusive(self):
        options = self._options(date_from=date(2026, 1, 1), date_to=date(2026, 3, 31))
        self.assertTrue(options.within(date(2026, 1, 1)))
        self.assertTrue(options.within(date(2026, 3, 31)))
        self.assertFalse(options.within(date(2025, 12, 31)))
