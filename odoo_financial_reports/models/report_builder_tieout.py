# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Tie-out guard engine and blocking export gate for custom report definitions."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from odoo import fields, models
from odoo.exceptions import UserError, ValidationError

CENTAVO = Decimal("0.01")


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportGateException(models.Model):
    _name = "report.gate.exception"
    _description = "Accepted tie-out gate exception"
    _order = "id desc"

    definition_id = fields.Many2one("report.definition", required=True, ondelete="cascade", index=True)
    guard_code = fields.Char(required=True)
    column_key = fields.Char(required=True)
    account_label = fields.Char()
    amount = fields.Float()
    message = fields.Text(required=True)
    note = fields.Text(string="Acceptance note")
    accepted_by_id = fields.Many2one("res.users", readonly=True)
    accepted_at = fields.Datetime(readonly=True)

    def action_accept(self, note=False):
        for exception in self:
            exception.write(
                {
                    "note": note or exception.note,
                    "accepted_by_id": self.env.user.id,
                    "accepted_at": fields.Datetime.now(),
                }
            )
        return True


class ReportDefinitionTieOut(models.Model):
    _inherit = "report.definition"

    gate_exception_ids = fields.One2many("report.gate.exception", "definition_id", string="Gate exceptions")

    def _formula_guard(self):
        try:
            self.row_ids._check_rows()
            return {"code": "formula_validation", "column": "", "passed": True, "blocking": False, "message": "Row formulas and uniqueness are valid."}
        except ValidationError as exc:
            return {
                "code": "formula_validation",
                "column": "",
                "passed": False,
                "blocking": True,
                "message": exc.args[0] if exc.args else str(exc),
                "account": "",
                "amount": 0.0,
            }

    def _ledger_total(self, company, column, start, end, amount_field, posted_only):
        options = self.env["report.financial.options"].create(
            {
                "company_id": company.id,
                "date_from": start,
                "date_to": end,
                "posted_only": posted_only,
            }
        )
        balances = self.env["report.financial.balance"].get_account_balances(options)
        return sum((Decimal(str(item[amount_field] or 0)) for item in balances), Decimal("0"))

    def run_tie_out(self, company, anchor_date, posted_only=True):
        self.ensure_one()
        matrix = self.resolve_matrix(company, anchor_date, posted_only=posted_only, additive=False)
        guards = [self._formula_guard()]
        data_keys = {row.key for row in self.row_ids if row.row_type == "data"}
        role_keys = {row.key: row.articulation_role for row in self.row_ids if row.articulation_role}
        for entry in matrix["matrix"]:
            col = entry["column"]
            column_key = col["key"]
            if col["no_data"]:
                continue
            values = entry["values"]
            data_total = sum((quantize(values[key]["raw"]) for key in data_keys if key in values), Decimal("0"))
            if col["column_type"] in ("as_of", "opening", "closing"):
                start = date(1900, 1, 1)
                end = date.fromisoformat(col["date_to"])
                amount_field = "closing"
            else:
                start = date.fromisoformat(col["date_from"])
                end = date.fromisoformat(col["date_to"])
                amount_field = "movement"
            ledger_total = self._ledger_total(company, col, start, end, amount_field, posted_only)
            excluded_total = sum(
                (quantize(item["amount"]) for item in (entry.get("excluded") or [])), Decimal("0")
            )
            difference = quantize(ledger_total - data_total - excluded_total)
            if difference != 0:
                unassigned = entry.get("unassigned") or []
                if unassigned:
                    named = max(unassigned, key=lambda item: abs(Decimal(str(item["amount"]))))
                    account_label = "{} {}".format(named["code"], named["name"])
                    amount = Decimal(str(named["amount"]))
                else:
                    account_label = "ledger accounts"
                    amount = difference
                guards.append(
                    {
                        "code": "completeness",
                        "column": column_key,
                        "passed": False,
                        "blocking": True,
                        "message": "Completeness failed for column {}: account {} amount {:.2f}, ledger total minus rows difference {:.2f}.".format(
                            column_key, account_label, amount, difference
                        ),
                        "account": account_label,
                        "amount": float(difference),
                    }
                )
            else:
                guards.append(
                    {
                        "code": "completeness",
                        "column": column_key,
                        "passed": True,
                        "blocking": False,
                        "message": "Column {} ledger total equals rows at 0.00.".format(column_key),
                    }
                )
            unassigned = entry.get("unassigned") or []
            if unassigned:
                blocking = bool(self.is_statutory or self.visibility == "standard")
                labels = "; ".join(
                    "{} {} ({:.2f})".format(item["code"], item["name"], item["amount"]) for item in unassigned
                )
                guards.append(
                    {
                        "code": "unassigned",
                        "column": column_key,
                        "passed": False,
                        "blocking": blocking,
                        "message": "Unassigned accounts in column {}: {}.".format(column_key, labels),
                        "account": labels,
                        "amount": float(sum((Decimal(str(item["amount"])) for item in unassigned), Decimal("0"))),
                    }
                )
            else:
                guards.append(
                    {
                        "code": "unassigned",
                        "column": column_key,
                        "passed": True,
                        "blocking": False,
                        "message": "No unassigned accounts in column {}.".format(column_key),
                    }
                )
            if values:
                role_values = {role: Decimal(str(values[key]["raw"])) for key, role in role_keys.items() if key in values}
                if {"assets", "liabilities", "equity"}.issubset(role_values):
                    difference = quantize(role_values["assets"] + role_values["liabilities"] + role_values["equity"])
                    guards.append(
                        {
                            "code": "articulation_bs",
                            "column": column_key,
                            "passed": difference == 0,
                            "blocking": difference != 0,
                            "message": "BS articulation assets {} = liabilities {} + equity {}, difference {}.".format(
                                role_values["assets"], role_values["liabilities"], role_values["equity"], difference
                            ),
                            "account": "assets/liabilities/equity",
                            "amount": float(difference),
                        }
                    )
                if {"cf_closing_cash", "bs_cash"}.issubset(role_values):
                    difference = quantize(role_values["cf_closing_cash"] - role_values["bs_cash"])
                    guards.append(
                        {
                            "code": "articulation_cf_bs",
                            "column": column_key,
                            "passed": difference == 0,
                            "blocking": difference != 0,
                            "message": "CF closing cash {} versus BS cash {}, difference {}.".format(
                                role_values["cf_closing_cash"], role_values["bs_cash"], difference
                            ),
                            "account": "cash",
                            "amount": float(difference),
                        }
                    )
                if {"sce_closing", "bs_equity"}.issubset(role_values):
                    difference = quantize(role_values["sce_closing"] - role_values["bs_equity"])
                    guards.append(
                        {
                            "code": "articulation_sce_bs",
                            "column": column_key,
                            "passed": difference == 0,
                            "blocking": difference != 0,
                            "message": "SCE closing {} versus BS equity {}, difference {}.".format(
                                role_values["sce_closing"], role_values["bs_equity"], difference
                            ),
                            "account": "equity",
                            "amount": float(difference),
                        }
                    )
                if {"cf_operating", "cf_investing", "cf_financing", "cf_net_change"}.issubset(role_values):
                    difference = quantize(
                        role_values["cf_net_change"]
                        - (
                            role_values["cf_operating"]
                            + role_values["cf_investing"]
                            + role_values["cf_financing"]
                        )
                    )
                    guards.append(
                        {
                            "code": "articulation_cf_reconciliation",
                            "column": column_key,
                            "passed": difference == 0,
                            "blocking": difference != 0,
                            "message": "CF reconciliation net change {} versus operating {} + investing {} + financing {}, difference {}.".format(
                                role_values["cf_net_change"],
                                role_values["cf_operating"],
                                role_values["cf_investing"],
                                role_values["cf_financing"],
                                difference,
                            ),
                            "account": "cash flow sections",
                            "amount": float(difference),
                        }
                    )
                if {"net_income", "retained_earnings_movement", "dividends"}.issubset(role_values):
                    difference = quantize(
                        role_values["net_income"]
                        - (role_values["retained_earnings_movement"] - role_values["dividends"])
                    )
                    guards.append(
                        {
                            "code": "articulation_net_income",
                            "column": column_key,
                            "passed": difference == 0,
                            "blocking": difference != 0,
                            "message": "Net income {} versus retained earnings movement {} minus dividends {}, difference {}.".format(
                                role_values["net_income"],
                                role_values["retained_earnings_movement"],
                                role_values["dividends"],
                                difference,
                            ),
                            "account": "net income",
                            "amount": float(difference),
                        }
                    )
        for guard in guards:
            if guard["passed"] or not guard["blocking"]:
                continue
            accepted = self.env["report.gate.exception"].search(
                [
                    ("definition_id", "=", self.id),
                    ("guard_code", "=", guard["code"]),
                    ("column_key", "=", guard.get("column") or ""),
                    ("accepted_by_id", "!=", False),
                ],
                order="id desc",
                limit=1,
            )
            if accepted:
                guard["accepted_exception_id"] = accepted.id
                guard["accepted_by_id"] = accepted.accepted_by_id.id
        blocking_failures = [g for g in guards if g.get("blocking") and not g.get("passed")]
        unaccepted = [g for g in blocking_failures if not g.get("accepted_exception_id")]
        return {
            "definition": self.id,
            "anchor_date": str(anchor_date),
            "guards": guards,
            "blocking_failures": blocking_failures,
            "unaccepted_failures": unaccepted,
            "passed": not unaccepted,
            "matrix": matrix,
        }

    def assert_gate(self, company, anchor_date, target="preview", posted_only=True):
        self.ensure_one()
        if self.is_statutory:
            # Statutory definitions are read-only but can still be previewed/exported when their rows tie.
            pass
        result = self.run_tie_out(company, anchor_date, posted_only=posted_only)
        if result["unaccepted_failures"]:
            messages = "; ".join(guard["message"] for guard in result["unaccepted_failures"])
            raise UserError("Report gate blocked {} for definition '{}': {}".format(target, self.name, messages))
        return result

    def preview_as_final(self, company, anchor_date):
        return self.assert_gate(company, anchor_date, target="preview-as-final")

    def export_pdf(self, company, anchor_date):
        return self.assert_gate(company, anchor_date, target="PDF export")

    def export_xlsx(self, company, anchor_date):
        return self.assert_gate(company, anchor_date, target="XLSX export")
