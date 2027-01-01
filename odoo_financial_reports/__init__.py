# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from . import models


def post_init_hook(env):
    """Wrap the OCA general ledger and journal ledger in the plugin menu when the OCA module is installed."""
    wrap_oca_reports(env)


def wrap_oca_reports(env):
    root = env.ref("odoo_financial_reports.menu_financial_reports_root", raise_if_not_found=False)
    if not root:
        return
    menu_model = env["ir.ui.menu"]
    accounting = env.ref("odoo_financial_reports.menu_financial_reports_accounting", raise_if_not_found=False)
    parent = accounting or root
    for xmlid, name, sequence in (
        ("account_financial_report.action_general_ledger_wizard", "General Ledger", 20),
        ("account_financial_report.action_journal_ledger_wizard", "Journal Ledger", 30),
    ):
        action = env.ref(xmlid, raise_if_not_found=False)
        if not action:
            continue
        if menu_model.search_count([("name", "=", name)]):
            continue
        menu_model.create(
            {
                "name": name,
                "parent_id": parent.id,
                "sequence": sequence,
                "action": action._get_action_reference() if hasattr(action, "_get_action_reference") else f"ir.actions.act_window,{action.id}",
            }
        )
