# SPDX-License-Identifier: LGPL-3.0-only
# Verify register data after the module upgrade: no loss, no duplication (run inside the disposable upgrade stack).
# ruff: noqa: F821 - env is injected by odoo shell
def one(model, domain):
    records = env[model].search(domain)
    assert len(records) == 1, "{} {} count {}".format(model, domain, len(records))
    return records

prepaid = one("report.prepaid.accrual", [("name", "=", "UP-PREP-1")])
assert len(prepaid.line_ids) == 3, len(prepaid.line_ids)
assert round(prepaid.total_amount, 2) == 1200.0, prepaid.total_amount
assert round(sum(prepaid.line_ids.mapped("amount")), 2) == 1200.0
deferred = one("report.deferred.revenue", [("name", "=", "UP-DEF-1")])
assert len(deferred.line_ids) == 3, len(deferred.line_ids)
assert round(deferred.total_amount, 2) == 900.0, deferred.total_amount
loan = one("report.loan", [("name", "=", "UP-LOAN-1")])
assert len(loan.line_ids) == 3, len(loan.line_ids)
assert round(loan.principal, 2) == 600.0, loan.principal
nolco = one("report.nolco.register", [("loss_year", "=", 2023)])
assert round(nolco.original_amount, 2) == 500.0
assert len(nolco.usage_ids) == 1, len(nolco.usage_ids)
assert round(nolco.used_amount, 2) == 100.0
assert round(nolco.remaining_amount, 2) == 400.0
for code in ("income_statement", "balance_sheet"):
    definitions = env["report.statement.definition"].search([("code", "=", code)])
    assert len(definitions) == 1, (code, len(definitions))
print("UPGRADE_OK prepaid_lines={} deferred_lines={} loan_lines={} nolco_remaining={}".format(
    len(prepaid.line_ids), len(deferred.line_ids), len(loan.line_ids), nolco.remaining_amount
))
