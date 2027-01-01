# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Provision for doubtful accounts worksheet: aging buckets times a versioned rate table with auditable overrides.

The worksheet reads the aging buckets of receivables at the report date, applies the rate table version
selected on the worksheet (percent per bucket) and any partner override (which must carry a reason and an
approver). The proposed allowance is the sum of the bucket provisions; the rate table version and every
override with its reason and approver are printed on the worksheet. The worksheet never posts an entry.
"""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .report_financial_aging import BUCKET_LABELS, BUCKET_SEQUENCE, BUCKETS

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportAllowanceRateLine(models.Model):
    _name = "report.allowance.rate.line"
    _description = "Allowance rate line"
    _order = "id"

    table_id = fields.Many2one("report.allowance.rate.table", required=True, ondelete="cascade", index=True)
    bucket = fields.Selection(BUCKETS, required=True, string="Bucket")
    rate = fields.Float(string="Rate (%)", digits=(5, 2), required=True)

    @api.constrains("rate")
    def _check_rate(self):
        for line in self:
            if line.rate < 0 or line.rate > 100:
                raise ValidationError("The allowance rate must be between 0 and 100 percent.")

    @api.constrains("table_id", "bucket")
    def _check_unique_bucket(self):
        for line in self:
            duplicates = self.search_count(
                [("table_id", "=", line.table_id.id), ("bucket", "=", line.bucket), ("id", "!=", line.id)]
            )
            if duplicates:
                raise ValidationError("Each allowance bucket can appear once per rate table.")


class ReportAllowanceRateTable(models.Model):
    _name = "report.allowance.rate.table"
    _description = "Allowance rate table"
    _order = "effective_date desc, id desc"

    version = fields.Char(required=True, string="Version")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, string="Company"
    )
    effective_date = fields.Date(required=True, default=fields.Date.context_today, string="Effective date")
    active = fields.Boolean(default=True)
    line_ids = fields.One2many("report.allowance.rate.line", "table_id", string="Rates")


class ReportAllowanceOverride(models.Model):
    _name = "report.allowance.override"
    _description = "Allowance override"
    _order = "id"

    worksheet_id = fields.Many2one(
        "report.allowance.worksheet", required=True, ondelete="cascade", index=True
    )
    partner_id = fields.Many2one("res.partner", required=True, string="Partner")
    bucket = fields.Selection(
        BUCKETS,
        string="Bucket",
        help="Leave empty to override every bucket for the partner.",
    )
    override_rate = fields.Float(string="Override rate (%)", digits=(5, 2), required=True)
    reason = fields.Char(string="Reason")
    approver_id = fields.Many2one("res.users", string="Approver")

    @api.constrains("reason", "approver_id", "override_rate")
    def _check_reason_and_approver(self):
        for record in self:
            if not (record.reason and record.reason.strip()) or not record.approver_id:
                raise ValidationError("An override needs a reason and an approver.")
            if record.override_rate < 0 or record.override_rate > 100:
                raise ValidationError("The override rate must be between 0 and 100 percent.")


class ReportAllowanceLine(models.Model):
    _name = "report.allowance.line"
    _description = "Allowance worksheet line"
    _order = "sequence, id"

    worksheet_id = fields.Many2one(
        "report.allowance.worksheet", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    bucket = fields.Selection(BUCKETS, string="Bucket")
    bucket_label = fields.Char(string="Bucket label")
    item_count = fields.Integer(string="Items")
    base_amount = fields.Monetary(currency_field="currency_id", string="Receivable base")
    rate = fields.Float(string="Rate (%)", digits=(5, 2))
    provision_amount = fields.Monetary(
        currency_field="currency_id", string="Provision"
    )
    currency_id = fields.Many2one(
        "res.currency", related="worksheet_id.currency_id", readonly=True, string="Currency"
    )


class ReportAllowanceWorksheet(models.Model):
    _name = "report.allowance.worksheet"
    _inherit = ["report.financial.options.mixin"]
    _description = "Provision for doubtful accounts worksheet"
    _order = "id desc"

    rate_table_id = fields.Many2one(
        "report.allowance.rate.table",
        required=True,
        string="Rate table",
        default=lambda self: self.env["report.allowance.rate.table"]
        .search(
            [("company_id", "=", self.env.company.id), ("active", "=", True)],
            order="effective_date desc, id desc",
            limit=1,
        )
        .id,
    )
    line_ids = fields.One2many("report.allowance.line", "worksheet_id", string="Buckets")
    override_ids = fields.One2many("report.allowance.override", "worksheet_id", string="Overrides")
    total_base = fields.Monetary(currency_field="currency_id", compute="_compute_totals", store=False)
    proposed_allowance = fields.Monetary(
        currency_field="currency_id", compute="_compute_totals", store=False
    )
    rate_table_version = fields.Char(
        string="Rate table version", compute="_compute_summary", store=False
    )
    override_summary = fields.Text(
        string="Rate table version and overrides", compute="_compute_summary", store=False
    )
    worksheet_text = fields.Text(string="Worksheet", compute="_compute_summary", store=False)

    @api.depends("line_ids.base_amount", "line_ids.provision_amount")
    def _compute_totals(self):
        for worksheet in self:
            base = Decimal("0")
            provision = Decimal("0")
            for line in worksheet.line_ids:
                base += quantize(line.base_amount)
                provision += quantize(line.provision_amount)
            worksheet.total_base = float(base)
            worksheet.proposed_allowance = float(provision)

    @api.depends(
        "rate_table_id.version",
        "override_ids.partner_id",
        "override_ids.bucket",
        "override_ids.override_rate",
        "override_ids.reason",
        "override_ids.approver_id",
        "line_ids.bucket_label",
        "line_ids.base_amount",
        "line_ids.rate",
        "line_ids.provision_amount",
    )
    def _compute_summary(self):
        for worksheet in self:
            version = worksheet.rate_table_id.version or ""
            worksheet.rate_table_version = version
            override_parts = []
            for override in worksheet.override_ids:
                bucket_label = BUCKET_LABELS.get(override.bucket, "All buckets") if override.bucket else "All buckets"
                override_parts.append(
                    f"{override.partner_id.display_name} - {bucket_label}: {override.override_rate:.2f}% - "
                    f"{override.reason or ''} - approved by {override.approver_id.display_name or ''}"
                )
            worksheet.override_summary = "; ".join(
                ([f"Rate table version {version}"] if version else ["No rate table"])
                + override_parts
            )
            rows = [f"Rate table version: {version or ''}", "Bucket | Base | Rate % | Provision"]
            for line in worksheet.line_ids:
                rows.append(
                    f"{line.bucket_label} | {line.base_amount:.2f} | {line.rate:.2f} | {line.provision_amount:.2f}"
                )
            rows.append("Overrides:")
            for part in override_parts:
                rows.append(f"- {part}")
            rows.append(f"Proposed allowance: {worksheet.proposed_allowance:.2f}")
            worksheet.worksheet_text = "\n".join(rows)

    def _effective_rate(self, partner_id, bucket, rate_map, bucket_overrides, partner_overrides):
        if (partner_id, bucket) in bucket_overrides:
            return bucket_overrides[(partner_id, bucket)]
        if partner_id in partner_overrides:
            return partner_overrides[partner_id]
        return rate_map.get(bucket, Decimal("0"))

    def action_generate(self):
        """Build the bucket lines: aging base times rate (with overrides) for the proposal."""
        for worksheet in self:
            if not worksheet.rate_table_id:
                raise ValidationError("Select an allowance rate table first.")
            worksheet.line_ids.unlink()
            items = self.env["report.financial.aging"].get_open_items(worksheet, "receivable")
            rate_map = {line.bucket: Decimal(str(line.rate)) for line in worksheet.rate_table_id.line_ids}
            bucket_overrides = {}
            partner_overrides = {}
            for override in worksheet.override_ids:
                if override.bucket:
                    bucket_overrides[(override.partner_id.id, override.bucket)] = Decimal(
                        str(override.override_rate)
                    )
                else:
                    partner_overrides[override.partner_id.id] = Decimal(str(override.override_rate))
            stats = {key: {"base": Decimal("0"), "provision": Decimal("0"), "count": 0} for key, _label in BUCKETS}
            for item in items:
                bucket = item["bucket"]
                if bucket not in stats:
                    continue
                rate = worksheet._effective_rate(
                    item["partner_id"], bucket, rate_map, bucket_overrides, partner_overrides
                )
                provision = (item["amount_residual"] * rate / Decimal("100")).quantize(
                    CENTAVO, rounding=ROUND_HALF_UP
                )
                stats[bucket]["base"] += item["amount_residual"]
                stats[bucket]["provision"] += provision
                stats[bucket]["count"] += 1
            commands = []
            for key, label in sorted(BUCKETS, key=lambda pair: BUCKET_SEQUENCE.get(pair[0], 0)):
                bucket_stats = stats[key]
                commands.append(
                    (
                        0,
                        0,
                        {
                            "sequence": BUCKET_SEQUENCE.get(key, 0) + 10,
                            "bucket": key,
                            "bucket_label": label,
                            "item_count": bucket_stats["count"],
                            "base_amount": float(quantize(bucket_stats["base"])),
                            "rate": float(rate_map.get(key, Decimal("0"))),
                            "provision_amount": float(quantize(bucket_stats["provision"])),
                        },
                    )
                )
            worksheet.write({"line_ids": commands})
        return True
