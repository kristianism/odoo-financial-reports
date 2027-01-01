# Closing Runbook (Monthly and Annual)

This runbook is the order the accountant follows to close a period with the Financial Reports app. It assumes
the module is installed as an app and the company chart is loaded. The module never posts entries, never
sets lock dates and never force-balances. Use the Close Console for the period as the single screen.

## Before you start
- Confirm the company, period start/end and that the period you are closing is not already locked.
- Open Financial Reports → Close Checklists and create the checklist for the period (Monthly or Annual);
  click Load standard steps. The checklist order is the close-cycle sequence.
- Open Financial Reports → Close Console for the same company, close type and dates; click Refresh.

## Monthly close (in order)
1. Cut-off and accruals (R01, R03, R10, R11): GRNI and cut-off exceptions explained; prepaid/accrual and
   deferred revenue registers tie to their GL accounts; clear open exception rows.
2. Bank reconciliation (R02): every bank journal GL liquidity equals its statement; suspense is asserted
   to zero; residual items resolved or aged and owned.
3. Receivables and payables (R04, R05, R06): aging and open items reconcile; subledger residual sums equal
   the control accounts.
4. Inventory and COGS (R07, R08): stock at cost equals GL by category; COGS roll-forward ties; margin is
   blank where cost is unresolved.
5. Fixed assets (R09): roll-forward identity and posted depreciation ties.
6. VAT and withholding (R19, R20): all tax lines classified; VAT cross-check to the OCA report; withholding
   per ATC/partner equals the payable movement.
7. Book-to-tax monthly steps if applicable (R22): tax provision review is annual, but keep classification
   exceptions at zero.
8. Financial statements (R15–R18): run Income Statement, Balance Sheet, Cash Flow and SCE; every assertion
   passes; cross-ties pass (net income, cash and equity).
9. Flux review (R23, R24, R25): explain every account movement above the company flux threshold on the
   Flux Review Sheet; review the doubtful accounts worksheet; review prior-period adjustments.
10. Sign-off: in the Close Console open each failing assertion in one click, fix the cause and re-evaluate
    the checklist step. Complete steps with evidence. Steps with a failing assertion need a named accepted
    exception (who accepted and why). Never hide an open item.
11. Statements pack: generate the Statements Pack (PDF and XLSX with certificate cover). Statements with a
    failing assertion are withheld and listed; resolve or accept before issuing.
12. Certificate and lock: issue the Close Certificate once the checklist has no open steps or failing
    assertions. The certificate records your Odoo lock dates at sign-off and a trial balance hash that you
    can verify later (Verify hash). Set lock dates yourself in Odoo when the close is approved; the module
    never sets them.

## Annual close (additional steps in the same order)
1. Complete the monthly sequence through step 7 for the final month.
2. Tax provision (R22): Book-to-Tax Reconciliation — accounting profit + permanent differences − NOLCO used
   = taxable income; review the NOLCO Register and expiry flags (expired/expires this year/open).
3. Annual statements (R15–R18): run with annual comparatives; SCE covers the full year with restated
   opening where prior-period adjustments exist (R24).
4. Annual checklist: ensure the annual Close Checklist (11 steps, including tax provision, NOLCO and annual
   statements) is loaded and completed in order.
5. Flux review for the year; allowance worksheet with the year-end rate table version (R23).
6. Statements pack and close certificate as in the monthly sequence; verify the hash still reproduces after
   sign-off (it must; if not, the period changed after sign-off and must be investigated).

## When an assertion fails
- Re-read the assertion line: name, ties-to target, expected, actual, difference. The difference is the
  amount to explain, never to force to zero.
- Fix the accounting cause (missing posting, wrong mapping, unclassified tax, unreconciled item) and re-run
  the report. Do not reopen a locked period.
- If the difference is genuine and accepted, record a named accepted exception with the acceptor and the
  reason; the checklist step becomes Accepted exception and the certificate evidence pack prints it.
- For tax filings, the module produces data only; BIR forms and DAT layouts belong to M6 and are not produced
  by the close runbook.

## Evidence to keep
- Close Console state, Close Checklist with evidence per step, Flux Review Sheet signed, Statements Pack
  files (PDF and XLSX, deterministic names), Close Certificate evidence pack and hash.
- Record the date and the commit the run was executed against in the acceptance log.
