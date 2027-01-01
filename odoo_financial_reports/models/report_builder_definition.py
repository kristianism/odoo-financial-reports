# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Versioned custom report definitions with immutable version history and roles."""

import hashlib
import json

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

CONTENT_FIELDS = ("name", "description", "definition_json", "visibility", "shared_group_id", "is_statutory")


def canonical_content(values):
    payload = {}
    for key in CONTENT_FIELDS:
        value = values.get(key)
        if isinstance(value, models.BaseModel):
            value = value.id
        payload[key] = value if value not in (None, False) else False
    return json.dumps(payload, sort_keys=True, default=str)


class ReportDefinitionVersion(models.Model):
    _name = "report.definition.version"
    _description = "Immutable report definition version"
    _order = "definition_id, version_number desc, id desc"

    definition_id = fields.Many2one("report.definition", required=True, ondelete="cascade", index=True)
    version_number = fields.Integer(required=True)
    author_id = fields.Many2one("res.users", required=True, readonly=True)
    created_at = fields.Datetime(required=True, readonly=True)
    parent_version_id = fields.Many2one("report.definition.version", readonly=True, string="Parent version")
    content_hash = fields.Char(required=True, readonly=True, string="Hash")
    field_diff = fields.Text(readonly=True, string="Field diff")
    snapshot_json = fields.Text(readonly=True, string="Snapshot")

    _sql_constraints = [
        (
            "definition_version_uniq",
            "unique(definition_id, version_number)",
            "Version numbers are unique per definition.",
        )
    ]

    def write(self, values):
        raise UserError("Report definition versions are immutable; save a new version instead.")

    def unlink(self):
        raise UserError("Report definition versions are immutable and cannot be deleted.")


class ReportDefinition(models.Model):
    _name = "report.definition"
    _description = "Financial report definition"
    _order = "company_id, name, id"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    name = fields.Char(required=True)
    description = fields.Text()
    definition_json = fields.Text(default="{}", string="Definition data")
    owner_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user)
    visibility = fields.Selection(
        selection=[("private", "Private"), ("shared", "Shared"), ("standard", "Standard")],
        default="private",
        required=True,
    )
    shared_group_id = fields.Many2one("res.groups", string="Shared group", help="Named group within the company.")
    is_statutory = fields.Boolean(string="Statutory", default=False)
    statement_code = fields.Char(string="Statement code", help="Statutory statement code; never reused by a custom clone.")
    file_basename = fields.Char(string="File name base")
    source_statutory_id = fields.Many2one("report.definition", readonly=True, string="Source statutory definition")
    custom_marker = fields.Char(compute="_compute_header_banner", store=False, string="Marker")
    header_banner = fields.Text(compute="_compute_header_banner", store=False, string="Header banner")
    is_used_for_export = fields.Boolean(string="Used for export", default=False)
    current_version = fields.Integer(default=1, readonly=True)
    content_hash = fields.Char(readonly=True, string="Content hash")
    active = fields.Boolean(default=True)
    version_ids = fields.One2many("report.definition.version", "definition_id", string="Versions", readonly=True)

    @api.depends("is_statutory", "name")
    def _compute_header_banner(self):
        for record in self:
            if record.is_statutory:
                record.custom_marker = ""
                record.header_banner = "Statutory statement - locked; changing it requires a module version."
            else:
                record.custom_marker = "CUSTOM"
                record.header_banner = "Management report - CUSTOM. Not the statutory statements."
    @api.constrains("is_statutory", "statement_code")
    def _check_statutory_statement_code(self):
        for record in self:
            if not record.is_statutory and record.statement_code:
                raise ValidationError("A custom definition or clone cannot reuse a statutory statement code.")
            if record.is_statutory and record.statement_code and record.file_basename and not record.file_basename.startswith("custom_"):
                pass
    @api.constrains("visibility", "shared_group_id")
    def _check_shared_group(self):
        for record in self:
            if record.visibility == "shared" and not record.shared_group_id:
                raise ValidationError("Shared visibility requires one named group within the company.")
            if record.visibility != "shared" and record.shared_group_id:
                raise ValidationError("A shared group is only allowed when visibility is Shared.")

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records:
            snapshot = canonical_content(
                {
                    "name": record.name,
                    "description": record.description,
                    "definition_json": record.definition_json,
                    "visibility": record.visibility,
                    "shared_group_id": record.shared_group_id.id if record.shared_group_id else False,
                    "is_statutory": record.is_statutory,
                }
            )
            content_hash = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
            version = self.env["report.definition.version"].create(
                {
                    "definition_id": record.id,
                    "version_number": 1,
                    "author_id": self.env.user.id,
                    "created_at": fields.Datetime.now(),
                    "parent_version_id": False,
                    "content_hash": content_hash,
                    "field_diff": json.dumps({"initial": True}, sort_keys=True),
                    "snapshot_json": snapshot,
                }
            )
            super(ReportDefinition, record).write(
                {"current_version": 1, "content_hash": content_hash, "version_ids": [(4, version.id)]}
            )
        return records

    def write(self, values):
        if not values:
            return True
        for record in self:
            if record.is_statutory and not self.env.context.get("install_mode") and not set(values).issubset({"active"}):
                raise UserError(
                    "Statutory definitions are read-only. Clone this definition to create an editable custom copy."
                )
            content_keys = set(values) & set(CONTENT_FIELDS)
            if not content_keys:
                continue
            old_values = {key: record[key] for key in CONTENT_FIELDS}
            new_values = dict(old_values)
            for key in content_keys:
                value = values.get(key)
                if isinstance(value, models.BaseModel):
                    value = value.id
                new_values[key] = value
            old_snapshot = canonical_content(old_values)
            new_snapshot = canonical_content(new_values)
            if old_snapshot == new_snapshot:
                continue
            new_hash = hashlib.sha256(new_snapshot.encode("utf-8")).hexdigest()
            diff = {}
            for key in CONTENT_FIELDS:
                old_val = old_values.get(key)
                new_val = new_values.get(key)
                if isinstance(old_val, models.BaseModel):
                    old_val = old_val.id
                if old_val != new_val:
                    diff[key] = {"old": old_val, "new": new_val}
            previous = record.version_ids.sorted(key=lambda version: (version.version_number, version.id))[-1:]
            new_number = (record.current_version or 0) + 1
            version = self.env["report.definition.version"].create(
                {
                    "definition_id": record.id,
                    "version_number": new_number,
                    "author_id": self.env.user.id,
                    "created_at": fields.Datetime.now(),
                    "parent_version_id": previous.id if previous else False,
                    "content_hash": new_hash,
                    "field_diff": json.dumps(diff, sort_keys=True, default=str),
                    "snapshot_json": new_snapshot,
                }
            )
            values = dict(values)
            values["current_version"] = new_number
            values["content_hash"] = new_hash
            result = super(ReportDefinition, record).write(values)
            record.version_ids = [(4, version.id)]
            return result
        return super().write(values)

    def action_archive(self):
        self.write({"active": False})
        return True

    def unlink(self):
        for record in self:
            if record.is_used_for_export:
                raise UserError("Archive replaces delete once a definition is referenced by an export.")
        return super().unlink()

    def action_clone_custom(self):
        self.ensure_one()
        copy = self.env["report.definition"].create(
            {
                "company_id": self.company_id.id,
                "name": "{} (custom)".format(self.name),
                "description": self.description,
                "definition_json": self.definition_json,
                "owner_id": self.env.user.id,
                "visibility": "private",
                "shared_group_id": False,
                "is_statutory": False,
                "statement_code": False,
                "source_statutory_id": self.id if self.is_statutory else (self.source_statutory_id.id or False),
                "is_used_for_export": False,
            }
        )
        for row in self.row_ids.sorted(key=lambda item: (item.sequence, item.id)):
            self.env["report.definition.row"].create(
                {
                    "definition_id": copy.id,
                    "key": row.key,
                    "label": row.label,
                    "sequence": row.sequence,
                    "row_type": row.row_type,
                    "section": row.section,
                    "display_sign": row.display_sign,
                    "account_ids": [(6, 0, row.account_ids.ids)],
                    "account_group_ids": [(6, 0, row.account_group_ids.ids)],
                    "account_types": row.account_types,
                    "subtotal_keys": row.subtotal_keys,
                    "formula": row.formula,
                    "articulation_role": row.articulation_role,
                }
            )
        for column in self.column_ids.sorted(key=lambda item: (item.sequence, item.id)):
            self.env["report.definition.column"].create(
                {
                    "definition_id": copy.id,
                    "key": column.key,
                    "label": column.label,
                    "sequence": column.sequence,
                    "column_type": column.column_type,
                    "date_mode": column.date_mode,
                    "date_from": column.date_from,
                    "date_to": column.date_to,
                    "shift_years": column.shift_years,
                }
            )
        base = self.file_basename or self.statement_code or "report"
        copy.write({"file_basename": "custom_{}_{}".format(base, copy.id)})
        return {
            "type": "ir.actions.act_window",
            "name": "Custom report definition",
            "res_model": "report.definition",
            "res_id": copy.id,
            "view_mode": "form",
            "target": "current",
        }

    def compare_with_statutory(self, company=None, anchor_date=None):
        self.ensure_one()
        statutory = self.source_statutory_id
        if not statutory:
            raise UserError("This definition has no statutory source to compare with.")
        differences = []
        clone_rows = {row.key: row for row in self.row_ids}
        statutory_rows = {row.key: row for row in statutory.row_ids}
        fields_to_compare = (
            "label",
            "row_type",
            "section",
            "display_sign",
            "account_types",
            "subtotal_keys",
            "formula",
            "articulation_role",
        )
        for key in sorted(set(clone_rows) | set(statutory_rows)):
            clone_row = clone_rows.get(key)
            stat_row = statutory_rows.get(key)
            if not stat_row:
                differences.append({"key": key, "kind": "added_in_clone", "field": "row"})
                continue
            if not clone_row:
                differences.append({"key": key, "kind": "missing_in_clone", "field": "row"})
                continue
            for field_name in fields_to_compare:
                if clone_row[field_name] != stat_row[field_name]:
                    differences.append(
                        {
                            "key": key,
                            "kind": "changed",
                            "field": field_name,
                            "statutory": stat_row[field_name],
                            "clone": clone_row[field_name],
                        }
                    )
            if clone_row.account_ids.ids != stat_row.account_ids.ids:
                differences.append(
                    {
                        "key": key,
                        "kind": "changed",
                        "field": "account_ids",
                        "statutory": sorted(stat_row.account_ids.ids),
                        "clone": sorted(clone_row.account_ids.ids),
                    }
                )
            if clone_row.account_group_ids.ids != stat_row.account_group_ids.ids:
                differences.append(
                    {
                        "key": key,
                        "kind": "changed",
                        "field": "account_group_ids",
                        "statutory": sorted(stat_row.account_group_ids.ids),
                        "clone": sorted(clone_row.account_group_ids.ids),
                    }
                )
        amount_differences = []
        anchor = anchor_date or fields.Date.today()
        stat_matrix = statutory.resolve_matrix(company or self.company_id, anchor)
        clone_matrix = self.resolve_matrix(company or self.company_id, anchor)
        stat_cols = {entry["column"]["key"]: entry for entry in stat_matrix["matrix"]}
        clone_cols = {entry["column"]["key"]: entry for entry in clone_matrix["matrix"]}
        for column_key in sorted(set(stat_cols) & set(clone_cols)):
            stat_values = stat_cols[column_key].get("values") or {}
            clone_values = clone_cols[column_key].get("values") or {}
            for key in sorted(set(stat_values) | set(clone_values)):
                stat_raw = (stat_values.get(key) or {}).get("raw")
                clone_raw = (clone_values.get(key) or {}).get("raw")
                if stat_raw != clone_raw:
                    amount_differences.append(
                        {
                            "key": key,
                            "column": column_key,
                            "statutory": stat_raw,
                            "clone": clone_raw,
                            "delta": None if stat_raw is None or clone_raw is None else clone_raw - stat_raw,
                        }
                    )
        return {
            "statutory_id": statutory.id,
            "clone_id": self.id,
            "line_differences": differences,
            "amount_differences": amount_differences,
            "summary": "{} line differences and {} amount differences against statutory definition '{}'.".format(
                len(differences), len(amount_differences), statutory.name
            ),
        }

    def action_compare_statutory(self):
        self.ensure_one()
        result = self.compare_with_statutory(company=self.company_id)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"message": result["summary"], "type": "info", "sticky": False},
        }

    @api.model
    def _role_of(self, user):
        if user.has_group("odoo_financial_reports.group_report_administrator"):
            return "administrator"
        if user.has_group("odoo_financial_reports.group_report_editor"):
            return "editor"
        if user.has_group("odoo_financial_reports.group_report_viewer"):
            return "viewer"
        return None

    def _in_company(self, user):
        self.ensure_one()
        return user.company_id.id == self.company_id.id or self.company_id in user.company_ids

    def _visible_to(self, user):
        self.ensure_one()
        if not self._in_company(user):
            return False
        if self.owner_id == user:
            return True
        if self.visibility == "standard":
            return True
        if self.visibility == "shared":
            return bool(self.shared_group_id and self.shared_group_id in user.group_ids)
        return False

    def can_edit(self, user):
        self.ensure_one()
        if self.is_statutory or not self._in_company(user):
            return False
        role = self._role_of(user)
        return role in ("administrator", "editor") and self._visible_to(user)

    def can_run(self, user):
        self.ensure_one()
        if not self._visible_to(user):
            return False
        return self._role_of(user) in ("administrator", "editor", "viewer")
