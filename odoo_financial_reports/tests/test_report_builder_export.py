# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderExport(FinancialReportCase):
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

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({"fiscalyear_last_month": "12", "fiscalyear_last_day": 31})
        cls.liability_account = cls.env["account.account"].with_company(cls.company).create(
            {"name": "Export Liability Test", "code": "EXPLIAB", "account_type": "liability_current"}
        )
        cls._post_class_move(date(2026, 1, 5), [(cls.asset_account, 1000.0, 0.0, "capital"), (cls.liability_account, 0.0, 1000.0, "capital")])
        cls._post_class_move(date(2026, 1, 10), [(cls.asset_account, 1000.0, 0.0, "sale"), (cls.income_account, 0.0, 1000.0, "sale")])
        cls._post_class_move(date(2026, 1, 12), [(cls.expense_account, 400.0, 0.0, "expense"), (cls.asset_account, 0.0, 400.0, "expense")])
        cls.definition = cls.env["report.definition"].create(
            {"company_id": cls.company.id, "name": "Export demo P&L", "owner_id": cls.env.user.id}
        )
        for row in (
            {"key": "assets", "label": "Assets", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [cls.asset_account.id])]},
            {"key": "liabilities", "label": "Liabilities", "section": "liability", "display_sign": "inverted", "account_ids": [(6, 0, [cls.liability_account.id])]},
            {"key": "income", "label": "Income", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [cls.income_account.id])]},
            {"key": "expenses", "label": "Expenses", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [cls.expense_account.id])]},
        ):
            row["definition_id"] = cls.definition.id
            cls.env["report.definition.row"].create(row)
        cls.env["report.definition.column"].create(
            {
                "definition_id": cls.definition.id,
                "key": "current",
                "label": "Current year",
                "column_type": "movement",
                "date_mode": "relative",
                "shift_years": 0,
            }
        )

    def _xlsx_sheets(self, data):
        zf = zipfile.ZipFile(io.BytesIO(data))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(ns + "t")) for si in root]
        names = sorted(name for name in zf.namelist() if name.startswith("xl/worksheets/sheet"))
        sheets = {}
        for name in names:
            root = ET.fromstring(zf.read(name))
            formulas = [cell.find(ns + "f").text for cell in root.iter(ns + "c") if cell.find(ns + "f") is not None]
            values = []
            for cell in root.iter(ns + "c"):
                value = cell.find(ns + "v")
                if value is None:
                    continue
                values.append(shared[int(value.text)] if cell.get("t") == "s" else value.text)
            sheets[name] = {"formulas": formulas, "values": values}
        return sheets, shared

    def test_preview_header_xlsx_values_and_formulas_only_on_tie_sheet(self):
        preview = self.definition.preview_data(self.company, date(2026, 1, 31), rounding=2)
        header = " | ".join(preview["header"])
        self.assertIn("Definition: Export demo P&L", header)
        self.assertIn("Version: 1 ({})".format(self.definition.content_hash[:8]), header)
        self.assertIn("Entity: {}".format(self.company.name), header)
        self.assertIn("Period: 2026-01-01 to 2026-12-31 (anchor 2026-01-31)", header)
        self.assertIn("Basis: posted", header)
        self.assertIn("Currency: {}".format(self.company.currency_id.name), header)
        self.assertIn("Rounding: 2", header)
        self.assertIn("Preparer: {}".format(self.env.user.name), header)
        self.assertIn("Generated at:", header)
        self.assertEqual(preview["snapshot_hash"], self.definition.content_hash)
        self.assertEqual(preview["version"], self.definition.current_version)
        values = {row["key"]: row["display"] for row in preview["columns"][0]["rows"]}
        self.assertAlmostEqual(values["assets"], 1600.0)
        self.assertAlmostEqual(values["liabilities"], 1000.0)
        self.assertAlmostEqual(values["income"], 1000.0)
        self.assertAlmostEqual(values["expenses"], 400.0)
        pdf = self.definition.render_pdf(self.company, date(2026, 1, 31), preview=preview)
        self.assertTrue(pdf["content"].startswith(b"%PDF-1.4"))
        text = pdf["content"].decode("latin1")
        self.assertIn("Export demo P&L", text)
        self.assertIn(self.definition.content_hash[:8], text)
        xlsx = self.definition.render_xlsx(self.company, date(2026, 1, 31), preview=preview)
        sheets, shared = self._xlsx_sheets(xlsx["content"])
        report_sheet = sheets["xl/worksheets/sheet1.xml"]
        tie_sheet = sheets["xl/worksheets/sheet2.xml"]
        self.assertEqual(report_sheet["formulas"], [])
        self.assertTrue(tie_sheet["formulas"])
        self.assertTrue(all(bool(formula) for formula in tie_sheet["formulas"]))
        joined = " ".join(shared)
        self.assertIn("Definition: Export demo P&L", joined)
        self.assertIn(self.definition.content_hash[:8], joined)
        log = self.env["report.definition.export"].browse(pdf["export_id"])
        self.assertEqual(log.definition_id, self.definition)
        self.assertEqual(log.version_number, 1)
        self.assertEqual(log.version_hash, self.definition.content_hash)
        self.assertEqual(log.company_id, self.company)
        self.assertEqual(log.anchor_date, date(2026, 1, 31))
        self.assertEqual(str(log.anchor_period_start), "2026-01-01")
        self.assertEqual(str(log.anchor_period_end), "2026-12-31")
        self.assertIn("current", log.column_specs)
        self.assertEqual(log.state_filter, "posted")
        self.assertEqual(log.rounding, 2)
        self.assertEqual(log.user_id, self.env.user)
        self.assertTrue(log.generated_at)
        self.assertEqual(log.output_pdf_hash, pdf["hash"])
        self.assertIn('"passed": true', log.tie_out_result)
        self.assertIn("Export demo P&L", log.snapshot_json)
        xlsx_log = self.env["report.definition.export"].browse(xlsx["export_id"])
        self.assertEqual(xlsx_log.output_xlsx_hash, xlsx["hash"])

    def test_rerender_of_issued_export_reproduces_same_figures_and_hash(self):
        preview = self.definition.preview_data(self.company, date(2026, 1, 31))
        pdf = self.definition.render_pdf(self.company, date(2026, 1, 31), preview=preview)
        xlsx = self.definition.render_xlsx(self.company, date(2026, 1, 31), preview=preview)
        pdf_log = self.env["report.definition.export"].browse(pdf["export_id"])
        xlsx_log = self.env["report.definition.export"].browse(xlsx["export_id"])
        rerender_pdf = self.definition.rerender_export(pdf_log.id)
        self.assertEqual(rerender_pdf["pdf_hash"], pdf["hash"])
        rerender_xlsx = self.definition.rerender_export(xlsx_log.id)
        self.assertEqual(rerender_xlsx["xlsx_hash"], xlsx["hash"])
        stored_pdf = self.env["report.definition.export"].search([("definition_id", "=", self.definition.id)], order="id")
        self.assertTrue(stored_pdf)

    def test_stale_preview_unsaved_edit_and_stale_cache_are_refused(self):
        preview = self.definition.preview_data(self.company, date(2026, 1, 31))
        self.definition.write({"name": "Export demo P&L edited"})
        with self.assertRaisesRegex(UserError, "preview is stale"):
            self.definition.render_pdf(self.company, date(2026, 1, 31), preview=preview)
        with self.assertRaisesRegex(UserError, "unsaved edit"):
            self.definition.with_context(report_unsaved_edit=True).preview_data(self.company, date(2026, 1, 31))
        with self.assertRaisesRegex(UserError, "stale cache"):
            self.definition.with_context(report_stale_cache=True).preview_data(self.company, date(2026, 1, 31))
        fresh = self.definition.preview_data(self.company, date(2026, 1, 31))
        with self.assertRaisesRegex(UserError, "stale cache"):
            self.definition.with_context(report_stale_cache=True).render_xlsx(self.company, date(2026, 1, 31), preview=fresh)
