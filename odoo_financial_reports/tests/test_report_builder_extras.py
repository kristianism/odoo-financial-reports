# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderExtras(FinancialReportCase):
    @classmethod
    def _post_class_move(cls, day, lines):
        move = cls.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": cls.journal.id,
                "date": day,
                "line_ids": [
                    (0, 0, {"account_id": account.id, "debit": debit, "credit": credit, "name": label, **extra})
                    for account, debit, credit, label, extra in lines
                ],
            }
        )
        move.action_post()
        return move

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({"fiscalyear_last_month": "12", "fiscalyear_last_day": 31})
        Account = cls.env["account.account"].with_company(cls.company)
        cls.excluded_expense = Account.create({"name": "Excluded Expense Extra", "code": "EXCLX", "account_type": "expense"})
        cls.rev = Account.create({"name": "Extras Revenue", "code": "EXTREV", "account_type": "income"})
        cls.asset = Account.create({"name": "Extras Asset", "code": "EXTASSET", "account_type": "asset_current"})
        cls._post_class_move(date(2026, 1, 10), [(cls.asset, 1000.0, 0.0, "sale", {}), (cls.rev, 0.0, 1000.0, "sale", {})])
        cls._post_class_move(date(2026, 1, 12), [(cls.excluded_expense, 50.0, 0.0, "excluded", {}), (cls.asset, 0.0, 50.0, "excluded", {})])
        cls.partner_a = cls.env["res.partner"].create({"name": "Filter Partner A", "is_company": True})
        cls.partner_b = cls.env["res.partner"].create({"name": "Filter Partner B", "is_company": True})
        cls._post_class_move(date(2026, 2, 5), [(cls.asset, 700.0, 0.0, "sale A", {"partner_id": cls.partner_a.id}), (cls.rev, 0.0, 700.0, "sale A", {"partner_id": cls.partner_a.id})])
        cls._post_class_move(date(2026, 2, 6), [(cls.asset, 300.0, 0.0, "sale B", {"partner_id": cls.partner_b.id}), (cls.rev, 0.0, 300.0, "sale B", {"partner_id": cls.partner_b.id})])
        cls.style = cls.env["report.style.template"].create({"name": "Acme style", "header": "Acme Management Header", "footer": "Acme Footer"})

    def _definition(self, rows, **extra):
        values = {
            "company_id": self.company.id,
            "name": "Extras test",
            "owner_id": self.env.user.id,
            "style_template_id": self.style.id,
        }
        values.update(extra)
        definition = self.env["report.definition"].create(values)
        for row in rows:
            row.setdefault("definition_id", definition.id)
            self.env["report.definition.row"].create(row)
        self.env["report.definition.column"].create(
            {
                "definition_id": definition.id,
                "key": "current",
                "label": "Current year",
                "column_type": "movement",
                "date_mode": "relative",
                "shift_years": 0,
            }
        )
        return definition

    def _complete_rows(self, **extra):
        return [
            {"key": "assets", "label": "Assets", "section": "asset", "display_sign": "normal", "account_ids": [(6, 0, [self.asset.id])]},
            {"key": "revenue", "label": "Revenue", "section": "income", "display_sign": "inverted", "account_ids": [(6, 0, [self.rev.id])], **extra},
            {"key": "excluded_expense", "label": "Excluded expense line", "section": "expense", "display_sign": "normal", "account_ids": [(6, 0, [self.excluded_expense.id])]},
        ]

    def test_percent_change_blank_for_zero_base_or_sign_reversal(self):
        definition = self.definition = self._definition(self._complete_rows())
        self.assertIsNone(definition.compare_amounts(100.0, 0.0)["percent_change"])
        self.assertIsNone(definition.compare_amounts(-100.0, 100.0)["percent_change"])
        self.assertIsNone(definition.compare_amounts(100.0, -100.0)["percent_change"])
        result = definition.compare_amounts(150.0, 100.0)
        self.assertAlmostEqual(result["variance"], 50.0)
        self.assertAlmostEqual(result["percent_change"], 50.0)

    def test_exclusion_requires_reason_and_is_printed_on_face_with_tie_out(self):
        definition = self._definition(self._complete_rows())
        with self.assertRaisesRegex(ValidationError, "requires a reason"):
            with self.env.cr.savepoint():
                self.env["report.definition.exclusion"].create(
                    {"definition_id": definition.id, "account_id": self.excluded_expense.id, "reason": "   "}
                )
        exclusion = self.env["report.definition.exclusion"].create(
            {
                "definition_id": definition.id,
                "account_id": self.excluded_expense.id,
                "reason": "Dormant reclassification approved by synthetic Finance",
            }
        )
        preview = definition.preview_data(self.company, date(2026, 1, 31))
        self.assertTrue(preview["exclusions"])
        self.assertEqual(preview["exclusions"][0]["code"], self.excluded_expense.code)
        self.assertAlmostEqual(preview["exclusions"][0]["amount"], 50.0)
        self.assertTrue(any("Excluded accounts" in line and exclusion.reason in line for line in preview["header"]))
        tie = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertTrue(tie["passed"])
        pdf = definition.render_pdf(self.company, date(2026, 1, 31), preview=preview)
        self.assertIn("Excluded accounts", pdf["content"].decode("latin1"))
        self.assertIn("Dormant reclassification", pdf["content"].decode("latin1"))

    def test_partner_filter_prints_scope_ties_to_filtered_population_and_statutory_refused(self):
        definition = self._definition(self._complete_rows(), partner_ids=[(6, 0, [self.partner_a.id])])
        preview = definition.preview_data(self.company, date(2026, 1, 31))
        self.assertEqual(preview["scope"].get("partners"), ["Filter Partner A"])
        self.assertTrue(any("Partner filter: Filter Partner A" in line for line in preview["header"]))
        rows = {row["key"]: row for row in preview["columns"][0]["rows"]}
        self.assertAlmostEqual(rows["revenue"]["display"], 700.0)
        tie = definition.run_tie_out(self.company, date(2026, 1, 31))
        self.assertTrue(tie["passed"])
        with self.assertRaisesRegex(ValidationError, "management-only"):
            with self.env.cr.savepoint():
                self.env["report.definition"].create(
                    {
                        "company_id": self.company.id,
                        "name": "Statutory filter test",
                        "owner_id": self.env.user.id,
                        "is_statutory": True,
                        "partner_ids": [(6, 0, [self.partner_a.id])],
                    }
                )

    def test_style_template_change_does_not_clone_or_version_definition(self):
        definition = self._definition(self._complete_rows())
        version_before = definition.current_version
        hash_before = definition.content_hash
        preview = definition.preview_data(self.company, date(2026, 1, 31))
        self.assertTrue(any("Acme Management Header" in line for line in preview["header"]))
        self.style.write({"header": "Updated Management Header", "footer": "Updated Footer"})
        preview2 = definition.preview_data(self.company, date(2026, 1, 31))
        self.assertTrue(any("Updated Management Header" in line for line in preview2["header"]))
        self.assertFalse(any("Acme Management Header" in line for line in preview2["header"]))
        self.assertEqual(definition.current_version, version_before)
        self.assertEqual(definition.content_hash, hash_before)
        self.assertEqual(len(definition.version_ids), 1)
        self.assertEqual(definition.style_template_id, self.style)

    def test_note_and_header_rows_group_tags_appear_on_face(self):
        rows = self._complete_rows(
            group_tag="core"
        ) + [
            {"key": "note_cash", "label": "Prepared on a cash basis", "row_type": "note", "section": "memo", "display_sign": "normal"},
            {"key": "hdr_memo", "label": "Memorandum", "row_type": "header", "section": "memo", "display_sign": "normal"},
        ]
        definition = self._definition(rows)
        preview = definition.preview_data(self.company, date(2026, 1, 31))
        displayed = {row["key"]: row for row in preview["columns"][0]["rows"]}
        self.assertEqual(displayed["note_cash"]["row_type"], "note")
        self.assertEqual(displayed["hdr_memo"]["row_type"], "header")
        self.assertEqual(displayed["revenue"]["group_tag"], "core")
        pdf = definition.render_pdf(self.company, date(2026, 1, 31), preview=preview)
        text = pdf["content"].decode("latin1")
        self.assertIn("NOTE: Prepared on a cash basis", text)
        self.assertIn("HEADER: Memorandum", text)

    def test_shared_definition_visible_to_named_group_editable_only_by_editor_and_saves_version(self):
        group = self.env["res.groups"].create({"name": "Extras Shared Group"})
        viewer_group = self.env.ref("odoo_financial_reports.group_report_viewer")
        editor_group = self.env.ref("odoo_financial_reports.group_report_editor")
        base_user = self.env.ref("base.group_user")
        viewer = self.env["res.users"].create(
            {"name": "Extras Viewer", "login": "extras_viewer_test", "company_id": self.company.id, "company_ids": [(6, 0, [self.company.id])], "group_ids": [(6, 0, [base_user.id, viewer_group.id, group.id])]}
        )
        editor = self.env["res.users"].create(
            {"name": "Extras Editor", "login": "extras_editor_test", "company_id": self.company.id, "company_ids": [(6, 0, [self.company.id])], "group_ids": [(6, 0, [base_user.id, editor_group.id, group.id])]}
        )
        definition = self._definition(self._complete_rows(), visibility="shared", shared_group_id=group.id)
        self.assertTrue(definition.can_run(viewer))
        self.assertFalse(definition.can_edit(viewer))
        self.assertTrue(definition.can_edit(editor))
        with self.assertRaises(AccessError):
            definition.with_user(viewer).write({"name": "Viewer cannot edit"})
        definition.with_user(editor).write({"name": "Editor changed name"})
        self.assertEqual(definition.current_version, 2)
        self.assertEqual(len(definition.version_ids), 2)
