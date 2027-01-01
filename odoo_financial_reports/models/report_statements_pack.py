# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""One-click statements pack: PDF and XLSX with statements, comparatives, SCE and a certificate cover.

One action runs the income statement, balance sheet and statement of changes in equity, keeps only the
figures of statements whose assertions passed, and states the failures of the others (withheld figures
are never silently dropped). The pack produces a deterministic PDF and XLSX with deterministic file names
and hashes, so a second run on the same period yields an identical pack. Nothing is posted.
"""

import base64
import hashlib
import io
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import xlsxwriter
from odoo import api, fields, models
from odoo.exceptions import UserError

CENTAVO = Decimal("0.01")
FIXED_CREATED = datetime(2026, 1, 1, 0, 0, 0)


def quantize(amount):
    return Decimal(str(amount or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _pdf_escape(text):
    return str(text or "").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("ascii", "replace").decode()


def build_pdf(text_lines):
    """Deterministic PDF 1.4 document with fixed metadata and no timestamps."""
    lines = list(text_lines) or [""]
    page_chunks = [lines[i : i + 58] for i in range(0, len(lines), 58)]
    objects = {}
    page_ids = []
    next_id = 4  # 1 catalog, 2 pages, 3 font
    for index, chunk in enumerate(page_chunks):
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(page_id)
        content = ["BT", "/F1 9 Tf", "40 760 Td", "11 TL"]
        for line in chunk:
            content.append("({}) Tj T*".format(_pdf_escape(line)))
        content.append("ET")
        stream = "\n".join(content).encode("ascii")
        objects[page_id] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /Font << /F1 3 0 R >> >> /Contents {} 0 R >>".format(content_id)
        ).encode("ascii")
        objects[content_id] = b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join("{} 0 R".format(pid) for pid in page_ids)
    objects[2] = "<< /Type /Pages /Kids [{}] /Count {} >>".format(kids, len(page_ids)).encode("ascii")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {0: 0}
    for object_id in range(1, next_id):
        offsets[object_id] = len(out)
        out += "{} 0 obj\n".format(object_id).encode("ascii") + objects[object_id] + b"\nendobj\n"
    xref_pos = len(out)
    out += "xref\n0 {}\n".format(next_id).encode("ascii")
    out += b"0000000000 65535 f \n"
    for object_id in range(1, next_id):
        out += "{:010d} 00000 n \n".format(offsets[object_id]).encode("ascii")
    out += "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{}\n%%EOF\n".format(next_id, xref_pos).encode("ascii")
    return bytes(out)


def build_xlsx(cover_lines, statement_rows, assertion_rows):
    """Deterministic XLSX workbook with fixed document properties."""
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
    workbook.set_properties({"created": FIXED_CREATED, "title": "Statements Pack"})
    cover = workbook.add_worksheet("Cover")
    for row, line in enumerate(cover_lines):
        cover.write(row, 0, str(line))
    for statement_key, rows in statement_rows.items():
        sheet = workbook.add_worksheet(statement_key[:31])
        sheet.write(0, 0, "Code")
        sheet.write(0, 1, "Label")
        sheet.write(0, 2, "Current")
        sheet.write(0, 3, "Prior")
        for index, row_data in enumerate(rows, start=1):
            sheet.write(index, 0, str(row_data["code"] or ""))
            sheet.write(index, 1, str(row_data["label"] or ""))
            sheet.write_number(index, 2, float(row_data["current"]))
            sheet.write_number(index, 3, float(row_data["prior"]))
    assertions = workbook.add_worksheet("Assertions")
    assertions.write(0, 0, "Statement")
    assertions.write(0, 1, "Assertion")
    assertions.write(0, 2, "Ties to")
    assertions.write(0, 3, "Expected")
    assertions.write(0, 4, "Actual")
    assertions.write(0, 5, "Difference")
    assertions.write(0, 6, "State")
    for index, row_data in enumerate(assertion_rows, start=1):
        assertions.write(index, 0, str(row_data["statement"] or ""))
        assertions.write(index, 1, str(row_data["name"] or ""))
        assertions.write(index, 2, str(row_data["tie_target"] or ""))
        assertions.write_number(index, 3, float(row_data["expected"]))
        assertions.write_number(index, 4, float(row_data["actual"]))
        assertions.write_number(index, 5, float(row_data["difference"]))
        assertions.write(index, 6, str(row_data["state"] or ""))
    workbook.close()
    return buffer.getvalue()


class ReportStatementsPackLine(models.TransientModel):
    _name = "report.statements.pack.line"
    _description = "Statements pack line"
    _order = "statement, sequence, id"

    pack_id = fields.Many2one("report.statements.pack", required=True, ondelete="cascade", index=True)
    statement = fields.Selection(
        selection=[
            ("income_statement", "Statement of Comprehensive Income"),
            ("balance_sheet", "Statement of Financial Position"),
            ("sce", "Statement of Changes in Equity"),
        ],
        string="Statement",
    )
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Code")
    label = fields.Char(string="Label")
    amount_current = fields.Monetary(currency_field="currency_id")
    amount_prior = fields.Monetary(currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency", related="pack_id.currency_id", readonly=True, string="Currency"
    )


class ReportStatementsPackAssertion(models.TransientModel):
    _name = "report.statements.pack.assertion"
    _description = "Statements pack assertion"
    _order = "id"

    pack_id = fields.Many2one("report.statements.pack", required=True, ondelete="cascade", index=True)
    statement = fields.Char(string="Statement")
    name = fields.Char(string="Assertion")
    tie_target = fields.Char(string="Ties to")
    expected = fields.Float()
    actual = fields.Float()
    difference = fields.Float()
    state = fields.Selection(selection=[("pass", "Pass"), ("fail", "Fail")], string="State")
    currency_id = fields.Many2one(
        "res.currency", related="pack_id.currency_id", readonly=True, string="Currency"
    )


class ReportStatementsPack(models.TransientModel):
    _name = "report.statements.pack"
    _inherit = ["report.financial.options.mixin"]
    _description = "Statements pack (PDF and XLSX)"
    _order = "id desc"

    statement_line_ids = fields.One2many(
        "report.statements.pack.line", "pack_id", string="Figures", readonly=True
    )
    assertion_line_ids = fields.One2many(
        "report.statements.pack.assertion", "pack_id", string="Assertions", readonly=True
    )
    certificate_id = fields.Many2one("report.close.certificate", readonly=True, string="Certificate")
    certificate_cover = fields.Text(readonly=True, string="Certificate cover")
    status = fields.Selection(
        selection=[("complete", "Complete"), ("withheld_failures", "Withheld: assertions failed")],
        readonly=True,
        string="Pack status",
    )
    withheld_statements = fields.Char(readonly=True, string="Statements withheld")
    failed_assertion_count = fields.Integer(compute="_compute_failed_count", store=False)
    pdf_filename = fields.Char(readonly=True)
    xlsx_filename = fields.Char(readonly=True)
    pdf_attachment_id = fields.Many2one("ir.attachment", readonly=True, string="PDF file")
    xlsx_attachment_id = fields.Many2one("ir.attachment", readonly=True, string="XLSX file")
    pdf_sha256 = fields.Char(readonly=True, string="PDF SHA-256")
    xlsx_sha256 = fields.Char(readonly=True, string="XLSX SHA-256")
    pack_hash = fields.Char(readonly=True, string="Pack SHA-256")
    file_line_count = fields.Integer(compute="_compute_failed_count", store=False)

    @api.depends("assertion_line_ids.state", "statement_line_ids")
    def _compute_failed_count(self):
        for pack in self:
            pack.failed_assertion_count = len(
                pack.assertion_line_ids.filtered(lambda line: line.state == "fail")
            )
            statements = {line.statement for line in pack.statement_line_ids}
            pack.file_line_count = len(statements)

    def _statement_wizard(self, code):
        self.ensure_one()
        definition = self.env["report.statement.definition"].search([("code", "=", code)], limit=1)
        if not definition:
            raise UserError("The statement definition '{}' is missing.".format(code))
        wizard = self.env["report.statement.wizard"].create(
            {
                "company_id": self.company_id.id,
                "date_from": self.date_from,
                "date_to": self.date_to,
                "definition_id": definition.id,
                "posted_only": self.posted_only,
                "rounding": self.rounding,
            }
        )
        wizard.action_generate()
        return wizard

    def _sce_wizard(self):
        self.ensure_one()
        wizard = self.env["report.sce.wizard"].create(
            {
                "company_id": self.company_id.id,
                "date_from": self.date_from,
                "date_to": self.date_to,
                "posted_only": self.posted_only,
                "rounding": self.rounding,
            }
        )
        wizard.action_generate()
        return wizard

    def action_generate(self):
        """One action: run the statements, evaluate assertions and produce the PDF and XLSX pack."""
        for pack in self:
            pack.statement_line_ids.unlink()
            pack.assertion_line_ids.unlink()
            figures = []
            assertion_rows = []
            withheld = []
            sheets = {}

            statements = [
                ("income_statement", "income_statement", "ytd", "prior_ytd"),
                ("balance_sheet", "balance_sheet", "mtd", "prior_mtd"),
            ]
            for statement_key, definition_code, current_field, prior_field in statements:
                wizard = pack._statement_wizard(definition_code)
                failed = wizard.assertion_ids.filtered(lambda row: row.state == "fail")
                for assertion in wizard.assertion_ids:
                    assertion_rows.append(
                        {
                            "statement": statement_key,
                            "name": assertion.name or "",
                            "tie_target": assertion.tie_target or "",
                            "expected": assertion.expected or 0.0,
                            "actual": assertion.actual or 0.0,
                            "difference": assertion.difference or 0.0,
                            "state": assertion.state or "fail",
                        }
                    )
                if failed:
                    withheld.append(statement_key)
                    continue
                sheets[statement_key] = []
                for line in wizard.line_ids.sorted(key=lambda row: (row.sequence, row.id)):
                    row_data = {
                        "statement": statement_key,
                        "sequence": line.sequence,
                        "code": line.code or "",
                        "label": line.name or "",
                        "current": getattr(line, current_field) or 0.0,
                        "prior": getattr(line, prior_field) or 0.0,
                    }
                    figures.append(row_data)
                    sheets[statement_key].append(row_data)
            sce = pack._sce_wizard()
            sce_failed = sce.assertion_ids.filtered(lambda row: row.state == "fail")
            for assertion in sce.assertion_ids:
                assertion_rows.append(
                    {
                        "statement": "sce",
                        "name": assertion.name or "",
                        "tie_target": assertion.tie_target or "",
                        "expected": assertion.expected or 0.0,
                        "actual": assertion.actual or 0.0,
                        "difference": assertion.difference or 0.0,
                        "state": assertion.state or "fail",
                    }
                )
            if sce_failed:
                withheld.append("sce")
            else:
                sheets["sce"] = []
                for index, line in enumerate(sce.line_ids.sorted(key=lambda row: (row.sequence, row.id))):
                    row_data = {
                        "statement": "sce",
                        "sequence": line.sequence or (index + 1) * 10,
                        "code": line.code or "",
                        "label": line.name or "",
                        "current": line.total or 0.0,
                        "prior": 0.0,
                    }
                    figures.append(row_data)
                    sheets["sce"].append(row_data)
            certificate = self.env["report.close.certificate"].search(
                [
                    ("company_id", "=", pack.company_id.id),
                    ("date_from", "=", pack.date_from),
                    ("date_to", "=", pack.date_to),
                    ("state", "=", "issued"),
                ],
                order="id desc",
                limit=1,
            )
            if certificate:
                cover = "\n".join(
                    [
                        "Certificate cover",
                        "Close certificate: {}".format(certificate.name or ""),
                        "Trial balance hash: {}".format(certificate.trial_balance_hash or ""),
                        "Signed off by: {} at {}".format(
                            certificate.signoff_user_id.display_name or "", certificate.signoff_at or ""
                        ),
                        "Lock dates at sign-off: fiscal {}; tax {}; sale {}; purchase {}; hard {}".format(
                            certificate.fiscalyear_lock_date or "none",
                            certificate.tax_lock_date or "none",
                            certificate.sale_lock_date or "none",
                            certificate.purchase_lock_date or "none",
                            certificate.hard_lock_date or "none",
                        ),
                    ]
                )
            else:
                cover = "Certificate cover\nNo close certificate has been issued for this period."
            failed_count = len([row for row in assertion_rows if row["state"] == "fail"])
            status = "withheld_failures" if withheld else "complete"
            cover_lines = [
                "Statements Pack",
                "Company: {}".format(pack.company_id.display_name or ""),
                "Period: {} to {} (posted only: {})".format(pack.date_from, pack.date_to, pack.posted_only),
                "",
                cover,
                "",
                "Pack status: {}".format(status),
                "Statements withheld because an assertion failed: {}".format(
                    ", ".join(withheld) if withheld else "none"
                ),
                "Failed assertions: {}".format(failed_count),
            ]
            text_lines = list(cover_lines) + [""]
            labels = {
                "income_statement": "INCOME STATEMENT",
                "balance_sheet": "BALANCE SHEET",
                "sce": "STATEMENT OF CHANGES IN EQUITY",
            }
            for statement_key in ("income_statement", "balance_sheet", "sce"):
                text_lines.append(labels[statement_key])
                if statement_key in withheld:
                    failures = [row["name"] for row in assertion_rows if row["statement"] == statement_key and row["state"] == "fail"]
                    text_lines.append("WITHHELD - assertions failed: " + "; ".join(failures))
                else:
                    text_lines.append("Code | Label | Current | Prior")
                    for row_data in sheets.get(statement_key, []):
                        text_lines.append(
                            "{} | {} | {:.2f} | {:.2f}".format(
                                row_data["code"], row_data["label"], row_data["current"], row_data["prior"]
                            )
                        )
                text_lines.append("")
            if assertion_rows:
                text_lines.append("ASSERTIONS")
                for row in assertion_rows:
                    text_lines.append(
                        "{}: {} - state {} (expected {:.2f}, actual {:.2f}, difference {:.2f})".format(
                            row["statement"],
                            row["name"],
                            row["state"],
                            row["expected"],
                            row["actual"],
                            row["difference"],
                        )
                    )
            pdf_bytes = build_pdf(text_lines)
            xlsx_bytes = build_xlsx(cover_lines, sheets, assertion_rows)
            base_name = "statements_pack_{}_{}_{}".format(
                pack.company_id.id, pack.date_from, pack.date_to
            )
            pdf_name = base_name + ".pdf"
            xlsx_name = base_name + ".xlsx"
            pdf_attachment = self.env["ir.attachment"].create(
                {
                    "name": pdf_name,
                    "type": "binary",
                    "datas": base64.b64encode(pdf_bytes),
                    "res_model": "report.statements.pack",
                    "res_id": pack.id,
                    "mimetype": "application/pdf",
                }
            )
            xlsx_attachment = self.env["ir.attachment"].create(
                {
                    "name": xlsx_name,
                    "type": "binary",
                    "datas": base64.b64encode(xlsx_bytes),
                    "res_model": "report.statements.pack",
                    "res_id": pack.id,
                    "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                }
            )
            pack.write(
                {
                    "statement_line_ids": [
                        (
                            0,
                            0,
                            {
                                "statement": row["statement"],
                                "sequence": row["sequence"],
                                "code": row["code"],
                                "label": row["label"],
                                "amount_current": row["current"],
                                "amount_prior": row["prior"],
                            },
                        )
                        for row in figures
                    ],
                    "assertion_line_ids": [(0, 0, row) for row in assertion_rows],
                    "certificate_id": certificate.id if certificate else False,
                    "certificate_cover": cover,
                    "status": status,
                    "withheld_statements": ", ".join(withheld),
                    "pdf_filename": pdf_name,
                    "xlsx_filename": xlsx_name,
                    "pdf_attachment_id": pdf_attachment.id,
                    "xlsx_attachment_id": xlsx_attachment.id,
                    "pdf_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
                    "xlsx_sha256": hashlib.sha256(xlsx_bytes).hexdigest(),
                    "pack_hash": hashlib.sha256(pdf_bytes + xlsx_bytes).hexdigest(),
                }
            )
        return True
