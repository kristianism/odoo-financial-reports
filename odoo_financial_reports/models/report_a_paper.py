# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
"""Shared paper-statement preview and export rendering for the main reports."""

import base64
import html
import io
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import xlsxwriter
from odoo import models

FIXED_CREATED = datetime(2026, 1, 1, 0, 0, 0)
TOTAL_CODES = {
    "gross_profit",
    "net_income",
    "total_assets",
    "total_liabilities",
    "total_liabilities_equity",
    "total_equity",
    "closing",
}


def fmt_amount(value):
    number = Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if number == 0:
        return "-"
    text = "{:,.2f}".format(abs(number))
    return "({})".format(text) if number < 0 else text


def _esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def _row_style(row):
    style = row.get("style") or "line"
    if style in ("subtotal", "total", "section", "head"):
        return style
    if row.get("code") in TOTAL_CODES:
        return "total"
    return "line"


def _accounts_html(accounts, columns):
    if not accounts:
        return ""
    cells = ['<div class="ofr-accounts">']
    cells.append('<div class="ofr-accounts-title">Accounts in this row</div>')
    for account in accounts:
        amounts = "".join(
            '<span class="ofr-amount">{}</span>'.format(fmt_amount(account["values"][index]))
            for index in range(len(columns))
        )
        cells.append(
            '<div class="ofr-account-row"><span><span class="ofr-account-code">{}</span>{}</span>{}</div>'.format(
                _esc(account.get("code")), _esc(account.get("name")), amounts
            )
        )
    cells.append("</div>")
    return "".join(cells)


def statement_rows_html(rows, columns):
    head_cells = ['<span class="ofr-label">Statement</span>'] + [
        '<span class="ofr-amount">{}</span>'.format(_esc(label)) for label in columns
    ]
    out = ['<div class="ofr-table cols-{}" style="--ofr-cols:{}">'.format(len(columns), len(columns))]
    out.append('<div class="ofr-row ofr-head">{}</div>'.format("".join(head_cells)))
    for row in rows:
        style = _row_style(row)
        if style == "section":
            out.append('<div class="ofr-section">{}</div>'.format(_esc(row.get("name"))))
            continue
        amounts = "".join(
            '<span class="ofr-amount">{}</span>'.format(fmt_amount(row["values"][index]))
            for index in range(len(columns))
        )
        label = '<span class="ofr-label"><span class="ofr-name">{}</span></span>'.format(_esc(row.get("name")))
        accounts = row.get("accounts") or []
        if accounts:
            content = (
                '<details class="ofr-line is-{}">'
                '<summary class="ofr-row"><span class="ofr-label"><span class="ofr-caret" aria-hidden="true"></span>'
                '<span class="ofr-name">{}</span></span>{}</summary>{}</details>'
            ).format(
                style,
                _esc(row.get("name")),
                amounts,
                _accounts_html(accounts, columns),
            )
        else:
            content = '<div class="ofr-line is-{}"><div class="ofr-row">{}{}</div></div>'.format(style, label, amounts)
        out.append(content)
    out.append("</div>")
    return "".join(out)


def statement_html(
    company,
    title,
    period,
    basis,
    columns,
    rows,
    assertions=None,
    show_assertions=True,
    empty_message="No statement lines are available for this scope.",
):
    assertion_rows = list(assertions or [])
    if assertion_rows:
        failed = [row for row in assertion_rows if row.get("state") == "fail"]
        if failed:
            chip = '<span class="ofr-chip is-fail">{} assertion{} failed</span>'.format(len(failed), "" if len(failed) == 1 else "s")
            detail = "Failed: " + "; ".join(_esc(row.get("name")) for row in failed)
        else:
            chip = '<span class="ofr-chip">{} assertion{} passed</span>'.format(len(assertion_rows), "" if len(assertion_rows) == 1 else "s")
            detail = "Every tied figure agrees to 0.00."
    elif show_assertions:
        chip = '<span class="ofr-chip is-idle">Assertions not run</span>'
        detail = "Click Refresh statement to run the tie-outs."
    else:
        chip = ""
        detail = ""
    body = statement_rows_html(rows, columns) if rows else '<div class="ofr-empty"><strong>No numbers to show</strong>{}</div>'.format(_esc(empty_message))
    return (
        '<div class="ofr-statement-shell"><article class="ofr-sheet" aria-label="{title}">'
        '<header class="ofr-masthead"><div><p class="ofr-company">{company}</p><h2 class="ofr-title">{title}</h2>'
        '<p class="ofr-period">{period}</p></div><div class="ofr-basis"><strong>{basis_label}</strong>{basis}</div></header>'
        '<div class="ofr-status">{chip}<span>{detail}</span></div>{body}'
        '<footer class="ofr-footnote"><span>All amounts in {currency}. Reported from posted entries only by default.</span>'
        '<span>Row codes open to account composition.</span></footer></article></div>'
    ).format(
        title=_esc(title),
        company=_esc(company.display_name if company else ""),
        period=_esc(period),
        basis_label="Basis of preparation",
        basis=_esc(basis or ""),
        chip=chip,
        detail=_esc(detail),
        body=body,
        currency=_esc(company.currency_id.name if company and company.currency_id else "PHP"),
    )


def statement_pdf_lines(title, company, period, basis, columns, rows, assertions=None):
    lines = [title, company.display_name if company else "", period, basis, ""]
    lines.append("{:<42} {}".format("Statement", " ".join("{:>16}".format(label) for label in columns)))
    for row in rows:
        if (row.get("style") or "line") == "section":
            lines.append("")
            lines.append(str(row.get("name") or "").upper())
            continue
        lines.append("{:<42} {}".format(str(row.get("name") or ""), " ".join("{:>16}".format(fmt_amount(value)) for value in row["values"])))
        for account in row.get("accounts") or []:
            lines.append(
                "      {} {}".format(account.get("code") or "", account.get("name") or "")
            )
    lines.append("")
    for assertion in assertions or []:
        lines.append(
            "[{}] {} - expected {} actual {} difference {}".format(
                str(assertion.get("state") or "").upper(),
                assertion.get("name") or "",
                fmt_amount(assertion.get("expected")),
                fmt_amount(assertion.get("actual")),
                fmt_amount(assertion.get("difference")),
            )
        )
    return lines


def build_statement_pdf(lines):
    from .report_statements_pack import build_pdf  # noqa: PLC0415

    return build_pdf(lines)


def build_statement_xlsx(title, company, period, basis, columns, rows):
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
    workbook.set_properties({"created": FIXED_CREATED, "title": title})
    sheet = workbook.add_worksheet("Statement")
    bold = workbook.add_format({"bold": True})
    title_fmt = workbook.add_format({"bold": True, "font_size": 16})
    muted = workbook.add_format({"font_color": "#655f52", "italic": True})
    number = workbook.add_format({"num_format": "#,##0.00;(#,##0.00)", "align": "right"})
    total = workbook.add_format({"bold": True, "top": 2, "bottom": 2})
    total_num = workbook.add_format({"bold": True, "top": 2, "bottom": 2, "num_format": "#,##0.00;(#,##0.00)", "align": "right"})
    sheet.write(0, 0, company.display_name if company else "", muted)
    sheet.write(1, 0, title, title_fmt)
    sheet.write(2, 0, period)
    sheet.write(3, 0, basis, muted)
    header_row = 5
    sheet.write(header_row, 0, "Statement line", bold)
    for index, label in enumerate(columns, start=1):
        sheet.write(header_row, index, label, bold)
    current_row = header_row + 1
    for row in rows:
        style = _row_style(row)
        if style == "section":
            sheet.write(current_row, 0, str(row.get("name") or "").upper(), bold)
            current_row += 1
            continue
        fmt_text = total if style in ("subtotal", "total") else None
        fmt_num = total_num if style in ("subtotal", "total") else number
        sheet.write(current_row, 0, str(row.get("name") or ""), fmt_text)
        for index, value in enumerate(row["values"], start=1):
            sheet.write_number(current_row, index, float(value or 0), fmt_num)
        current_row += 1
        for account in row.get("accounts") or []:
            sheet.write(current_row, 0, "    {} {}".format(account.get("code") or "", account.get("name") or ""), muted)
            for index, value in enumerate(account["values"], start=1):
                sheet.write_number(current_row, index, float(value or 0), number)
            current_row += 1
    sheet.set_column(0, 0, 54)
    sheet.set_column(1, len(columns), 16)
    workbook.close()
    return buffer.getvalue()


class ReportStatementExportMixin(models.AbstractModel):
    _name = "report.statement.export.mixin"
    _description = "Shared print/PDF and XLSX export for paper statements"

    def _statement_export_payload(self):
        raise NotImplementedError

    def _create_export_attachment(self, filename, content, mimetype):
        self.ensure_one()
        return self.env["ir.attachment"].create(
            {
                "name": filename,
                "type": "binary",
                "datas": base64.b64encode(content),
                "res_model": self._name,
                "res_id": self.id,
                "mimetype": mimetype,
            }
        )

    def _export_url(self, attachment):
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/{}?download=true".format(attachment.id),
            "target": "self",
        }

    def action_print_pdf(self):
        self.ensure_one()
        payload = self._statement_export_payload()
        pdf_bytes = build_statement_pdf(
            statement_pdf_lines(
                payload["title"],
                payload["company"],
                payload["period"],
                payload["basis"],
                payload["columns"],
                payload["rows"],
                payload.get("assertions"),
            )
        )
        attachment = self._create_export_attachment(
            "{}_{}.pdf".format(self._name.replace(".", "_"), self.id), pdf_bytes, "application/pdf"
        )
        return self._export_url(attachment)

    def action_export_xlsx(self):
        self.ensure_one()
        payload = self._statement_export_payload()
        xlsx_bytes = build_statement_xlsx(
            payload["title"],
            payload["company"],
            payload["period"],
            payload["basis"],
            payload["columns"],
            payload["rows"],
        )
        attachment = self._create_export_attachment(
            "{}_{}.xlsx".format(self._name.replace(".", "_"), self.id),
            xlsx_bytes,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        return self._export_url(attachment)
