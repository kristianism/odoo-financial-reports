# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestL10nPhTaxpayer(FinancialReportCase):
    def _profile(self, **overrides):
        values = {
            "company_id": self.company.id,
            "tin": "123456789",
            "branch_code": "000",
            "branch_type": "head_office",
            "rdo_code": "039",
            "registered_name": "Sample Trading Corporation",
            "registered_address": "123 Synthetic Avenue, Makati City",
            "taxpayer_type": "corporation",
            "vat_status": "vat",
            "fiscal_year_end_month": "12",
            "fiscal_year_end_day": 31,
        }
        values.update(overrides)
        return self.env["l10n_ph.taxpayer.profile"].create(values)

    def test_missing_profile_blocks_export_and_names_what_is_missing(self):
        profile_model = self.env["l10n_ph.taxpayer.profile"]
        with self.assertRaisesRegex(UserError, "taxpayer profile is missing"):
            profile_model.assert_export_ready(self.company)
        profile = self._profile(rdo_code=False, registered_address=False)
        with self.assertRaisesRegex(UserError, "missing RDO code, registered address"):
            profile_model.assert_export_ready(self.company)
        profile.write({"rdo_code": "039", "registered_address": "123 Synthetic Avenue, Makati City"})
        self.assertEqual(profile_model.assert_export_ready(self.company), profile)

    def test_tin_001_requires_nine_digits_and_three_digit_branch(self):
        Partner = self.env["res.partner"]
        bad = Partner.create({"name": "Bad TIN Partner", "vat": "12345678"})
        self.assertFalse(bad.l10n_ph_tin_valid)
        self.assertIn("TIN-001", bad.l10n_ph_tin_format_error)
        good = Partner.create({"name": "Good TIN Partner", "vat": "123456789000"})
        self.assertTrue(good.l10n_ph_tin_valid)
        self.assertFalse(good.l10n_ph_tin_format_error)

    def test_tin_002_branch_000_for_individuals_and_head_office(self):
        Partner = self.env["res.partner"]
        individual = Partner.create({"name": "Individual Trader", "vat": "123456789001"})
        self.assertFalse(individual.l10n_ph_tin_valid)
        self.assertIn("TIN-002", individual.l10n_ph_tin_format_error)
        individual.write({"vat": "123456789000"})
        self.assertTrue(individual.l10n_ph_tin_valid)
        head_office = Partner.create(
            {
                "name": "Branch Test Corp",
                "is_company": True,
                "vat": "987654321001",
                "l10n_ph_branch_type": "head_office",
            }
        )
        self.assertFalse(head_office.l10n_ph_tin_valid)
        self.assertIn("TIN-002", head_office.l10n_ph_tin_format_error)
        head_office.write({"l10n_ph_branch_type": "branch"})
        self.assertTrue(head_office.l10n_ph_tin_valid)
        profile = self._profile(tin="123456789", branch_code="001", taxpayer_type="individual")
        self.assertTrue(any("TIN-002" in error for error in profile.validation_errors()))

    def test_tin_003_duplicate_tin_with_different_names(self):
        Partner = self.env["res.partner"]
        first = Partner.create({"name": "Alpha Trading", "is_company": True, "vat": "111222333", "branch_code": "000"})
        second = Partner.create({"name": "Beta Trading", "is_company": True, "vat": "111222333000"})
        exceptions = self.env["l10n_ph.export.exception"].build_for_partners(
            self.company, first | second, for_dat=True
        )
        duplicates = exceptions.filtered(lambda row: row.rule_code == "TIN-003")
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates.severity, "blocking")
        self.assertIn("Duplicate TIN 111222333", duplicates.message)

    def test_bir_name_sanitisation_and_dat_exception(self):
        partner = self.env["res.partner"].create(
            {"name": "Niño's Trading & Co. #1 Rare Item", "vat": "123456789000"}
        )
        self.assertNotIn("#", partner.l10n_ph_name_for_bir)
        self.assertIn("NINO", partner.l10n_ph_name_for_bir)
        self.assertIn("&", partner.l10n_ph_name_for_bir)
        self.assertIn("Removed BIR-rejected characters: #", partner.l10n_ph_name_rules)
        exceptions = self.env["l10n_ph.export.exception"].build_for_partners(self.company, partner, for_dat=True)
        name_exceptions = exceptions.filtered(lambda row: row.rule_code == "NAME-001")
        self.assertEqual(len(name_exceptions), 1)
        self.assertEqual(name_exceptions.severity, "blocking")
        self.assertIn("Niño's Trading & Co. #1 Rare Item", name_exceptions.message)
        self.assertIn(partner.l10n_ph_name_for_bir, name_exceptions.message)

    def test_exception_resolution_and_acceptance_name_the_user(self):
        exception = self.env["l10n_ph.export.exception"].create(
            {
                "company_id": self.company.id,
                "severity": "blocking",
                "rule_code": "TIN-001",
                "message": "Synthetic malformed TIN",
            }
        )
        exception.action_accept("Accepted for the synthetic test quarter")
        self.assertEqual(exception.state, "accepted")
        self.assertEqual(exception.accepted_by_id, self.env.user)
        self.assertTrue(exception.accepted_at)
        second = exception.copy({"state": "open"})
        second.action_resolve("TIN corrected on the partner")
        self.assertEqual(second.state, "resolved")
        self.assertEqual(second.resolved_by_id, self.env.user)
        self.assertTrue(second.resolved_at)
