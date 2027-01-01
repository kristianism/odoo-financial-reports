# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Fixed asset roll-forward: class-level movement schedule and ledger assertions over the OCA asset module.

The wizard reads the installed OCA asset records (account.asset, account.asset.line) for the company and
builds a roll-forward by asset class: opening net book value, additions, disposals at net book value,
depreciation charged in the period and closing net book value. It never replaces or edits the OCA
module: the existing OCA Financial Assets report is left untouched and the roll-forward is added beside
it. The assertions compare the posted per-asset charge total with the posted depreciation expense and
the credits to accumulated depreciation in the period, and the closing net book value with the ledger
(asset cost accounts less accumulated depreciation accounts) as of the period end. The wizard posts
nothing.
"""

from collections import OrderedDict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def day_before(day):
    return day - timedelta(days=1)


class ReportFixedAssetRollforwardLine(models.TransientModel):
    _name = "report.fixed.asset.rollforward.line"
    _description = "Fixed asset roll-forward line"
    _order = "sequence, id"

    wizard_id = fields.Many2one(
        "report.fixed.asset.rollforward.wizard", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    asset_class = fields.Char(string="Asset class")
    asset_count = fields.Integer(string="Assets")
    opening = fields.Monetary(currency_field="currency_id")
    additions = fields.Monetary(currency_field="currency_id")
    disposals = fields.Monetary(currency_field="currency_id")
    depreciation = fields.Monetary(currency_field="currency_id")
    closing = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportFixedAssetRollforwardWizard(models.TransientModel):
    _name = "report.fixed.asset.rollforward.wizard"
    _inherit = ["report.financial.options.mixin"]
    _description = "Fixed asset roll-forward"

    asset_group_ids = fields.Many2many(
        "account.asset.group", string="Asset classes", help="Leave empty for every class."
    )
    line_ids = fields.One2many(
        "report.fixed.asset.rollforward.line", "wizard_id", string="Asset classes"
    )
    total_opening = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    total_additions = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    total_disposals = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    total_depreciation = fields.Monetary(
        currency_field="currency_id", compute="_compute_totals", store=False
    )
    total_closing = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    charge_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_ledger_tie", store=False, string="Per-asset charge total"
    )
    posted_depreciation = fields.Monetary(
        currency_field="currency_id", compute="_compute_ledger_tie", store=False, string="Posted depreciation expense"
    )
    accumulated_credit = fields.Monetary(
        currency_field="currency_id",
        compute="_compute_ledger_tie",
        store=False,
        string="Accumulated depreciation credited",
    )
    charge_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_ledger_tie", store=False
    )
    accumulated_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_ledger_tie", store=False
    )
    ledger_nbv = fields.Monetary(
        currency_field="currency_id", compute="_compute_ledger_tie", store=False, string="Ledger net book value"
    )
    nbv_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_ledger_tie", store=False
    )
    nbv_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_ledger_tie",
        store=False,
        string="Ledger tie",
    )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from > wizard.date_to:
                raise ValidationError("The period start must not be later than the period end.")

    def _get_assets(self):
        self.ensure_one()
        domain = [("company_id", "=", self.company_id.id)]
        if self.asset_group_ids:
            domain.append(("group_ids", "in", self.asset_group_ids.ids))
        return self.env["account.asset"].with_context(active_test=False).search(domain)

    @staticmethod
    def _accumulated_until(asset, until):
        total = Decimal("0")
        for line in asset.depreciation_line_ids:
            if (
                line.type == "depreciate"
                and line.move_check
                and line.line_date
                and line.line_date <= until
            ):
                total += quantize(line.amount)
        return quantize(total)

    def action_generate(self):
        """Build the class-level roll-forward from the OCA asset records; no ledger write."""
        for wizard in self:
            wizard.line_ids.unlink()
            assets = wizard._get_assets()
            classes = OrderedDict()
            for asset in assets:
                if not asset.date_start or asset.date_start > wizard.date_to:
                    continue
                class_name = ", ".join(sorted(set(asset.group_ids.mapped("name")))) or "Ungrouped"
                stats = classes.setdefault(
                    class_name,
                    {
                        "count": 0,
                        "opening": Decimal("0"),
                        "additions": Decimal("0"),
                        "disposals": Decimal("0"),
                        "depreciation": Decimal("0"),
                        "closing": Decimal("0"),
                    },
                )
                stats["count"] += 1
                cost = quantize(asset.purchase_value)
                removed = asset.date_remove if asset.state == "removed" and asset.date_remove else False
                if asset.date_start < wizard.date_from and not (removed and removed < wizard.date_from):
                    stats["opening"] += cost - wizard._accumulated_until(asset, day_before(wizard.date_from))
                if wizard.date_from <= asset.date_start <= wizard.date_to:
                    stats["additions"] += cost
                for line in asset.depreciation_line_ids:
                    if (
                        line.type == "depreciate"
                        and line.move_check
                        and line.line_date
                        and wizard.date_from <= line.line_date <= wizard.date_to
                    ):
                        stats["depreciation"] += quantize(line.amount)
                if removed and wizard.date_from <= removed <= wizard.date_to:
                    stats["disposals"] += cost - wizard._accumulated_until(asset, removed)
                elif not (removed and removed <= wizard.date_to):
                    stats["closing"] += cost - wizard._accumulated_until(asset, wizard.date_to)
            commands = []
            sequence = 0
            for class_name in sorted(classes):
                stats = classes[class_name]
                sequence += 10
                commands.append(
                    (
                        0,
                        0,
                        {
                            "sequence": sequence,
                            "asset_class": class_name,
                            "asset_count": stats["count"],
                            "opening": float(quantize(stats["opening"])),
                            "additions": float(quantize(stats["additions"])),
                            "disposals": float(quantize(stats["disposals"])),
                            "depreciation": float(quantize(stats["depreciation"])),
                            "closing": float(quantize(stats["closing"])),
                        },
                    )
                )
            wizard.write({"line_ids": commands})
        return True

    @api.depends(
        "line_ids.opening",
        "line_ids.additions",
        "line_ids.disposals",
        "line_ids.depreciation",
        "line_ids.closing",
    )
    def _compute_totals(self):
        for wizard in self:
            totals = {
                "total_opening": Decimal("0"),
                "total_additions": Decimal("0"),
                "total_disposals": Decimal("0"),
                "total_depreciation": Decimal("0"),
                "total_closing": Decimal("0"),
            }
            keys = {
                "opening": "total_opening",
                "additions": "total_additions",
                "disposals": "total_disposals",
                "depreciation": "total_depreciation",
                "closing": "total_closing",
            }
            for line in wizard.line_ids:
                for field_name, total_key in keys.items():
                    totals[total_key] += quantize(getattr(line, field_name))
            for total_key, value in totals.items():
                setattr(wizard, total_key, float(value))

    def _ledger_sum(self, kind, account_ids):
        self.ensure_one()
        if not account_ids:
            return Decimal("0.00")
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        params = [self.company_id.id, tuple(account_ids), states]
        if kind == "expense":
            query = """
                SELECT COALESCE(SUM(aml.balance), 0)
                FROM account_move_line aml
                JOIN account_move am ON am.id = aml.move_id
                WHERE aml.company_id = %s AND aml.account_id IN %s AND am.state IN %s
                  AND aml.date BETWEEN %s AND %s
            """
            params += [self.date_from, self.date_to]
        elif kind == "accum_credit":
            query = """
                SELECT COALESCE(SUM(aml.credit), 0)
                FROM account_move_line aml
                JOIN account_move am ON am.id = aml.move_id
                WHERE aml.company_id = %s AND aml.account_id IN %s AND am.state IN %s
                  AND aml.date BETWEEN %s AND %s
            """
            params += [self.date_from, self.date_to]
        else:
            query = """
                SELECT COALESCE(SUM(aml.balance), 0)
                FROM account_move_line aml
                JOIN account_move am ON am.id = aml.move_id
                WHERE aml.company_id = %s AND aml.account_id IN %s AND am.state IN %s
                  AND aml.date <= %s
            """
            params.append(self.date_to)
        self.env.cr.execute(query, params)
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    @api.depends(
        "company_id",
        "date_from",
        "date_to",
        "asset_group_ids",
        "line_ids.closing",
        "line_ids.depreciation",
        "posted_only",
    )
    def _compute_ledger_tie(self):
        for wizard in self:
            assets = wizard._get_assets()
            asset_lines = wizard.env["account.asset.line"].search(
                [
                    ("asset_id", "in", assets.ids),
                    ("type", "=", "depreciate"),
                    ("move_check", "=", True),
                    ("line_date", ">=", wizard.date_from),
                    ("line_date", "<=", wizard.date_to),
                ]
            )
            charge = Decimal("0")
            for line in asset_lines:
                charge += quantize(line.amount)
            charge = quantize(charge)
            asset_accounts = assets.mapped("profile_id.account_asset_id").ids
            accum_accounts = assets.mapped("profile_id.account_depreciation_id").ids
            expense_accounts = assets.mapped("profile_id.account_expense_depreciation_id").ids
            posted = wizard._ledger_sum("expense", expense_accounts)
            accumulated = wizard._ledger_sum("accum_credit", accum_accounts)
            ledger_nbv = quantize(
                wizard._ledger_sum("nbv", asset_accounts) + wizard._ledger_sum("nbv", accum_accounts)
            )
            closing = Decimal("0")
            for line in wizard.line_ids:
                closing += quantize(line.closing)
            closing = quantize(closing)
            nbv_difference = quantize(ledger_nbv - closing)
            wizard.charge_total = float(charge)
            wizard.posted_depreciation = float(posted)
            wizard.accumulated_credit = float(accumulated)
            wizard.charge_difference = float(quantize(posted - charge))
            wizard.accumulated_difference = float(quantize(accumulated - charge))
            wizard.ledger_nbv = float(ledger_nbv)
            wizard.nbv_difference = float(nbv_difference)
            wizard.nbv_state = "pass" if nbv_difference == 0 else "fail"
