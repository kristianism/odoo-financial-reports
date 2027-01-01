# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import os

from odoo.modules.module import get_module_path
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInstall(TransactionCase):
    """Smoke tests proving the harness installs the module on a clean database."""

    def test_module_installed(self):
        module = self.env["ir.module.module"].search(
            [("name", "=", "odoo_financial_reports")], limit=1
        )
        self.assertTrue(module, "module record must exist")
        self.assertEqual(module.state, "installed")

    def test_dependencies_installed(self):
        for name in ("account", "l10n_ph"):
            module = self.env["ir.module.module"].search([("name", "=", name)], limit=1)
            self.assertEqual(module.state, "installed", f"{name} must be installed")

    def test_version_line(self):
        module = self.env["ir.module.module"].search(
            [("name", "=", "odoo_financial_reports")], limit=1
        )
        self.assertTrue(
            (module.latest_version or "").startswith("19.0."),
            f"expected a 19.0 version line, got {module.latest_version!r}",
        )

    def test_clean_database_has_no_moves(self):
        # AC1: installing on a clean database must not create accounting data.
        self.assertEqual(
            self.env["account.move"].search_count([]),
            0,
            "install must not create journal entries",
        )

    def test_application_flag_puts_it_in_the_apps_filter(self):
        # The module must be an application so it appears under the Apps filter.
        module = self.env["ir.module.module"].search(
            [("name", "=", "odoo_financial_reports")], limit=1
        )
        self.assertTrue(module.application, "manifest must set application True")
        in_apps = self.env["ir.module.module"].search(
            [("application", "=", True), ("name", "=", "odoo_financial_reports")], limit=1
        )
        self.assertEqual(in_apps, module)

    def test_app_tile_assets_exist(self):
        # The Apps list reads the icon from static/description and the description
        # from the manifest; both must be present for a legitimate app tile.
        module = self.env["ir.module.module"].search(
            [("name", "=", "odoo_financial_reports")], limit=1
        )
        self.assertTrue((module.summary or "").strip(), "summary is required for the app tile")
        self.assertTrue((module.description or "").strip(), "description is required")
        path = get_module_path("odoo_financial_reports")
        icon = os.path.join(path, "static", "description", "icon.png")
        self.assertTrue(os.path.isfile(icon), "static/description/icon.png must exist")
        with open(icon, "rb") as fh:
            self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n", "icon must be a PNG")
        self.assertTrue(
            os.path.isfile(os.path.join(path, "static", "description", "index.html")),
            "static/description/index.html must exist",
        )

    def test_fx_revaluation_feature_removed_and_no_posting_action_ships(self):
        # Local-currency scope (INTENT NG8/AC16): no FX wizard, menu, action or view ships.
        self.assertFalse(
            self.env["ir.model"].search_count([("model", "ilike", "report.fx.revaluation")])
        )
        self.assertFalse(self.env["ir.ui.menu"].search_count([("name", "ilike", "FX Revaluation")]))
        for xmlid in (
            "odoo_financial_reports.action_report_fx_revaluation",
            "odoo_financial_reports.view_report_fx_revaluation_form",
            "odoo_financial_reports.menu_report_fx_revaluation",
        ):
            self.assertIsNone(self.env.ref(xmlid, raise_if_not_found=False))
        path = get_module_path("odoo_financial_reports")
        for root, _dirs, files in os.walk(os.path.join(path, "models")):
            for filename in files:
                if not filename.endswith(".py"):
                    continue
                with open(os.path.join(root, filename), encoding="utf-8") as handle:
                    source = handle.read()
                self.assertNotIn("action_post", source, f"{filename} must not post accounting entries")
                self.assertNotIn("_reverse_moves", source, f"{filename} must not reverse accounting entries")
