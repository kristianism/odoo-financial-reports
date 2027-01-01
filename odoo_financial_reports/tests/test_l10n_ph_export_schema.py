# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase

GOLDEN_LINE = "123456789000|ACME TRADING CORPORATION PHILIPPINES INC|0000123450\n"


@tagged("post_install", "-at_install")
class TestL10nPhExportSchema(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.schema = cls.env["l10n_ph.export.schema"].create(
            {
                "name": "Synthetic DAT schema",
                "filing_type": "synthetic_dat",
                "version": "1.0",
                "effective_date": date(2026, 1, 1),
                "delimiter": "|",
                "line_terminator": "\\n",
                "encoding": "utf-8",
            }
        )
        cls.env["l10n_ph.export.schema.line"].create(
            [
                {
                    "schema_id": cls.schema.id,
                    "sequence": 10,
                    "field_path": "record.tin",
                    "label": "TIN",
                    "max_length": 12,
                    "required": True,
                    "transform": "strip",
                },
                {
                    "schema_id": cls.schema.id,
                    "sequence": 20,
                    "field_path": "record.name",
                    "label": "Name",
                    "max_length": 40,
                    "required": True,
                    "transform": "upper",
                },
                {
                    "schema_id": cls.schema.id,
                    "sequence": 30,
                    "field_path": "record.amount",
                    "label": "Amount",
                    "max_length": 10,
                    "padding": "0",
                    "alignment": "right",
                    "required": True,
                    "transform": "numeric",
                },
            ]
        )
        cls.rows = [
            {
                "record": {
                    "tin": " 123456789000 ",
                    "name": "acme trading corporation philippines inc",
                    "amount": "1234.50",
                }
            }
        ]

    def test_render_golden_file_and_round_trip(self):
        text = self.env["l10n_ph.export.renderer"].render(self.schema, self.rows)
        self.assertEqual(text, GOLDEN_LINE)

    def test_changing_column_order_changes_output_and_fails_golden(self):
        renderer = self.env["l10n_ph.export.renderer"]
        self.assertEqual(renderer.render(self.schema, self.rows), GOLDEN_LINE)
        tin_line = self.schema.line_ids.filtered(lambda line: line.label == "TIN")
        tin_line.sequence = 25
        changed = renderer.render(self.schema, self.rows)
        self.assertNotEqual(changed, GOLDEN_LINE)
        self.assertTrue(changed.startswith("ACME TRADING CORPORATION PHILIPPINES INC|"))

    def test_round_trip_mismatch_blocks_export_with_column_and_row(self):
        renderer = self.env["l10n_ph.export.renderer"]
        rows = self.rows + [
            {
                "record": {
                    "tin": "987654321000",
                    "name": "acme trading corporation philippines inc",
                    "amount": "1234.50",
                }
            }
        ]
        text = renderer.render(self.schema, rows)
        tampered = text.replace("987654321000|ACME TRADING CORPORATION PHILIPPINES INC|0000123450", "987654321000|ACME TRADING CORPORATION PHILIPPINES INC|0000999999")
        self.assertNotEqual(tampered, text)
        with self.assertRaisesRegex(UserError, r"row 2, column 3 \(Amount\)"):
            renderer.verify_round_trip(tampered, self.schema, rows)

    def test_schema_version_resolution_by_effective_date(self):
        Schema = self.env["l10n_ph.export.schema"]
        Schema.create(
            {
                "name": "Synthetic DAT schema 2",
                "filing_type": "synthetic_dat",
                "version": "2.0",
                "effective_date": date(2026, 7, 1),
            }
        )
        self.assertEqual(Schema.resolve("synthetic_dat", date(2026, 3, 31)).version, "1.0")
        self.assertEqual(Schema.resolve("synthetic_dat", date(2026, 9, 30)).version, "2.0")
        self.assertEqual(Schema.resolve("synthetic_dat", date(2026, 7, 1)).version, "2.0")

    def test_missing_required_column_invalid_value_blocks(self):
        renderer = self.env["l10n_ph.export.renderer"]
        with self.assertRaisesRegex(UserError, "Row 1: Export blocked: column TIN"):
            renderer.render(self.schema, [{"record": {"tin": "", "name": "Acme", "amount": "10"}}])
        with self.assertRaisesRegex(UserError, "column Name"):
            renderer.render(self.schema, [{"record": {"tin": "123456789000", "name": "X" * 41, "amount": "10"}}])
