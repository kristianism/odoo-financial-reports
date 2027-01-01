# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import hashlib
from datetime import date
from unittest.mock import patch

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestStatementsPack(FinancialReportCase):
    def _activity(self):
        self._post_move(
            date(2026, 1, 10),
            [(self.asset_account, 1000.0, 0, "sale"), (self.income_account, 0, 1000.0, "sale")],
        )
        self._post_move(
            date(2026, 1, 12),
            [(self.expense_account, 400.0, 0, "expense"), (self.asset_account, 0, 400.0, "expense")],
        )

    def _certificate(self):
        certificate = self.env["report.close.certificate"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        certificate.action_issue()
        return certificate

    def _pack(self):
        pack = self.env["report.statements.pack"].create(
            {
                "company_id": self.company.id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
                "posted_only": True,
            }
        )
        pack.action_generate()
        return pack

    def test_one_action_produces_pdf_and_xlsx_with_deterministic_names(self):
        self._activity()
        certificate = self._certificate()
        pack = self._pack()
        self.assertEqual(pack.status, "complete")
        self.assertEqual(pack.failed_assertion_count, 0)
        base = "statements_pack_{}_2026-01-01_2026-01-31".format(self.company.id)
        self.assertEqual(pack.pdf_filename, base + ".pdf")
        self.assertEqual(pack.xlsx_filename, base + ".xlsx")
        self.assertEqual(pack.pdf_attachment_id.name, base + ".pdf")
        self.assertEqual(pack.xlsx_attachment_id.name, base + ".xlsx")
        pdf_bytes = base64.b64decode(pack.pdf_attachment_id.datas)
        xlsx_bytes = base64.b64decode(pack.xlsx_attachment_id.datas)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
        self.assertTrue(xlsx_bytes.startswith(b"PK"))
        self.assertEqual(pack.pdf_sha256, hashlib.sha256(pdf_bytes).hexdigest())
        self.assertEqual(pack.xlsx_sha256, hashlib.sha256(xlsx_bytes).hexdigest())
        statements = {line.statement for line in pack.statement_line_ids}
        self.assertEqual(statements, {"income_statement", "balance_sheet", "sce"})
        self.assertEqual(pack.certificate_id, certificate)
        self.assertIn(certificate.trial_balance_hash, pack.certificate_cover)
        self.assertIn(certificate.trial_balance_hash, pack.certificate_cover)

    def test_second_run_on_same_period_produces_identical_pack(self):
        self._activity()
        self._certificate()
        first = self._pack()
        second = self._pack()
        self.assertEqual(first.pack_hash, second.pack_hash)
        self.assertEqual(first.pdf_sha256, second.pdf_sha256)
        self.assertEqual(first.xlsx_sha256, second.xlsx_sha256)
        self.assertEqual(first.pdf_filename, second.pdf_filename)
        self.assertEqual(first.xlsx_filename, second.xlsx_filename)
        self.assertEqual(
            base64.b64decode(first.pdf_attachment_id.datas),
            base64.b64decode(second.pdf_attachment_id.datas),
        )
        self.assertEqual(
            base64.b64decode(first.xlsx_attachment_id.datas),
            base64.b64decode(second.xlsx_attachment_id.datas),
        )

    def test_pack_withholds_figures_of_statement_with_failing_assertion(self):
        self._activity()
        self._certificate()
        wizard_class = type(self.env["report.statement.wizard"])
        original = wizard_class._build_assertions

        def failing_build(wizard, type_totals):
            assertions = original(wizard, type_totals)
            if wizard.definition_id.code == "income_statement":
                extra = wizard.env["report.assertion"].create(
                    {
                        "name": "Injected failing assertion",
                        "tie_target": "Test injection",
                        "expected": 100.0,
                        "actual": 90.0,
                        "statement_wizard_id": wizard.id,
                    }
                )
                assertions |= extra
            return assertions

        with patch.object(wizard_class, "_build_assertions", failing_build):
            pack = self._pack()
        self.assertEqual(pack.status, "withheld_failures")
        self.assertIn("income_statement", pack.withheld_statements)
        self.assertGreaterEqual(pack.failed_assertion_count, 1)
        failing_rows = pack.assertion_line_ids.filtered(lambda row: row.state == "fail")
        self.assertTrue(any(row.name == "Injected failing assertion" for row in failing_rows))
        statements = {line.statement for line in pack.statement_line_ids}
        self.assertNotIn("income_statement", statements)
        self.assertIn("balance_sheet", statements)
        self.assertIn("sce", statements)
        pdf_bytes = base64.b64decode(pack.pdf_attachment_id.datas)
        self.assertIn(b"WITHHELD", pdf_bytes)
        self.assertIn(b"Injected failing assertion", pdf_bytes)
