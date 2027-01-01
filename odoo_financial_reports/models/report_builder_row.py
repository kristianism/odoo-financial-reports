# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Report definition rows and the account resolver with an unassigned set."""

from decimal import Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

ROW_TYPES = [
    ("data", "Data row"),
    ("subtotal", "Subtotal"),
    ("formula", "Formula"),
    ("header", "Header"),
    ("note", "Note"),
]
ARTICULATION_ROLES = [
    ("assets", "Balance sheet assets"),
    ("liabilities", "Balance sheet liabilities"),
    ("equity", "Balance sheet equity"),
    ("cf_closing_cash", "Cash flow closing cash"),
    ("bs_cash", "Balance sheet cash"),
    ("sce_closing", "SCE closing equity"),
    ("bs_equity", "Balance sheet equity closing"),
    ("net_income", "Net income"),
    ("retained_earnings_movement", "Retained earnings movement"),
    ("dividends", "Dividends"),
    ("cf_operating", "Cash flow operating section"),
    ("cf_investing", "Cash flow investing section"),
    ("cf_financing", "Cash flow financing section"),
    ("cf_net_change", "Cash flow net change"),
]
SECTIONS = [
    ("asset", "Assets"),
    ("liability", "Liabilities"),
    ("equity", "Equity"),
    ("income", "Income"),
    ("expense", "Expenses"),
    ("memo", "Memo"),
]




def parse_formula(formula):
    """Tokenise and validate a simple arithmetic formula over row keys; return (tokens, referenced keys)."""
    import re

    token_re = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|[()+\-*/])")
    tokens = []
    position = 0
    text = formula or ""
    while position < len(text):
        match = token_re.match(text, position)
        if not match:
            raise ValidationError("Invalid formula syntax near '{}'.".format(text[position : position + 12]))
        tokens.append(match.group(1))
        position = match.end()
    if not tokens:
        raise ValidationError("Formula is empty.")
    referenced = [token for token in tokens if token[0].isalpha() or token[0] == "_"]
    for index, token in enumerate(tokens):
        if token == "/":
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            valid_literal = bool(following) and following[0].isdigit() and float(following) != 0.0
            if not valid_literal and not (following in ("(", "-") and False):
                raise ValidationError(
                    "Division by a possibly-zero denominator is refused in formula '{}'.".format(formula)
                )
    return tokens, referenced


def evaluate_formula(tokens, lookup):
    position = {"index": 0}

    def peek():
        return tokens[position["index"]] if position["index"] < len(tokens) else None

    def consume():
        token = peek()
        position["index"] += 1
        return token

    def factor():
        token = consume()
        if token is None:
            raise ValidationError("Formula ended unexpectedly.")
        if token == "(":
            value = expression()
            if consume() != ")":
                raise ValidationError("Formula is missing a closing parenthesis.")
            return value
        if token == "-":
            return -factor()
        if token == "+":
            return factor()
        if token[0].isdigit():
            return Decimal(token)
        value = lookup(token)
        return value

    def term():
        value = factor()
        while peek() in ("*", "/"):
            operator = consume()
            right = factor()
            if operator == "*":
                value = value * right
            else:
                if right == 0:
                    raise ValidationError("Division by a possibly-zero denominator is refused.")
                value = value / right
        return value

    def expression():
        value = term()
        while peek() in ("+", "-"):
            operator = consume()
            right = term()
            value = value + right if operator == "+" else value - right
        return value

    result = expression()
    if position["index"] != len(tokens):
        raise ValidationError("Formula has unexpected trailing tokens.")
    return result


class ReportDefinitionRow(models.Model):
    _name = "report.definition.row"
    _description = "Financial report definition row"
    _order = "definition_id, sequence, id"

    definition_id = fields.Many2one("report.definition", required=True, ondelete="cascade", index=True)
    key = fields.Char(required=True, help="Stable row key used by subtotal references.")
    label = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    row_type = fields.Selection(selection=ROW_TYPES, default="data", required=True)
    section = fields.Selection(selection=SECTIONS, default="asset", required=True)
    display_sign = fields.Selection(
        selection=[("normal", "Same as ledger"), ("inverted", "Inverted")],
        default="normal",
        required=True,
    )
    account_ids = fields.Many2many("account.account", string="Accounts")
    account_group_ids = fields.Many2many("account.group", string="Account groups", help="Management subtotals only.")
    account_types = fields.Char(string="Account types", help="Comma separated account.account types, e.g. asset_current,asset_fixed.")
    subtotal_keys = fields.Char(string="Subtotal keys", help="Comma separated declared data row keys.")
    formula = fields.Text(string="Formula", help="Arithmetic formula over declared row keys, for example revenue - expenses.")
    articulation_role = fields.Selection(selection=ARTICULATION_ROLES, string="Articulation role")
    hide_when_zero = fields.Boolean(string="Hide when zero", default=False)
    note = fields.Text(string="Note")
    group_tag = fields.Char(string="Group tag")

    _sql_constraints = [
        ("definition_row_key_uniq", "unique(definition_id, key)", "Row keys are unique within a definition.")
    ]

    @api.constrains("definition_id", "key", "row_type", "subtotal_keys", "formula", "articulation_role", "account_ids", "account_group_ids", "account_types", "section", "display_sign")
    def _check_rows(self):
        definitions = self.mapped("definition_id")
        for definition in definitions:
            rows = definition.row_ids
            data_keys = {row.key for row in rows if row.row_type == "data"}
            for row in rows:
                if row.row_type == "subtotal":
                    keys = [part.strip() for part in (row.subtotal_keys or "").split(",") if part.strip()]
                    if not keys:
                        raise ValidationError("Subtotal row {} must reference declared data row keys; there is no all-rows-above total.".format(row.key))
                    for key in keys:
                        if key not in data_keys:
                            raise ValidationError(
                                "Subtotal row {} references '{}' which is not a declared data row key ({}).".format(
                                    row.key, key, ", ".join(sorted(data_keys)) or "none"
                                )
                            )
                elif row.subtotal_keys:
                    raise ValidationError("Only subtotal rows may declare subtotal keys.")
                if definition.is_statutory and row.account_group_ids:
                    raise ValidationError(
                        "Row {}: account groups are allowed for management subtotals only; statutory rows use account IDs and account types, not code prefixes.".format(row.key)
                    )
            formula_rows = {row.key: row for row in rows if row.row_type == "formula"}
            for row in rows:
                if row.row_type == "formula":
                    if not (row.formula or "").strip():
                        raise ValidationError("Formula row {} must declare a formula.".format(row.key))
                    try:
                        _tokens, referenced = parse_formula(row.formula)
                    except ValidationError as exc:
                        raise ValidationError("Row {}: {}".format(row.key, exc.args[0])) from exc
                    for key in referenced:
                        if key not in {item.key for item in rows}:
                            raise ValidationError(
                                "Row {} formula references undeclared row key '{}'.".format(row.key, key)
                            )
                    if row.key in referenced:
                        raise ValidationError("Row {} formula is circular (references itself).".format(row.key))
                elif row.formula:
                    raise ValidationError("Only formula rows may declare a formula (row {}).".format(row.key))
            visiting = set()
            visited = set()

            def visit(key):
                if key in visited:
                    return
                if key in visiting:
                    raise ValidationError("Row {} formula is circular.".format(key))
                visiting.add(key)
                row = formula_rows.get(key)
                if row:
                    _tokens, referenced = parse_formula(row.formula)
                    for ref in referenced:
                        if ref in formula_rows:
                            visit(ref)
                visiting.remove(key)
                visited.add(key)

            for key in formula_rows:
                visit(key)
            signs = {}
            for row in rows:
                signs.setdefault(row.section, set()).add(row.display_sign)
            for section, values in signs.items():
                if len(values) > 1:
                    raise ValidationError("Display sign is a section-level setting; section '{}' has conflicting signs.".format(section))
            if definition.is_statutory:
                continue
            company = definition.company_id
            accounts = self.env["account.account"].with_company(company).search([("company_ids", "in", company.id)])
            assigned = {}
            for row in rows.filtered(lambda item: item.row_type == "data"):
                ids = set(row.account_ids.ids)
                if row.account_group_ids:
                    ids |= {account.id for account in accounts if account.group_id and account.group_id in row.account_group_ids}
                types = {part.strip() for part in (row.account_types or "").split(",") if part.strip()}
                if types:
                    ids |= {account.id for account in accounts if account.account_type in types}
                for account_id in ids:
                    assigned.setdefault(account_id, []).append(row.key)
            duplicates = {account_id: keys for account_id, keys in assigned.items() if len(keys) > 1}
            if duplicates:
                account = self.env["account.account"].with_company(company).browse(next(iter(duplicates)))
                raise ValidationError(
                    "Account {} {} is assigned to more than one row: {}.".format(
                        account.code or "",
                        account.name or "",
                        ", ".join(sorted({key for keys in duplicates.values() for key in keys})),
                    )
                )


class ReportDefinitionRows(models.Model):
    _inherit = "report.definition"

    row_ids = fields.One2many("report.definition.row", "definition_id", string="Rows")

    def _row_account_ids(self, row, company):
        ids = set(row.account_ids.ids)
        if row.account_group_ids and not self.is_statutory:
            accounts = self.env["account.account"].with_company(company).search(
                [("company_ids", "in", company.id), ("group_id", "in", row.account_group_ids.ids)]
            )
            ids |= set(accounts.ids)
        types = {part.strip() for part in (row.account_types or "").split(",") if part.strip()}
        if types:
            accounts = self.env["account.account"].with_company(company).search(
                [("company_ids", "in", company.id), ("account_type", "in", list(types))]
            )
            ids |= set(accounts.ids)
        return ids

    def resolve_rows(self, company, date_from, date_to, amount_field="closing", posted_only=True):
        """Resolve per-row amounts for a period and report every active unselected account."""
        self.ensure_one()
        if amount_field not in ("opening", "movement", "closing"):
            raise ValidationError("Unsupported amount field '{}'.".format(amount_field))
        options = self.env["report.financial.options"].create(
            {
                "company_id": company.id,
                "date_from": date_from,
                "date_to": date_to,
                "posted_only": posted_only,
            }
        )
        balances = self._get_balance_rows(options)
        by_account = {row["account_id"]: row for row in balances}
        excluded_entries = self.exclusion_ids.filtered(lambda item: item.active)
        excluded_ids = set(excluded_entries.mapped("account_id").ids)
        data_rows = self.row_ids.filtered(lambda row: row.row_type == "data")
        assignment = {}
        for row in data_rows:
            for account_id in self._row_account_ids(row, company):
                if account_id in excluded_ids:
                    continue
                if account_id in assignment and assignment[account_id] != row.key:
                    account = self.env["account.account"].with_company(company).browse(account_id)
                    raise ValidationError(
                        "Account {} {} is assigned to rows {} and {}.".format(
                            account.code or "", account.name or "", assignment[account_id], row.key
                        )
                    )
                assignment[account_id] = row.key
        raw_by_row = {row.key: Decimal("0") for row in data_rows}
        row_by_key = {row.key: row for row in self.row_ids}
        unassigned = []
        excluded_result = []
        excluded_by_account = {entry.account_id.id: entry for entry in excluded_entries}
        for account_id, balance in by_account.items():
            if account_id in excluded_ids:
                if Decimal(str(balance["movement"] or 0)) != 0:
                    exclusion = excluded_by_account.get(account_id)
                    excluded_result.append(
                        {
                            "account_id": account_id,
                            "code": balance["code"],
                            "name": balance["name"],
                            "amount": float(balance[amount_field] or 0),
                            "movement": float(balance["movement"] or 0),
                            "reason": exclusion.reason if exclusion else "",
                        }
                    )
                continue
            row_key = assignment.get(account_id)
            if row_key:
                raw_by_row[row_key] += Decimal(str(balance[amount_field] or 0))
            elif Decimal(str(balance["movement"] or 0)) != 0:
                unassigned.append(
                    {
                        "account_id": account_id,
                        "code": balance["code"],
                        "name": balance["name"],
                        "amount": float(balance[amount_field] or 0),
                        "movement": float(balance["movement"] or 0),
                    }
                )
        unassigned.sort(key=lambda item: (item["code"], item["account_id"]))
        memo = {}
        visiting = set()

        def value_for(key):
            if key in raw_by_row and key in memo:
                return memo[key]
            if key in memo:
                return memo[key]
            row = row_by_key.get(key)
            if not row:
                return Decimal("0")
            if key in visiting:
                raise ValidationError("Row {} formula is circular.".format(key))
            visiting.add(key)
            if row.row_type == "data":
                value = raw_by_row.get(key, Decimal("0"))
            elif row.row_type == "subtotal":
                keys = [part.strip() for part in (row.subtotal_keys or "").split(",") if part.strip()]
                value = sum((value_for(item) for item in keys), Decimal("0"))
            elif row.row_type == "formula":
                tokens, _referenced = parse_formula(row.formula)
                value = evaluate_formula(tokens, value_for)
            else:
                value = Decimal("0")
            visiting.remove(key)
            memo[key] = value
            return value

        resolved = []
        for row in self.row_ids.sorted(key=lambda item: (item.sequence, item.id)):
            raw = value_for(row.key) if row.row_type in ("data", "subtotal", "formula") else Decimal("0")
            sign = Decimal("-1") if row.display_sign == "inverted" else Decimal("1")
            resolved.append(
                {
                    "key": row.key,
                    "label": row.label,
                    "row_type": row.row_type,
                    "section": row.section,
                    "display_sign": row.display_sign,
                    "raw": float(raw),
                    "display": float(raw * sign),
                }
            )
        selected_raw = sum(raw_by_row.values(), Decimal("0"))
        excluded_result.sort(key=lambda item: (item["code"], item["account_id"]))
        return {
            "rows": resolved,
            "unassigned": unassigned,
            "excluded": excluded_result,
            "excluded_total": float(sum((Decimal(str(item["amount"])) for item in excluded_result), Decimal("0"))),
            "selected_raw": float(selected_raw),
            "unassigned_total": float(sum((Decimal(str(item["amount"])) for item in unassigned), Decimal("0"))),
            "amount_field": amount_field,
        }

    def tie_out_raw(self, company, date_from, date_to, amount_field="closing", posted_only=True):
        """Tie-out compares the raw signed balance, never the display sign."""
        result = self.resolve_rows(company, date_from, date_to, amount_field=amount_field, posted_only=posted_only)
        return {
            "selected_raw": result["selected_raw"],
            "unassigned_total": result["unassigned_total"],
            "difference": result["unassigned_total"],
        }
