# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Close console: one screen per period with checklist state, failing assertions, report links and sign-off.

The console is read-only with respect to accounting data: refreshing it searches the close checklist,
collects the failing assertions of its steps and lists report links. Every failing assertion opens the
related record in one click and every report link opens its report action. Nothing in the console writes
to account.move or account.move.line.
"""

from odoo import api, fields, models

CONSOLE_REPORTS = [
    ("Trial Balance", "odoo_financial_reports.action_report_trial_balance"),
    ("Statement of Comprehensive Income", "odoo_financial_reports.action_report_income_statement"),
    ("Statement of Financial Position", "odoo_financial_reports.action_report_balance_sheet"),
    ("Statement of Cash Flows", "odoo_financial_reports.action_report_cash_flow"),
    ("Statement of Changes in Equity", "odoo_financial_reports.action_report_sce"),
    ("Bank and Subledger Tie-Out", "odoo_financial_reports.action_report_reconciliation_panel"),
    ("GRNI and Cut-Off Exceptions", "odoo_financial_reports.action_report_cutoff_wizard"),
    ("Inventory and COGS Reconciliation", "odoo_financial_reports.action_report_inventory_cogs"),
    ("VAT and Withholding", "odoo_financial_reports.action_report_vat_wizard"),
    ("Book-to-Tax Reconciliation", "odoo_financial_reports.action_report_book_tax_wizard"),
    ("Flux Review Sheet", "odoo_financial_reports.action_report_flux_sheet"),
    ("Close Checklists", "odoo_financial_reports.action_report_close_checklist"),
    ("Close Certificates", "odoo_financial_reports.action_report_close_certificate"),
]


class ReportCloseConsoleAssertion(models.TransientModel):
    _name = "report.close.console.assertion"
    _description = "Close console failing assertion"
    _order = "id"

    console_id = fields.Many2one("report.close.console", required=True, ondelete="cascade", index=True)
    name = fields.Char(string="Assertion")
    tie_target = fields.Char(string="Ties to")
    source = fields.Char(string="Source")
    expected = fields.Float()
    actual = fields.Float()
    difference = fields.Float()
    step_code = fields.Char(string="Step")
    open_model = fields.Char(string="Open model")
    open_res_id = fields.Integer(string="Open record")
    note = fields.Char()

    def action_open(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.source or "Close console record",
            "res_model": self.open_model,
            "res_id": self.open_res_id,
            "view_mode": "form",
            "target": "current",
        }


class ReportCloseConsoleLink(models.TransientModel):
    _name = "report.close.console.link"
    _description = "Close console report link"
    _order = "id"

    console_id = fields.Many2one("report.close.console", required=True, ondelete="cascade", index=True)
    name = fields.Char(string="Report")
    action_xmlid = fields.Char(string="Action")

    def action_open(self):
        self.ensure_one()
        return self.env["ir.actions.actions"]._for_xml_id(self.action_xmlid)


class ReportCloseConsole(models.TransientModel):
    _name = "report.close.console"
    _description = "Close console"
    _inherit = ["report.financial.options.mixin"]
    _rec_name = "display_name"

    display_name = fields.Char(compute="_compute_display_name", store=False)
    period_type = fields.Selection(
        selection=[("monthly", "Monthly"), ("annual", "Annual")],
        required=True,
        default="monthly",
        string="Close type",
    )
    checklist_id = fields.Many2one("report.close.checklist", readonly=True, string="Checklist")
    checklist_name = fields.Char(readonly=True, string="Close checklist")
    checklist_summary = fields.Text(readonly=True, string="Checklist state")
    signoff_status = fields.Text(readonly=True, string="Sign-off readiness")
    failing_line_ids = fields.One2many(
        "report.close.console.assertion", "console_id", string="Failing assertions", readonly=True
    )
    link_ids = fields.One2many(
        "report.close.console.link", "console_id", string="Reports", readonly=True
    )

    @api.depends("company_id", "date_from", "date_to", "period_type")
    def _compute_display_name(self):
        for console in self:
            console.display_name = "Close console {} to {}".format(console.date_from or "", console.date_to or "")

    def action_refresh(self):
        """Read checklist state and failing assertions; never writes to accounting data."""
        for console in self:
            console.failing_line_ids.unlink()
            console.link_ids.unlink()
            checklist = self.env["report.close.checklist"].search(
                [
                    ("company_id", "=", console.company_id.id),
                    ("date_from", "=", console.date_from),
                    ("date_to", "=", console.date_to),
                    ("period_type", "=", console.period_type),
                ],
                order="id desc",
                limit=1,
            )
            failing_commands = []
            if checklist:
                for step in checklist.step_ids.filtered(lambda row: row.assertion_state == "fail"):
                    failing_commands.append(
                        (
                            0,
                            0,
                            {
                                "name": step.name or "",
                                "tie_target": step.tie_target or "",
                                "source": "Close checklist: {}".format(step.name or step.code or ""),
                                "expected": step.expected,
                                "actual": step.actual,
                                "difference": step.assertion_difference,
                                "step_code": step.code or "",
                                "open_model": "report.close.checklist",
                                "open_res_id": checklist.id,
                                "note": "Accepted exception" if step.state == "exception" else "Unresolved",
                            },
                        )
                    )
                summary = (
                    "Checklist {} ({}): {}/{} complete, {} accepted exceptions, {} open, "
                    "{} failing assertions"
                ).format(
                    checklist.name or "",
                    checklist.period_type,
                    checklist.complete_steps,
                    checklist.total_steps,
                    checklist.exception_steps,
                    checklist.open_steps,
                    checklist.failing_assertions,
                )
            else:
                summary = "No close checklist exists for this period and close type."
            log = [summary]
            flux = self.env["report.flux.sheet"].search(
                [
                    ("company_id", "=", console.company_id.id),
                    ("date_from", "=", console.date_from),
                    ("date_to", "=", console.date_to),
                ],
                order="id desc",
                limit=1,
            )
            if flux:
                log.append(
                    "Flux sheet {}: state {}, {} movers above threshold, {} unexplained".format(
                        flux.name or "",
                        flux.state,
                        flux.mover_count,
                        flux.unexplained_count,
                    )
                )
            else:
                log.append("No flux review sheet exists for this period.")
            certificate = self.env["report.close.certificate"].search(
                [
                    ("company_id", "=", console.company_id.id),
                    ("date_from", "=", console.date_from),
                    ("date_to", "=", console.date_to),
                ],
                order="id desc",
                limit=1,
            )
            if certificate:
                log.append(
                    "Close certificate {}: state {}; trial balance hash {}".format(
                        certificate.name or "",
                        certificate.state,
                        certificate.trial_balance_hash or "",
                    )
                )
            else:
                log.append("No close certificate exists for this period.")
            link_commands = [
                (0, 0, {"name": name, "action_xmlid": xmlid}) for name, xmlid in CONSOLE_REPORTS
            ]
            console.write(
                {
                    "checklist_id": checklist.id if checklist else False,
                    "checklist_name": checklist.name if checklist else "",
                    "checklist_summary": summary,
                    "signoff_status": "\n".join(log),
                    "failing_line_ids": failing_commands,
                    "link_ids": link_commands,
                }
            )
        return True

    def action_open_checklist(self):
        self.ensure_one()
        return self.env["ir.actions.actions"]._for_xml_id(
            "odoo_financial_reports.action_report_close_checklist"
        )
