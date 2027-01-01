# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""v1.1 builder extras: style template, exclusions, filters, notes tags and comparisons."""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")
EXCLUDED_TYPES = (
    "asset_cash_unaffected",  # placeholder never matched; real excluded types come from the balance service
)


class ReportBudgetSource(models.Model):
    _name = "report.budget.source"
    _description = "Declared budget source for builder budget columns"
    _order = "name, id"

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    note = fields.Text()


class ReportStyleTemplate(models.Model):
    _name = "report.style.template"
    _description = "Report style template (logo, header, footer) separate from definitions"
    _order = "name, id"

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    header = fields.Char(string="Header text")
    footer = fields.Char(string="Footer text")
    logo = fields.Image(string="Logo", max_width=512, max_height=256)


class ReportDefinitionExclusion(models.Model):
    _name = "report.definition.exclusion"
    _description = "Excluded active account with required reason"
    _order = "definition_id, id"

    definition_id = fields.Many2one("report.definition", required=True, ondelete="cascade", index=True)
    account_id = fields.Many2one("account.account", required=True, string="Account")
    reason = fields.Text(required=True)
    active = fields.Boolean(default=True)

    @api.constrains("reason", "account_id", "definition_id")
    def _check_reason(self):
        for record in self:
            if not (record.reason or "").strip():
                raise ValidationError("An exclusion entry requires a reason.")
            duplicates = self.search_count(
                [
                    ("definition_id", "=", record.definition_id.id),
                    ("account_id", "=", record.account_id.id),
                    ("active", "=", True),
                    ("id", "!=", record.id),
                ]
            )
            if duplicates:
                raise ValidationError("An account can be excluded once per definition.")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportDefinitionExtras(models.Model):
    _inherit = "report.definition"

    style_template_id = fields.Many2one("report.style.template", string="Style template")
    exclusion_ids = fields.One2many("report.definition.exclusion", "definition_id", string="Exclusions")
    partner_ids = fields.Many2many("res.partner", string="Partner filter")
    analytic_account_ids = fields.Many2many("account.analytic.account", string="Analytic filter")

    @api.constrains("is_statutory", "partner_ids", "analytic_account_ids")
    def _check_management_filters(self):
        for record in self:
            if record.is_statutory and (record.partner_ids or record.analytic_account_ids):
                raise ValidationError("Partner and analytic filters are management-only and cannot be applied to a statutory definition.")

    def compare_amounts(self, current, prior, rounding=2):
        current_d = Decimal(str(current or 0))
        prior_d = Decimal(str(prior or 0))
        variance = current_d - prior_d
        if abs(prior_d) < Decimal("0.005") or current_d * prior_d < 0:
            percent = None
        else:
            percent = float(variance / abs(prior_d) * Decimal("100"))
        quantum = Decimal("1").scaleb(-int(rounding or 0))
        return {
            "variance": float(variance.quantize(quantum, rounding=ROUND_HALF_UP)),
            "percent_change": None if percent is None else round(percent, 2),
        }

    def _filtered_balance_rows(self, options):
        from .report_financial_balance import EXCLUDED_TYPES  # noqa: PLC0415

        company = options.company_id
        states = tuple(self.env["report.financial.balance"]._get_states(options))
        extra = []
        params = [
            options.date_from,
            options.date_from,
            options.date_to,
            options.date_to,
            company.id,
            options.date_to,
            states,
            EXCLUDED_TYPES,
        ]
        if self.partner_ids:
            extra.append("AND aml.partner_id IN %s")
            params.append(tuple(self.partner_ids.ids))
        if self.analytic_account_ids:
            analytic_ids = [str(analytic_id) for analytic_id in self.analytic_account_ids.ids]
            extra.append("AND aml.analytic_distribution ?| %s")
            params.append(analytic_ids)
        query = """
            SELECT aml.account_id,
                   COALESCE(SUM(aml.balance) FILTER (WHERE aml.date < %s), 0),
                   COALESCE(SUM(aml.balance) FILTER (WHERE aml.date BETWEEN %s AND %s), 0),
                   COALESCE(SUM(aml.balance) FILTER (WHERE aml.date <= %s), 0)
            FROM account_move_line aml
            JOIN account_account aa ON aa.id = aml.account_id
            WHERE aml.company_id = %s
              AND aml.date <= %s
              AND aml.parent_state IN %s
              AND aa.account_type NOT IN %s
              {}
            GROUP BY aml.account_id
        """.format("\n              ".join(extra))
        self.env.flush_all()
        self.env.cr.execute(query, tuple(params))
        raw = self.env.cr.fetchall()
        if not raw:
            return []
        account_ids = [row[0] for row in raw]
        accounts = self.env["account.account"].with_company(company).browse(account_ids)
        info = {}
        for account in accounts.read(["code", "name", "account_type", "group_id"]):
            group = account["group_id"]
            info[account["id"]] = {
                "code": account["code"] or "",
                "name": account["name"] or "",
                "account_type": account["account_type"] or "",
                "group_id": group[0] if group else False,
                "group_name": group[1] if group else "",
            }
        rows = []
        for account_id, opening, movement, closing in raw:
            meta = info.get(account_id)
            if not meta:
                continue
            mode = self.env["report.financial.balance"].get_mode(meta["account_type"])
            if not mode:
                continue
            opening_d, movement_d, closing_d = quantize(opening), quantize(movement), quantize(closing)
            if mode == "movement":
                opening_d = Decimal("0")
                closing_d = movement_d
            rows.append(
                {
                    "account_id": account_id,
                    "code": meta["code"],
                    "name": meta["name"],
                    "account_type": meta["account_type"],
                    "group_id": meta["group_id"],
                    "group_name": meta["group_name"],
                    "mode": mode,
                    "opening": opening_d,
                    "movement": movement_d,
                    "closing": closing_d,
                }
            )
        rows.sort(key=lambda item: (item["code"], item["account_id"]))
        return rows

    def _get_balance_rows(self, options):
        if not (self.partner_ids or self.analytic_account_ids):
            return self.env["report.financial.balance"].get_account_balances(options)
        return self._filtered_balance_rows(options)

    def _scope_lines(self):
        lines = []
        if self.partner_ids:
            lines.append("Scope: Partner filter: {}".format(", ".join(self.partner_ids.mapped("display_name"))))
        if self.analytic_account_ids:
            lines.append("Scope: Analytic filter: {}".format(", ".join(self.analytic_account_ids.mapped("name"))))
        if self.style_template_id:
            if self.style_template_id.header:
                lines.append("Style header: {}".format(self.style_template_id.header))
            if self.style_template_id.footer:
                lines.append("Style footer: {}".format(self.style_template_id.footer))
        return lines
