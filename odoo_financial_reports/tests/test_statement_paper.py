# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
from datetime import date

from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestStatementPaper(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({"fiscalyear_last_month": "12", "fiscalyear_last_day": 31})
        cls._post_class_move(date(2026, 1, 10), [(cls.asset_account, 300.0, 0.0, "sale"), (cls.income_account, 0.0, 300.0, "sale")])
        cls._post_class_move(date(2026, 1, 12), [(cls.expense_account, 120.0, 0.0, "expense"), (cls.asset_account, 0.0, 120.0, "expense")])

    @classmethod
    def _post_class_move(cls, day, lines):
        move = cls.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": cls.journal.id,
                "date": day,
                "line_ids": [
                    (0, 0, {"account_id": account.id, "debit": debit, "credit": credit, "name": label})
                    for account, debit, credit, label in lines
                ],
            }
        )
        move.action_post()
        return move

    def test_statement_preview_is_paper_layout_with_account_drilldown_and_exports(self):
        wizard = self.env["report.statement.wizard"].create(
            {
                "company_id": self.company.id,
                "definition_id": self.env.ref("odoo_financial_reports.statement_definition_income_statement").id,
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 1, 31),
            }
        )
        html = wizard.preview_html or ""
        self.assertIn("ofr-sheet", html)
        self.assertIn("Statement of Comprehensive Income", html)
        self.assertIn(self.company.display_name, html)
        self.assertNotIn('class="ofr-code"', html)
        self.assertNotIn(">revenue<", html)
        self.assertNotIn(">other_income<", html)
        self.assertIn("<details", html)
        self.assertIn(self.income_account.code, html)
        self.assertIn(self.income_account.name, html)
        self.assertIn("Month to date", html)
        self.assertIn("Year to date", html)
        self.assertIn("Assertions not run", html)
        pdf_action = wizard.action_print_pdf()
        self.assertIn("/web/content/", pdf_action["url"])
        attachment_id = int(pdf_action["url"].split("/web/content/")[1].split("?")[0])
        pdf_attachment = self.env["ir.attachment"].browse(attachment_id)
        self.assertTrue(pdf_attachment.datas)
        pdf_bytes = base64.b64decode(pdf_attachment.datas)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
        self.assertIn(self.income_account.code.encode("ascii"), pdf_bytes)
        xlsx_action = wizard.action_export_xlsx()
        xlsx_attachment_id = int(xlsx_action["url"].split("/web/content/")[1].split("?")[0])
        xlsx_bytes = base64.b64decode(self.env["ir.attachment"].browse(xlsx_attachment_id).datas)
        self.assertTrue(xlsx_bytes.startswith(b"PK"))
        arch = self.env["report.statement.wizard"].get_view(view_type="form")["arch"]
        self.assertIn("preview_html", arch)
        self.assertIn("Print / PDF", arch)
        self.assertIn("Export XLSX", arch)
        self.assertIn("Tie-Out Assertions", arch)

    def test_cash_flow_and_sce_preview_print_export(self):
        cash = self.env["report.cash.flow.wizard"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}
        )
        self.assertTrue(cash.line_ids)
        cash_html = cash.preview_html or ""
        self.assertIn("Statement of Cash Flows", cash_html)
        self.assertIn("Operating", cash_html)
        self.assertIn("Cash summary", cash_html)
        self.assertIn("ofr-sheet", cash_html)
        cash_pdf = cash.action_print_pdf()
        self.assertIn("/web/content/", cash_pdf["url"])
        sce = self.env["report.sce.wizard"].create(
            {"company_id": self.company.id, "date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}
        )
        self.assertTrue(sce.line_ids)
        sce_html = sce.preview_html or ""
        self.assertIn("Statement of Changes in Equity", sce_html)
        self.assertIn("Share capital", sce_html)
        self.assertIn("Retained earnings", sce_html)
        self.assertIn("ofr-sheet", sce_html)
        sce_xlsx = sce.action_export_xlsx()
        self.assertIn("/web/content/", sce_xlsx["url"])

    def test_balance_sheet_includes_fiscal_year_result_not_only_mtd(self):
        # January profit exists; February has no movement. Balance sheet at 28 Feb must still
        # include the fiscal-year result in equity so assets equal liabilities and equity.
        wizard = self.env["report.statement.wizard"].create(
            {
                "company_id": self.company.id,
                "definition_id": self.env.ref("odoo_financial_reports.statement_definition_balance_sheet").id,
                "date_from": date(2026, 2, 1),
                "date_to": date(2026, 2, 28),
            }
        )
        wizard.action_generate()
        rows = {line.code: line for line in wizard.line_ids}
        self.assertAlmostEqual(rows["current_year_result"].mtd, 180.0)
        self.assertAlmostEqual(rows["total_equity"].mtd, 180.0)
        self.assertTrue(all(assertion.state == "pass" for assertion in wizard.assertion_ids))

    def test_redundant_oca_wrappers_are_not_recreated(self):
        root = self.env.ref("odoo_financial_reports.menu_financial_reports_root")
        names = self.env["ir.ui.menu"].search([("parent_id", "=", root.id)]).mapped("name")
        self.assertNotIn("Aged Partner Balance (OCA)", names)
        self.assertNotIn("Open Items (OCA)", names)
        self.assertFalse(
            self.env["ir.ui.menu"].search_count(
                [("name", "=", "Fixed Asset Roll-Forward"), ("parent_id.name", "=", "Assets")]
            )
        )
        categories = self.env["ir.ui.menu"].search([("parent_id", "=", root.id)]).mapped("name")
        for category in ("Financial Statements", "Close and Review", "Accounting Reports", "PH Statutory Filings", "Configuration and Registers"):
            self.assertIn(category, categories)
