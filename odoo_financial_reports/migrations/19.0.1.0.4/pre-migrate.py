# SPDX-License-Identifier: LGPL-3.0-only
def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        UPDATE ir_ui_menu
        SET parent_id = (
            SELECT res_id FROM ir_model_data
            WHERE module = 'odoo_financial_reports' AND name = 'menu_financial_reports_accounting'
        )
        WHERE (name->>'en_US') IN ('General Ledger', 'Journal Ledger')
          AND parent_id = (
              SELECT res_id FROM ir_model_data
              WHERE module = 'odoo_financial_reports' AND name = 'menu_financial_reports_root'
          )
        """
    )
