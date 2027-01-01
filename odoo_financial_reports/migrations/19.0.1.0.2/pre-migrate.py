# SPDX-License-Identifier: LGPL-3.0-only
# Remove redundant OCA report wrappers and the duplicate fixed-asset shortcut.
def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        DELETE FROM ir_ui_menu
        WHERE (name->>'en_US') IN ('Aged Partner Balance (OCA)', 'Open Items (OCA)')
          AND parent_id = (
              SELECT res_id FROM ir_model_data
              WHERE module = 'odoo_financial_reports' AND name = 'menu_financial_reports_root'
          )
        """
    )
    cr.execute(
        """
        DELETE FROM ir_ui_menu
        WHERE id = (
            SELECT res_id FROM ir_model_data
            WHERE module = 'odoo_financial_reports' AND name = 'menu_report_fixed_asset_rollforward_assets'
        )
        """
    )
