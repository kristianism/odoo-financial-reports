# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""GRNI, missing-document register and the cut-off exception list.

The wizard lists purchase order lines with received quantity above invoiced quantity (goods received not
invoiced), repeats them in a missing-document register with the delivery date and age, and lists vendor
bills whose invoice date, posting date and linked delivery date disagree. The GRNI listing total must
equal the interim receiving account balance (credit presented positive), or be cleared to zero by a
named accrual entry in the period. Every exception row must be explained or reclassified before the
open exception count reaches zero. The wizard posts nothing.
"""

from decimal import ROUND_HALF_UP, Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

CENTAVO = Decimal("0.01")
EPSILON = 1e-6


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


class ReportGrniLine(models.TransientModel):
    _name = "report.grni.line"
    _description = "GRNI line"
    _order = "order_name, id"

    wizard_id = fields.Many2one("report.cutoff.wizard", required=True, ondelete="cascade", index=True)
    purchase_line_id = fields.Many2one("purchase.order.line", string="Purchase line")
    order_name = fields.Char(string="Purchase order")
    partner_name = fields.Char(string="Vendor")
    product_name = fields.Char(string="Product")
    received_qty = fields.Float(string="Received qty", digits=(16, 4))
    invoiced_qty = fields.Float(string="Invoiced qty", digits=(16, 4))
    uninvoiced_qty = fields.Float(string="Uninvoiced qty", digits=(16, 4))
    price_unit = fields.Float(string="Unit price", digits=(16, 4))
    amount = fields.Monetary(currency_field="currency_id", string="GRNI amount")
    receipt_date = fields.Date(string="Delivery date")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportMissingDocumentLine(models.TransientModel):
    _name = "report.missing.document.line"
    _description = "Missing document line"
    _order = "age_days desc, id"

    wizard_id = fields.Many2one("report.cutoff.wizard", required=True, ondelete="cascade", index=True)
    purchase_line_id = fields.Many2one("purchase.order.line", string="Purchase line")
    order_name = fields.Char(string="Purchase order")
    partner_name = fields.Char(string="Vendor")
    product_name = fields.Char(string="Product")
    received_qty = fields.Float(string="Received qty", digits=(16, 4))
    invoiced_qty = fields.Float(string="Invoiced qty", digits=(16, 4))
    uninvoiced_qty = fields.Float(string="Uninvoiced qty", digits=(16, 4))
    receipt_date = fields.Date(string="Delivery date")
    age_days = fields.Integer(string="Age (days)")
    amount = fields.Monetary(currency_field="currency_id", string="Amount")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )


class ReportCutoffExceptionLine(models.TransientModel):
    _name = "report.cutoff.exception.line"
    _description = "Cut-off exception line"
    _order = "posting_date desc, id"

    wizard_id = fields.Many2one("report.cutoff.wizard", required=True, ondelete="cascade", index=True)
    move_id = fields.Many2one("account.move", string="Vendor bill")
    bill_name = fields.Char(string="Bill")
    partner_name = fields.Char(string="Vendor")
    order_name = fields.Char(string="Purchase order")
    product_name = fields.Char(string="Product")
    invoice_date = fields.Date(string="Invoice date")
    posting_date = fields.Date(string="Posting date")
    delivery_date = fields.Date(string="Delivery date")
    reason = fields.Char(string="Exception")
    amount = fields.Monetary(currency_field="currency_id", string="Amount")
    state = fields.Selection(
        selection=[("open", "Open"), ("explained", "Explained"), ("reclassified", "Reclassified")],
        default="open",
        required=True,
        string="State",
    )
    explanation = fields.Text(string="Explanation")
    reclassification_account_id = fields.Many2one("account.account", string="Reclassified to")
    currency_id = fields.Many2one(
        "res.currency", related="wizard_id.currency_id", readonly=True, string="Currency"
    )

    @api.constrains("state", "explanation", "reclassification_account_id")
    def _check_resolution(self):
        for row in self:
            if row.state != "open" and not (row.explanation and row.explanation.strip()):
                raise ValidationError("An exception must be explained before it leaves the open state.")
            if row.state == "reclassified" and not row.reclassification_account_id:
                raise ValidationError("A reclassified exception must name the reclassification account.")


class ReportCutoffWizard(models.TransientModel):
    _name = "report.cutoff.wizard"
    _inherit = ["report.financial.options.mixin"]
    _description = "GRNI and cut-off exception list"

    interim_account_id = fields.Many2one(
        "account.account", required=True, string="Interim receiving account (GRNI)"
    )
    grni_line_ids = fields.One2many("report.grni.line", "wizard_id", string="GRNI listing")
    missing_line_ids = fields.One2many(
        "report.missing.document.line", "wizard_id", string="Missing documents"
    )
    exception_line_ids = fields.One2many(
        "report.cutoff.exception.line", "wizard_id", string="Cut-off exceptions"
    )
    grni_total = fields.Monetary(
        currency_field="currency_id", compute="_compute_grni_tie", store=False, string="GRNI listing total"
    )
    interim_gl_balance = fields.Monetary(
        currency_field="currency_id", compute="_compute_grni_tie", store=False, string="Interim account balance"
    )
    tie_difference = fields.Monetary(
        currency_field="currency_id", compute="_compute_grni_tie", store=False
    )
    accrual_entry_id = fields.Many2one(
        "account.move", compute="_compute_grni_tie", store=False, string="Accrual entry"
    )
    accrual_entry_name = fields.Char(compute="_compute_grni_tie", store=False, string="Accrual entry name")
    tie_state = fields.Selection(
        selection=[("pass", "Pass"), ("fail", "Fail")],
        compute="_compute_grni_tie",
        store=False,
        string="GRNI tie",
    )
    exception_count = fields.Integer(compute="_compute_exception_counts", store=False)
    open_exception_count = fields.Integer(compute="_compute_exception_counts", store=False)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from > wizard.date_to:
                raise ValidationError("The period start must not be later than the period end.")

    @staticmethod
    def _as_date(value):
        if value and hasattr(value, "date") and callable(value.date):
            return value.date()
        return value or False

    def _delivery_date(self, line):
        """Delivery date of a purchase line: latest done stock receipt when available, else the scheduled date."""
        self.ensure_one()
        if "stock.picking" in self.env:
            pickings = self.env["stock.picking"].search(
                [
                    ("company_id", "=", self.company_id.id),
                    ("purchase_id", "=", line.order_id.id),
                    ("state", "=", "done"),
                ],
                order="date_done desc, id desc",
                limit=1,
            )
            if pickings and pickings.date_done:
                return self._as_date(pickings.date_done)
        if getattr(line, "date_planned", False):
            return self._as_date(line.date_planned)
        return False

    def action_generate(self):
        """Build the GRNI listing, missing documents and cut-off exceptions; no ledger write."""
        for wizard in self:
            wizard.grni_line_ids.unlink()
            wizard.missing_line_ids.unlink()
            wizard.exception_line_ids.unlink()
            purchase_lines = self.env["purchase.order.line"].search(
                [
                    ("company_id", "=", wizard.company_id.id),
                    ("order_id.state", "in", ("purchase", "done")),
                ],
                order="order_id, id",
            )
            grni_commands = []
            missing_commands = []
            for line in purchase_lines:
                received = line.qty_received or 0.0
                invoiced = line.qty_invoiced or 0.0
                uninvoiced = received - invoiced
                if uninvoiced <= EPSILON:
                    continue
                order = line.order_id
                delivery = wizard._delivery_date(line) or wizard._as_date(order.date_order)
                amount = Decimal(str(uninvoiced)) * Decimal(str(line.price_unit))
                amount_q = quantize(amount)
                product_name = line.product_id.display_name or line.name or ""
                grni_commands.append(
                    (
                        0,
                        0,
                        {
                            "purchase_line_id": line.id,
                            "order_name": order.name or "",
                            "partner_name": order.partner_id.display_name or "",
                            "product_name": product_name,
                            "received_qty": received,
                            "invoiced_qty": invoiced,
                            "uninvoiced_qty": uninvoiced,
                            "price_unit": line.price_unit,
                            "amount": float(amount_q),
                            "receipt_date": delivery,
                        },
                    )
                )
                missing_commands.append(
                    (
                        0,
                        0,
                        {
                            "purchase_line_id": line.id,
                            "order_name": order.name or "",
                            "partner_name": order.partner_id.display_name or "",
                            "product_name": product_name,
                            "received_qty": received,
                            "invoiced_qty": invoiced,
                            "uninvoiced_qty": uninvoiced,
                            "receipt_date": delivery,
                            "age_days": (wizard.date_to - delivery).days if delivery else 0,
                            "amount": float(amount_q),
                        },
                    )
                )
            wizard.write({"grni_line_ids": grni_commands, "missing_line_ids": missing_commands})
            bills = self.env["account.move"].search(
                [
                    ("company_id", "=", wizard.company_id.id),
                    ("move_type", "=", "in_invoice"),
                    ("state", "=", "posted"),
                ],
                order="date desc, id desc",
            )
            exception_commands = []
            for bill in bills:
                posting_date = bill.date
                invoice_date = bill.invoice_date or bill.date
                in_period = (
                    wizard.date_from <= posting_date <= wizard.date_to
                    or (invoice_date and wizard.date_from <= invoice_date <= wizard.date_to)
                )
                if not in_period:
                    continue
                linked_lines = bill.invoice_line_ids.filtered(lambda line: line.purchase_line_id)
                delivery_date = False
                for line in linked_lines:
                    delivery_date = wizard._delivery_date(line.purchase_line_id) or delivery_date
                    if delivery_date:
                        break
                reasons = []
                if invoice_date and invoice_date != posting_date:
                    reasons.append(f"Invoice date {invoice_date} differs from posting date {posting_date}")
                if delivery_date and delivery_date > posting_date:
                    reasons.append(f"Delivery date {delivery_date} is after posting date {posting_date}")
                if not reasons:
                    continue
                order_name = ""
                product_name = ""
                if linked_lines:
                    order_name = linked_lines[0].purchase_line_id.order_id.name or ""
                    product_name = linked_lines[0].purchase_line_id.product_id.display_name or ""
                exception_commands.append(
                    (
                        0,
                        0,
                        {
                            "move_id": bill.id,
                            "bill_name": bill.name or "",
                            "partner_name": bill.partner_id.display_name or "",
                            "order_name": order_name,
                            "product_name": product_name,
                            "invoice_date": invoice_date,
                            "posting_date": posting_date,
                            "delivery_date": delivery_date or False,
                            "reason": "; ".join(reasons),
                            "amount": float(quantize(bill.amount_total)),
                            "state": "open",
                        },
                    )
                )
            wizard.write({"exception_line_ids": exception_commands})
        return True

    def _interim_balance(self):
        self.ensure_one()
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.balance), 0)
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            WHERE aml.company_id = %s
              AND aml.account_id = %s
              AND am.state IN %s
              AND aml.date <= %s
            """,
            (self.company_id.id, self.interim_account_id.id, states, self.date_to),
        )
        row = self.env.cr.fetchone()
        return quantize(row[0] if row else 0)

    def _find_accrual_entry(self, grni_total):
        self.ensure_one()
        if not self.interim_account_id or not grni_total:
            return self.env["account.move"]
        self.env.flush_all()
        states = tuple(self.env["report.financial.balance"]._get_states(self))
        self.env.cr.execute(
            """
            SELECT am.id
            FROM account_move am
            JOIN account_move_line aml ON aml.move_id = am.id
            WHERE aml.company_id = %s
              AND aml.account_id = %s
              AND am.state IN %s
              AND aml.date BETWEEN %s AND %s
            GROUP BY am.id
            HAVING ABS(SUM(aml.balance) - %s) < 0.005
            ORDER BY am.id DESC
            LIMIT 1
            """,
            (
                self.company_id.id,
                self.interim_account_id.id,
                states,
                self.date_from,
                self.date_to,
                float(grni_total),
            ),
        )
        row = self.env.cr.fetchone()
        return self.env["account.move"].browse(row[0]) if row else self.env["account.move"]

    @api.depends(
        "grni_line_ids.amount",
        "interim_account_id",
        "company_id",
        "date_from",
        "date_to",
        "posted_only",
    )
    def _compute_grni_tie(self):
        for wizard in self:
            listing_total = Decimal("0")
            for line in wizard.grni_line_ids:
                listing_total += quantize(line.amount)
            listing_total = quantize(listing_total)
            interim_gl = quantize(-wizard._interim_balance()) if wizard.interim_account_id else Decimal("0.00")
            difference = quantize(listing_total - interim_gl)
            accrual = wizard.env["account.move"]
            if difference != 0 and interim_gl == 0 and listing_total and wizard.interim_account_id:
                accrual = wizard._find_accrual_entry(listing_total)
            wizard.grni_total = float(listing_total)
            wizard.interim_gl_balance = float(interim_gl)
            wizard.tie_difference = float(difference)
            wizard.accrual_entry_id = accrual.id if accrual else False
            wizard.accrual_entry_name = accrual.name if accrual else ""
            wizard.tie_state = "pass" if (difference == 0 or accrual) else "fail"

    @api.depends("exception_line_ids.state")
    def _compute_exception_counts(self):
        for wizard in self:
            wizard.exception_count = len(wizard.exception_line_ids)
            wizard.open_exception_count = len(
                wizard.exception_line_ids.filtered(lambda line: line.state == "open")
            )
