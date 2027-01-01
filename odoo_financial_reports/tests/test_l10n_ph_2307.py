# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import base64
import io
import xml.etree.ElementTree as ET
import zipfile
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestL10nPh2307(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profile = cls.env["l10n_ph.taxpayer.profile"].create(
            {
                "company_id": cls.company.id,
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
        )
        cls.vendor = cls.env["res.partner"].create(
            {
                "name": "Synthetic Supplier Corp",
                "is_company": True,
                "vat": "987654321000",
                "street": "45 Supplier Street",
                "city": "Makati City",
                "zip": "1200",
            }
        )
        cls.wh_account = cls.env["account.account"].with_company(cls.company).create(
            {"name": "WH Tax Payable 2307 Test", "code": "WH2307T", "account_type": "liability_current"}
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "WI010 Test Withholding",
                "amount": -10.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "l10n_ph_atc": "WI010",
                "invoice_repartition_line_ids": [
                    (0, 0, {"document_type": "invoice", "repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"document_type": "invoice", "repartition_type": "tax", "factor_percent": 100, "account_id": cls.wh_account.id}),
                ],
                "refund_repartition_line_ids": [
                    (0, 0, {"document_type": "refund", "repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"document_type": "refund", "repartition_type": "tax", "factor_percent": 100, "account_id": cls.wh_account.id}),
                ],
            }
        )
        cls.env["report.tax.classification"].create(
            {
                "tax_id": cls.tax.id,
                "vat_classification": "withholding",
                "atc_code": "WI010",
                "withholding_account_id": cls.wh_account.id,
            }
        )
        cls.bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": cls.vendor.id,
                "invoice_date": date(2026, 2, 10),
                "date": date(2026, 2, 10),
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Consulting service",
                            "account_id": cls.expense_account.id,
                            "quantity": 1,
                            "price_unit": 1000.0,
                            "tax_ids": [(6, 0, [cls.tax.id])],
                        },
                    )
                ],
            }
        )
        cls.bill.action_post()

    def _wizard(self, **extra):
        vals = {
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 3, 31),
            "moves_to_export": [(6, 0, [self.bill.id])],
        }
        vals.update(extra)
        return self.env["l10n_ph_2307.wizard"].create(vals)

    def _xlsx_rows(self, data):
        zf = zipfile.ZipFile(io.BytesIO(data))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(ns + "t")) for si in root]
        sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        rows = []
        for row in sheet.iter(ns + "row"):
            values = {}
            for cell in row.findall(ns + "c"):
                value = cell.find(ns + "v")
                ref = cell.get("r") or ""
                letters = "".join(ch for ch in ref if ch.isalpha())
                index = 0
                for ch in letters:
                    index = index * 26 + (ord(ch) - ord("A") + 1)
                if cell.get("t") == "s":
                    values[index - 1] = shared[int(value.text)]
                else:
                    values[index - 1] = value.text if value is not None else ""
            width = max(values) + 1 if values else 0
            rows.append([values.get(i, "") for i in range(max(width, 14))])
        return rows

    def test_pdf_and_xlsx_share_the_same_dataset_figures(self):
        wizard = self._wizard()
        wizard.action_generate_2307_exports()
        self.assertEqual(wizard.dataset_count, 1)
        self.assertEqual(wizard.pdf_filename, "2307_{}_{}_2026-03-31.pdf".format(self.company.id, "2026-01-01"))
        self.assertEqual(wizard.xlsx_filename, "2307_{}_2026-01-01_2026-03-31.xlsx".format(self.company.id))
        xlsx = base64.b64decode(wizard.xlsx_file)
        pdf = base64.b64decode(wizard.pdf_file)
        rows = self._xlsx_rows(xlsx)
        self.assertEqual(rows[0][0], "Reporting_Month")
        self.assertEqual(len(rows), 2)
        data = rows[1]
        self.assertEqual(data[0], "02/10/2026")
        self.assertEqual(data[1], "987654321")
        self.assertEqual(data[2], "000")
        self.assertEqual(data[3], "Synthetic Supplier Corp")
        self.assertEqual(data[9], "WI010 Test Withholding")
        self.assertEqual(data[10], "WI010")
        self.assertAlmostEqual(float(data[11]), 1000.0)
        self.assertAlmostEqual(float(data[12]), 10.0)
        self.assertAlmostEqual(float(data[13]), 100.0)
        text = pdf.decode("latin1")
        self.assertIn("WI010", text)
        self.assertIn("1000.00", text)
        self.assertIn("10.00", text)
        self.assertIn("100.00", text)
        self.assertIn("Synthetic Supplier Corp", text)
        self.assertIn("WI010", wizard.tie_summary)
        self.assertIn("=", wizard.tie_summary)

    def test_invalid_tin_blocks_export_with_tin_001(self):
        bad_vendor = self.env["res.partner"].create({"name": "Bad TIN Vendor", "vat": "12345"})
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": bad_vendor.id,
                "invoice_date": date(2026, 2, 11),
                "invoice_line_ids": [(0, 0, {"name": "Service", "account_id": self.expense_account.id, "price_unit": 500.0, "tax_ids": [(6, 0, [self.tax.id])]})],
            }
        )
        bill.action_post()
        wizard = self._wizard(moves_to_export=[(6, 0, [bill.id])])
        with self.assertRaisesRegex(UserError, "TIN-001"):
            wizard.action_generate_2307_exports()

    def test_withholding_tax_without_atc_blocks_with_atc_001(self):
        tax = self.env["account.tax"].create(
            {
                "name": "No ATC Withholding",
                "amount": -5.0,
                "amount_type": "percent",
                "type_tax_use": "purchase",
                "invoice_repartition_line_ids": [
                    (0, 0, {"document_type": "invoice", "repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"document_type": "invoice", "repartition_type": "tax", "factor_percent": 100, "account_id": self.wh_account.id}),
                ],
                "refund_repartition_line_ids": [
                    (0, 0, {"document_type": "refund", "repartition_type": "base", "factor_percent": 100}),
                    (0, 0, {"document_type": "refund", "repartition_type": "tax", "factor_percent": 100, "account_id": self.wh_account.id}),
                ],
            }
        )
        self.env["report.tax.classification"].create({"tax_id": tax.id, "vat_classification": "withholding"})
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.vendor.id,
                "invoice_date": date(2026, 2, 12),
                "invoice_line_ids": [(0, 0, {"name": "Service", "account_id": self.expense_account.id, "price_unit": 500.0, "tax_ids": [(6, 0, [tax.id])]})],
            }
        )
        bill.action_post()
        wizard = self._wizard(moves_to_export=[(6, 0, [bill.id])])
        with self.assertRaisesRegex(UserError, "ATC-001"):
            wizard.action_generate_2307_exports()
