# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import hashlib
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestReportBuilderDefinition(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.viewer_group = cls.env.ref("odoo_financial_reports.group_report_viewer")
        cls.editor_group = cls.env.ref("odoo_financial_reports.group_report_editor")
        cls.admin_group = cls.env.ref("odoo_financial_reports.group_report_administrator")
        cls.base_user = cls.env.ref("base.group_user")
        cls.viewer = cls.env["res.users"].create(
            {
                "name": "Report Viewer",
                "login": "report_viewer_test",
                "company_id": cls.company.id,
                "company_ids": [(6, 0, [cls.company.id])],
                "group_ids": [(6, 0, [cls.base_user.id, cls.viewer_group.id])],
            }
        )
        cls.editor = cls.env["res.users"].create(
            {
                "name": "Report Editor",
                "login": "report_editor_test",
                "company_id": cls.company.id,
                "company_ids": [(6, 0, [cls.company.id])],
                "group_ids": [(6, 0, [cls.base_user.id, cls.editor_group.id])],
            }
        )
        cls.other_group = cls.env["res.groups"].create({"name": "Shared Report Group Test"})

    def _definition(self, **extra):
        values = {
            "company_id": self.company.id,
            "name": "Custom P&L",
            "description": "Initial layout",
            "owner_id": self.env.user.id,
            "visibility": "private",
        }
        values.update(extra)
        return self.env["report.definition"].create(values)

    def test_save_creates_version_two_with_hash_and_diff_and_keeps_version_one(self):
        definition = self._definition(is_used_for_export=True)
        self.assertEqual(definition.current_version, 1)
        self.assertEqual(len(definition.version_ids), 1)
        first = definition.version_ids
        first_hash = definition.content_hash
        self.assertTrue(first_hash)
        self.assertEqual(first.content_hash, first_hash)
        self.assertEqual(first.author_id, self.env.user)
        self.assertTrue(first.created_at)
        self.assertFalse(first.parent_version_id)
        definition.write({"name": "Custom P&L Revised", "description": "Changed layout"})
        self.assertEqual(definition.current_version, 2)
        self.assertNotEqual(definition.content_hash, first_hash)
        self.assertEqual(len(definition.version_ids), 2)
        versions = definition.version_ids.sorted(key=lambda version: version.version_number)
        self.assertEqual(versions[0].version_number, 1)
        self.assertEqual(versions[0].content_hash, first_hash)
        self.assertEqual(versions[0].field_diff, first.field_diff)
        self.assertEqual(versions[1].version_number, 2)
        self.assertEqual(versions[1].parent_version_id, versions[0])
        self.assertEqual(versions[1].content_hash, definition.content_hash)
        self.assertIn("name", versions[1].field_diff)
        self.assertIn("Custom P&L Revised", versions[1].field_diff)
        with self.assertRaisesRegex(UserError, "immutable"):
            versions[0].write({"field_diff": "tampered"})
        with self.assertRaisesRegex(UserError, "immutable"):
            versions[0].unlink()

    def test_statutory_definition_is_read_only_with_message_and_clone_to_custom(self):
        statutory = self._definition(name="Statutory Income Statement", is_statutory=True)
        with self.assertRaisesRegex(UserError, "Statutory definitions are read-only"):
            statutory.write({"name": "Tampered"})
        form_arch = self.env["report.definition"].get_view(view_type="form")["arch"]
        self.assertIn("Statutory definition: read-only", form_arch)
        action = statutory.action_clone_custom()
        custom = self.env["report.definition"].browse(action["res_id"])
        self.assertFalse(custom.is_statutory)
        self.assertEqual(custom.owner_id, self.env.user)
        self.assertEqual(custom.visibility, "private")
        self.assertEqual(custom.name, "Statutory Income Statement (custom)")
        self.assertEqual(custom.current_version, 1)
        custom.write({"name": "Editable custom copy"})
        self.assertEqual(custom.current_version, 2)

    def test_shared_visibility_requires_group_within_one_company(self):
        with self.assertRaises(ValidationError):
            self._definition(visibility="shared", shared_group_id=False)
        with self.assertRaises(ValidationError):
            self._definition(visibility="private", shared_group_id=self.other_group.id)
        shared = self._definition(visibility="shared", shared_group_id=self.other_group.id)
        self.viewer.write({"group_ids": [(4, self.other_group.id)]})
        self.assertTrue(shared.can_run(self.viewer))
        self.assertFalse(shared.can_edit(self.viewer))
        other_company = self.env["res.company"].create({"name": "Other Report Company"})
        outsider = self.env["res.users"].create(
            {
                "name": "Outsider Viewer",
                "login": "report_outsider_test",
                "company_id": other_company.id,
                "company_ids": [(6, 0, [other_company.id])],
                "group_ids": [(6, 0, [self.base_user.id, self.viewer_group.id, self.other_group.id])],
            }
        )
        self.assertFalse(shared.can_run(outsider))
        self.assertFalse(shared.can_edit(outsider))
        private = self._definition(visibility="private", owner_id=self.editor.id)
        self.assertFalse(private.can_run(self.viewer))
        standard = self._definition(visibility="standard")
        self.assertTrue(standard.can_run(self.viewer))
        self.assertFalse(standard.can_edit(self.viewer))
        self.assertEqual(self.env["report.definition"]._role_of(self.viewer), "viewer")
        self.assertEqual(self.env["report.definition"]._role_of(self.editor), "editor")
        admin = self.env["res.users"].create(
            {
                "name": "Report Admin",
                "login": "report_admin_test",
                "company_id": self.company.id,
                "company_ids": [(6, 0, [self.company.id])],
                "group_ids": [(6, 0, [self.base_user.id, self.admin_group.id])],
            }
        )
        self.assertEqual(self.env["report.definition"]._role_of(admin), "administrator")
        self.assertTrue(standard.can_edit(admin))

    def test_archive_replaces_delete_once_referenced_by_export(self):
        definition = self._definition(is_used_for_export=True)
        with self.assertRaisesRegex(UserError, "Archive replaces delete"):
            definition.unlink()
        definition.action_archive()
        self.assertFalse(definition.active)
        self.assertTrue(definition.exists())
        unused = self._definition(name="Unused definition")
        unused.unlink()
        self.assertFalse(unused.exists())
