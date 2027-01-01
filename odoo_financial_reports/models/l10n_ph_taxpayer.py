# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""PH filing identity: taxpayer profile, TIN/branch rules, BIR name sanitisation and export exceptions."""

import re
import unicodedata
from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import UserError

BIR_ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,-&'()/")
MONTHS = [(str(i), datetime(2000, i, 1).strftime("%B")) for i in range(1, 13)]


def sanitize_bir_name(name):
    """Return (sanitised name, rules applied) for a BIR module/DAT name."""
    original = name or ""
    text = unicodedata.normalize("NFKD", original).encode("ascii", "ignore").decode("ascii")
    upper = text.upper()
    removed = sorted({ch for ch in upper if ch not in BIR_ALLOWED and not ch.isspace()})
    cleaned = "".join(ch if (ch in BIR_ALLOWED or ch.isspace()) else " " for ch in upper)
    collapsed = " ".join(cleaned.split())
    rules = []
    if upper != original:
        rules.append("Converted to uppercase and non-ASCII accents transliterated")
    if removed:
        rules.append("Removed BIR-rejected characters: " + " ".join(removed))
    if collapsed != upper.strip():
        rules.append("Collapsed whitespace and trimmed")
    if not rules:
        rules.append("No change")
    return collapsed, "; ".join(rules)


class L10nPhTaxpayerProfile(models.Model):
    _name = "l10n_ph.taxpayer.profile"
    _description = "PH taxpayer filing profile"
    _rec_name = "registered_name"

    company_id = fields.Many2one("res.company", required=True, ondelete="cascade", index=True)
    tin = fields.Char(string="TIN (9 digits)", help="Nine digit taxpayer identification number.")
    branch_code = fields.Char(string="Branch code", default="000", help="Three digit branch code; 000 for head office.")
    branch_type = fields.Selection(
        selection=[("head_office", "Head office"), ("branch", "Branch office")],
        default="head_office",
        required=True,
        string="Branch type",
    )
    rdo_code = fields.Char(string="RDO code")
    registered_name = fields.Char(string="Registered name")
    registered_address = fields.Text(string="Registered address")
    taxpayer_type = fields.Selection(
        selection=[
            ("individual", "Individual"),
            ("sole_proprietor", "Sole proprietor"),
            ("corporation", "Corporation"),
            ("partnership", "Partnership"),
            ("cooperative", "Cooperative"),
            ("other", "Other"),
        ],
        string="Taxpayer type",
    )
    vat_status = fields.Selection(
        selection=[("vat", "VAT registered"), ("percentage", "Percentage tax"), ("non_vat", "Non-VAT")],
        string="VAT status",
    )
    registration_date = fields.Date(string="Registration date")
    fiscal_year_end_month = fields.Selection(
        selection=MONTHS, string="Fiscal year end month", default=lambda self: (self.env.company.fiscalyear_last_month or "12")
    )
    fiscal_year_end_day = fields.Integer(
        string="Fiscal year end day", default=lambda self: self.env.company.fiscalyear_last_day or 31
    )
    l10n_ph_name_for_bir = fields.Char(compute="_compute_bir_name", store=False, string="Name for BIR")
    l10n_ph_name_rules = fields.Char(compute="_compute_bir_name", store=False, string="Name rules")

    @api.depends("registered_name")
    def _compute_bir_name(self):
        for profile in self:
            sanitised, rules = sanitize_bir_name(profile.registered_name)
            profile.l10n_ph_name_for_bir = sanitised
            profile.l10n_ph_name_rules = rules

    @api.constrains("company_id")
    def _check_company_unique(self):
        for profile in self:
            if self.search_count([("company_id", "=", profile.company_id.id), ("id", "!=", profile.id)]) > 0:
                raise UserError("Each company has one taxpayer profile.")

    def missing_fields(self):
        self.ensure_one()
        labels = {
            "tin": "TIN",
            "branch_code": "branch code",
            "rdo_code": "RDO code",
            "registered_name": "registered name",
            "registered_address": "registered address",
            "taxpayer_type": "taxpayer type",
            "fiscal_year_end_month": "fiscal year end month",
            "fiscal_year_end_day": "fiscal year end day",
        }
        return [label for field_name, label in labels.items() if not self[field_name]]

    def validation_errors(self):
        self.ensure_one()
        errors = []
        tin = (self.tin or "").strip()
        branch = (self.branch_code or "").strip()
        if not re.fullmatch(r"\d{9}", tin) or not re.fullmatch(r"\d{3}", branch):
            errors.append("TIN-001: TIN must be 9 digits and the branch code 3 digits.")
        if branch != "000" and (self.taxpayer_type == "individual" or self.branch_type == "head_office"):
            errors.append("TIN-002: branch code 000 is required for individuals and head office.")
        return errors

    @api.model
    def _get_company_profile(self, company):
        return self.search([("company_id", "=", company.id)], limit=1)

    @api.model
    def assert_export_ready(self, company):
        """Block a filing export until the company has a complete, valid taxpayer profile."""
        profile = self._get_company_profile(company)
        if not profile:
            raise UserError(
                "Filing export blocked: taxpayer profile is missing for {}. Configure TIN, branch code, RDO code, "
                "registered name and address, taxpayer type and fiscal year end.".format(company.display_name)
            )
        missing = profile.missing_fields()
        if missing:
            raise UserError(
                "Filing export blocked: taxpayer profile for {} is missing {}.".format(company.display_name, ", ".join(missing))
            )
        errors = profile.validation_errors()
        if errors:
            raise UserError("Filing export blocked: {}".format(" ".join(errors)))
        return profile


class L10nPhExportException(models.Model):
    _name = "l10n_ph.export.exception"
    _description = "PH filing export exception"
    _order = "id desc"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    severity = fields.Selection(
        selection=[("blocking", "Blocking"), ("warning", "Warning"), ("information", "Information")],
        required=True,
        default="warning",
    )
    rule_code = fields.Char(required=True, string="Rule")
    filing_type = fields.Char(string="Filing type", help="Filing this exception belongs to, when known.")
    partner_id = fields.Many2one("res.partner", string="Partner")
    move_id = fields.Many2one("account.move", string="Document")
    document_name = fields.Char(string="Document")
    message = fields.Text(required=True)
    state = fields.Selection(
        selection=[("open", "Open"), ("resolved", "Resolved"), ("accepted", "Accepted")],
        default="open",
        required=True,
        string="State",
    )
    resolution_note = fields.Text(string="Resolution note")
    resolved_by_id = fields.Many2one("res.users", string="Resolved by", readonly=True)
    resolved_at = fields.Datetime(string="Resolved at", readonly=True)
    acceptance_note = fields.Text(string="Acceptance note")
    accepted_by_id = fields.Many2one("res.users", string="Accepted by", readonly=True)
    accepted_at = fields.Datetime(string="Accepted at", readonly=True)

    def action_open_documents(self):
        """Drill through to the source documents that caused this exception."""
        moves = self.mapped("move_id")
        if not moves and self.mapped("partner_id"):
            moves = self.env["account.move"].search(
                [("partner_id", "in", self.mapped("partner_id").ids), ("company_id", "=", self.company_id.id)]
            )
        return {
            "type": "ir.actions.act_window",
            "name": "Exception documents",
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", moves.ids)],
        }

    def action_resolve(self, note=False):
        for exception in self:
            exception.write(
                {
                    "state": "resolved",
                    "resolution_note": note or exception.resolution_note,
                    "resolved_by_id": self.env.user.id,
                    "resolved_at": fields.Datetime.now(),
                }
            )

    def action_accept(self, note=False):
        for exception in self:
            exception.write(
                {
                    "state": "accepted",
                    "acceptance_note": note or exception.acceptance_note,
                    "accepted_by_id": self.env.user.id,
                    "accepted_at": fields.Datetime.now(),
                }
            )

    @api.model
    def build_for_partners(self, company, partners, for_dat=False):
        """Evaluate TIN, branch, duplicate TIN and BIR name rules for a set of partners."""
        created = self.browse()
        seen = {}
        for partner in partners:
            tin_error = partner.l10n_ph_tin_format_error
            if tin_error:
                rule = "TIN-002" if tin_error.startswith("TIN-002") else "TIN-001"
                created |= self.create(
                    {
                        "company_id": company.id,
                        "severity": "blocking",
                        "rule_code": rule,
                        "partner_id": partner.id,
                        "message": "{}: {}".format(partner.display_name, tin_error),
                    }
                )
            original = partner.name or ""
            sanitised = partner.l10n_ph_name_for_bir or ""
            if sanitised != original:
                created |= self.create(
                    {
                        "company_id": company.id,
                        "severity": "blocking" if for_dat else "warning",
                        "rule_code": "NAME-001",
                        "partner_id": partner.id,
                        "message": "Name '{}' sanitised for BIR as '{}' ({}).".format(
                            original, sanitised, partner.l10n_ph_name_rules or ""
                        ),
                    }
                )
            key = partner._l10n_ph_tin_digits()
            if len(key) >= 9:
                name_key = " ".join(sanitised.upper().split())
                if key in seen and seen[key][1] != name_key:
                    created |= self.create(
                        {
                            "company_id": company.id,
                            "severity": "blocking",
                            "rule_code": "TIN-003",
                            "partner_id": partner.id,
                            "message": "Duplicate TIN {} with a different registered name ('{}' versus '{}').".format(
                                key[:9], original, seen[key][0]
                            ),
                        }
                    )
                else:
                    seen.setdefault(key, (original, name_key))
        return created


class ResPartner(models.Model):
    _inherit = "res.partner"

    l10n_ph_branch_type = fields.Selection(
        selection=[("head_office", "Head office"), ("branch", "Branch office")],
        default="head_office",
        string="PH branch type",
    )
    l10n_ph_tin_valid = fields.Boolean(compute="_compute_l10n_ph_tin", store=False, string="TIN valid")
    l10n_ph_tin_format_error = fields.Char(compute="_compute_l10n_ph_tin", store=False, string="TIN error")
    l10n_ph_name_for_bir = fields.Char(compute="_compute_l10n_ph_name_for_bir", store=False, string="Name for BIR")
    l10n_ph_name_rules = fields.Char(compute="_compute_l10n_ph_name_for_bir", store=False, string="Name rules")

    def _l10n_ph_tin_parts(self):
        self.ensure_one()
        digits = re.sub(r"\D", "", self.vat or "")
        if len(digits) == 12:
            return digits[:9], digits[9:12]
        branch = re.sub(r"\D", "", getattr(self, "branch_code", "") or "")
        return digits, branch or "000"

    def _l10n_ph_tin_digits(self):
        tin, branch = self._l10n_ph_tin_parts()
        return tin + branch if len(tin) == 9 and len(branch) == 3 else tin

    @api.depends("vat", "branch_code", "is_company", "l10n_ph_branch_type")
    def _compute_l10n_ph_tin(self):
        for partner in self:
            tin, branch = partner._l10n_ph_tin_parts()
            if not re.fullmatch(r"\d{9}", tin) or not re.fullmatch(r"\d{3}", branch):
                partner.l10n_ph_tin_valid = False
                partner.l10n_ph_tin_format_error = "TIN-001: TIN must be 9 digits plus a 3-digit branch code."
                continue
            if branch != "000" and (
                (not partner.is_company) or partner.l10n_ph_branch_type == "head_office"
            ):
                partner.l10n_ph_tin_valid = False
                partner.l10n_ph_tin_format_error = "TIN-002: branch code 000 is required for individuals and head office."
                continue
            partner.l10n_ph_tin_valid = True
            partner.l10n_ph_tin_format_error = False

    @api.depends("name")
    def _compute_l10n_ph_name_for_bir(self):
        for partner in self:
            sanitised, rules = sanitize_bir_name(partner.name)
            partner.l10n_ph_name_for_bir = sanitised
            partner.l10n_ph_name_rules = rules
