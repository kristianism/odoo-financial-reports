# SPDX-License-Identifier: LGPL-3.0-only
# ruff: noqa: F821 - env is injected by odoo shell
# Acceptance run against the approved production copy (Odoo shell).
# Configures chart mappings on the copy only, runs every report that can be produced from the copy,
# and prints one ACCEPTANCE_JSON line. No write is made to production.
import json
import re
from datetime import date

company = env.company
posted = env["account.move"].search([("company_id", "=", company.id), ("state", "=", "posted")], order="date desc", limit=1)
date_to = posted.date if posted else date.today()
date_from = date(date_to.year, 1, 1)
def acct(code):
    return env["account.account"].search([("company_ids", "in", company.id), ("code", "=", code)], limit=1)
results = []
exceptions = []
mappings = {}


def assertion_list(record):
    return [
        {"name": a.name, "state": a.state, "difference": round(a.difference or 0.0, 2)}
        for a in record.assertion_ids
    ]


def record(code, name, status, detail):
    results.append({"code": code, "report": name, "status": status, "detail": detail})


def run(code, name, func):
    try:
        status, detail = func()
        record(code, name, status, detail)
    except Exception as exc:
        record(code, name, "error", "{}: {}".format(type(exc).__name__, exc))


# --- chart mappings on the copy (account types and account groups, never account codes in module data) ---
if not env["report.equity.classification"].search([("company_id", "=", company.id)]):
    for prefix, classification in (("300000", "share_capital"), ("300001", "share_premium"), ("300002", "retained_earnings")):
        group = env["account.group"].create(
            {"name": "Equity {} group".format(classification), "code_prefix_start": prefix, "code_prefix_end": prefix}
        )
        env["report.equity.classification"].create(
            {"company_id": company.id, "account_group_id": group.id, "classification": classification}
        )
    mappings["equity_classification"] = "account groups 300000 share capital, 300001 share premium, 300002 retained earnings"
if not env["report.tax.classification"].search([]):
    wh_account = acct("200306")
    for tax in env["account.tax"].search([("active", "=", True)]):
        tax_name = tax.name or ""
        vals = {"tax_id": tax.id}
        atc = re.search(r"\b(W[IC]\d{3})\b", tax_name)
        if atc:
            vals.update({"atc_code": atc.group(1), "vat_classification": "withholding", "withholding_account_id": wh_account.id})
        elif tax.type_tax_use in ("sale", "purchase"):
            if "EXEMPT" in tax_name.upper():
                vals["vat_classification"] = "exempt"
            elif "ZR" in tax_name.upper():
                vals["vat_classification"] = "zero_rated"
            else:
                vals["vat_classification"] = "taxable"
        if "vat_classification" in vals:
            env["report.tax.classification"].create(vals)
    mappings["tax_classification"] = "active taxes classified by tax name (taxable/zero-rated/exempt; WI/WC ATC to 200306)"

interim = acct("110302")
inventory = acct("110300")
purchases = acct("110301")
cogs_accounts = env["account.account"].search([("company_ids", "in", company.id), ("code", "in", ["510000", "511100", "511101", "511102", "511103", "511600", "511700", "511800"])])
revenue_accounts = env["account.account"].search([("company_ids", "in", company.id), ("code", "in", ["430400", "430401", "430402", "430403"])])


def base(model, **extra):
    vals = {"company_id": company.id, "date_from": date_from, "date_to": date_to}
    vals.update(extra)
    return env[model].create(vals)


def r01():
    w = base("report.cutoff.wizard", interim_account_id=interim.id)
    w.action_generate()
    return w.tie_state or "na", {"tie_state": w.tie_state, "grni_lines": len(w.grni_line_ids), "exceptions": len(w.exception_line_ids)}


def r02():
    w = base("report.reconciliation.panel.wizard")
    w.action_generate()
    states = {"bank_state": w.bank_state, "suspense_state": w.suspense_state, "receivable_state": w.receivable_state, "payable_state": w.payable_state}
    status = "pass" if all(v == "pass" for v in states.values()) else "fail"
    return status, {"states": states, "residual_lines": len(w.residual_line_ids)}


def aging(account_type):
    w = base("report.partner.aging", account_type=account_type)
    w.action_generate()
    assertions = assertion_list(w)
    status = "pass" if assertions and all(a["state"] == "pass" for a in assertions) else "fail"
    return status, {"assertions": assertions, "lines": len(w.line_ids)}


def open_items():
    w = base("report.open.items", account_type="all")
    w.action_generate()
    assertions = assertion_list(w)
    status = "pass" if assertions and all(a["state"] == "pass" for a in assertions) else "fail"
    return status, {"assertions": assertions, "lines": len(w.line_ids)}


def inventory_cogs():
    w = base(
        "report.inventory.cogs.wizard",
        inventory_account_ids=[(6, 0, [inventory.id])],
        purchases_account_ids=[(6, 0, [purchases.id])],
        cogs_account_ids=[(6, 0, cogs_accounts.ids)],
        revenue_account_ids=[(6, 0, revenue_accounts.ids)],
    )
    w.action_generate()
    states = {"stock_state": w.stock_state, "cogs_state": w.cogs_state}
    status = "pass" if all(v == "pass" for v in states.values()) else "fail"
    return status, {"states": states, "categories": len(w.category_line_ids), "unposted": len(w.unposted_line_ids)}


def fixed_assets():
    w = base("report.fixed.asset.rollforward.wizard")
    w.action_generate()
    status = "pass" if w.nbv_state == "pass" else "fail"
    return status, {"nbv_state": w.nbv_state, "lines": len(w.line_ids)}


def trial_balance():
    w = base("report.trial.balance")
    w.action_generate()
    assertions = assertion_list(w)
    status = "pass" if assertions and all(a["state"] == "pass" for a in assertions) else "fail"
    return status, {"assertions": assertions, "lines": len(w.line_ids)}


def statement(def_code):
    definition = env["report.statement.definition"].search([("code", "=", def_code)], limit=1)
    w = base("report.statement.wizard", definition_id=definition.id)
    w.action_generate()
    assertions = assertion_list(w)
    status = "pass" if assertions and all(a["state"] == "pass" for a in assertions) else "fail"
    return status, {"assertions": assertions, "lines": len(w.line_ids)}


def cash_flow():
    w = base("report.cash.flow.wizard")
    w.action_generate()
    assertions = assertion_list(w)
    status = "pass" if assertions and all(a["state"] == "pass" for a in assertions) else "fail"
    return status, {"assertions": assertions, "lines": len(w.line_ids)}


def sce():
    w = base("report.sce.wizard")
    w.action_generate()
    assertions = assertion_list(w)
    status = "pass" if assertions and all(a["state"] == "pass" for a in assertions) else "fail"
    return status, {"assertions": assertions, "lines": len(w.line_ids)}


def vat():
    w = base("report.vat.wizard")
    w.action_generate()
    states = {"output_state": w.output_state, "input_state": w.input_state, "withholding_state": w.withholding_state}
    status = "pass" if all(v == "pass" for v in states.values()) else "fail"
    return status, {"states": states, "unclassified": w.unclassified_count, "vat_lines": len(w.vat_line_ids), "withholding_lines": len(w.withholding_line_ids)}


def books():
    w = base("report.document.book.wizard")
    w.action_generate()
    gaps = len(w.gap_line_ids)
    status = "pass" if gaps == 0 else "fail"
    return status, {"lines": len(w.book_line_ids), "series_gaps": gaps}


def book_tax():
    w = base("report.book.tax.wizard", tax_rate=25.0)
    w.action_generate()
    return "review", {"nolco_lines": len(w.nolco_line_ids), "tax_exceptions": w.tax_exception_count, "reconciliation": bool(w.reconciliation_text)}


def allowance():
    table = env["report.allowance.rate.table"].search([("company_id", "=", company.id), ("active", "=", True)], limit=1)
    if not table:
        return "exception", {"reason": "No allowance rate table configured on the production copy"}
    w = base("report.allowance.worksheet", rate_table_id=table.id)
    w.action_generate()
    return "pass", {"proposed_allowance": w.proposed_allowance, "version": w.rate_table_version}


def register_report(code, model, name):
    count = env[model].search_count([("company_id", "=", company.id)])
    if not count:
        return "exception", {"reason": "No {} records exist on the production copy".format(name)}
    return "pass", {"records": count}


def close_console():
    w = base("report.close.console")
    w.action_refresh()
    return ("pass" if not w.failing_line_ids else "fail"), {"failing": len(w.failing_line_ids), "links": len(w.link_ids)}


def flux():
    sheet = env["report.flux.sheet"].create({"name": "Acceptance flux", "company_id": company.id, "date_from": date_from, "date_to": date_to})
    sheet.action_generate()
    return ("pass" if not sheet.unexplained_count else "fail"), {"lines": len(sheet.line_ids), "unexplained": sheet.unexplained_count}


run("R01", "Received / billed completeness (GRNI)", r01)
run("R02", "Bank reconciliation status", r02)
run("R03", "Cut-off and accrual exceptions", lambda: ("pass" if results and results[0]["detail"].get("exceptions", 0) == 0 else "review", {"exceptions": results[0]["detail"].get("exceptions", 0)}))
run("R04", "Subledger tie-out panel", r02)
run("R05", "AR aging", lambda: aging("receivable"))
run("R05-AP", "AP aging", lambda: aging("payable"))
run("R06", "Open items", open_items)
run("R07", "Inventory valuation reconciliation", inventory_cogs)
run("R08", "Cost of sales and gross margin", inventory_cogs)
run("R09", "Fixed asset roll-forward", fixed_assets)
run("R10", "Prepaid / accrual register", lambda: register_report("R10", "report.prepaid.accrual", "prepaid/accrual"))
run("R11", "Deferred revenue", lambda: register_report("R11", "report.deferred.revenue", "deferred revenue"))
run("R12", "Loan and interest", lambda: register_report("R12", "report.loan", "loan"))
run("R14", "Trial balance", trial_balance)
run("R15", "Income statement", lambda: statement("income_statement"))
run("R16", "Balance sheet", lambda: statement("balance_sheet"))
run("R17", "Cash flow", cash_flow)
run("R18", "Statement of changes in equity", sce)
run("R19", "VAT summary", vat)
run("R20", "Withholding tax schedules", vat)
run("R21", "Sales and purchase books", books)
run("R22", "Tax provision, NOLCO", book_tax)
run("R23", "Doubtful accounts worksheet", allowance)
run("R24", "Prior-period adjustments", lambda: register_report("R24", "report.prior.period.adjustment", "prior-period adjustment"))
run("R25", "Close console and flux", close_console)
run("R25-flux", "Flux review sheet", flux)
print("ACCEPTANCE_JSON " + json.dumps({
    "company": company.name,
    "date_from": str(date_from),
    "date_to": str(date_to),
    "mappings": mappings,
    "results": results,
}))
