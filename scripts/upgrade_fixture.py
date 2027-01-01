# SPDX-License-Identifier: LGPL-3.0-only
# Create register fixtures before the module upgrade (run inside the disposable upgrade stack).
# ruff: noqa: F821 - env is injected by odoo shell
from odoo import fields

company = env.company
Account = env["account.account"].with_company(company)
prepaid = Account.create({"name": "UP Prepaid", "code": "UPPRE", "account_type": "asset_prepayments"})
liability = Account.create({"name": "UP Liability", "code": "UPLIA", "account_type": "liability_current"})
deferred = Account.create({"name": "UP Deferred", "code": "UPDEF", "account_type": "liability_current"})
income = Account.create({"name": "UP Income", "code": "UPINC", "account_type": "income"})
expense = Account.create({"name": "UP Expense", "code": "UPEXP", "account_type": "expense"})

common = {
    "company_id": company.id,
    "date_from": fields.Date.from_string("2026-01-01"),
    "date_to": fields.Date.from_string("2026-03-31"),
    "as_of_date": fields.Date.from_string("2026-01-31"),
}
prepaid_reg = env["report.prepaid.accrual"].create(
    dict(common, name="UP-PREP-1", kind="prepaid", gl_account_id=prepaid.id, expense_account_id=expense.id, total_amount=1200.0)
)
deferred_reg = env["report.deferred.revenue"].create(
    dict(common, name="UP-DEF-1", gl_account_id=deferred.id, revenue_account_id=income.id, total_amount=900.0)
)
loan_reg = env["report.loan"].create(
    dict(common, name="UP-LOAN-1", gl_account_id=liability.id, interest_account_id=expense.id, principal=600.0, interest_rate=12.0)
)
nolco = env["report.nolco.register"].create(
    {"company_id": company.id, "loss_year": 2023, "original_amount": 500.0}
)
env["report.nolco.usage"].create({"nolco_id": nolco.id, "usage_year": 2026, "amount": 100.0})
env.cr.commit()
print("FIXTURE_OK", prepaid_reg.id, deferred_reg.id, loan_reg.id, nolco.id)
