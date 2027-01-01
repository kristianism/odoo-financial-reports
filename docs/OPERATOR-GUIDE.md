# Operator Guide: Financial Reports

This guide is for the accountant closing the books. Every report states what it answers, how to read its
assertion line, and what to do when the assertion fails. Assertions are shown at the bottom of each report
wizard or panel; `Difference 0.00` and `Pass` mean the figure ties to the ledger. A failed assertion is not
something to hide: fix the cause, re-run the report, or (where the software allows it) record a named
accepted exception with the person who accepted it and why.

The module never posts journal entries, never changes lock dates and never force-balances a report.

## R01 Received / billed completeness (GRNI)
What it answers: goods or services received but not yet invoiced, and the documents behind cut-off.
Menu: Financial Reports → GRNI and Cut-Off Exceptions.
Read: The GRNI listing per purchase order line (received qty, invoiced qty, uninvoiced qty, value) must
equal the interim receiving account balance (credit shown positive), difference 0.00. If a closing accrual
cleared the account to zero, the tie passes with the accrual entry named. The Missing documents tab shows
the same lines with delivery date and age.
Failure remedy: Check that the interim receiving account selected is the account used by receipts; post any
missing receipt accrual, bill the uninvoiced lines, or correct the interim account mapping, then Generate.

## R02 Bank reconciliation status
What it answers: whether each bank journal's GL liquidity matches its latest statement and what is still open.
Menu: Financial Reports → Bank and Subledger Tie-Out, Bank journals / Residual items tabs.
Read: Per bank journal, GL liquidity − statement balance (balance_start plus posted statement lines) = 0.00.
The Residual items tab lists every unreconciled statement line with name, owner, age and over-30 flag.
Failure remedy: Reconcile or explain the residual items; confirm the latest bank statement is dated on or
before the report date; verify the journal liquidity account.

## R03 Cut-off and accrual exceptions
What it answers: which invoices, delivery dates and posting dates disagree and still need an explanation.
Menu: Financial Reports → GRNI and Cut-Off Exceptions, Cut-off exceptions tab.
Read: Each exception row shows invoice date, posting date, delivery date and the reason. Steps must be
explained or reclassified before the open exception count reaches zero.
Failure remedy: Enter the explanation (or reclassification account) on the row; for a genuine timing error,
correct the bill in Odoo; re-run Generate.

## R04 Subledger tie-out panel
What it answers: whether receivable and payable partner residuals equal the GL control accounts.
Menu: Financial Reports → Bank and Subledger Tie-Out, Subledger tab.
Read: Receivable and payable residual totals versus GL control account balances; both differences must be 0.00.
Failure remedy: Look for unreconciled payments, missing partners on journal items or manual entries posted
directly to a control account without a subledger line; correct the item and re-run.

## R05 AR and AP aging (OCA aged partner balance)
What it answers: how old open receivables and payables are, split into Current, 1–30, 31–60, 61–90, Over 90
and No due date.
Menu: Financial Reports → aging entries (the OCA aged partner balance wizard is wrapped under the module menu).
Read: Bucket totals tie to the GL control account; the No due date bucket is never merged into Current;
assertions tie the total to the ledger.
Failure remedy: Fix missing payment terms/due dates, reconcile payments, or correct the partner item.

## R06 Open items (document level, OCA)
What it answers: which documents make up each partner balance.
Menu: Financial Reports → Open Items.
Read: Count and total must reconcile to aging; debit and credit residual balances are shown separately,
never netted; per-control-account assertions must pass.
Failure remedy: Investigate contra balances and unmatured documents; correct or reconcile the offending items.

## R07 Inventory valuation reconciliation
What it answers: whether stock at cost equals the GL inventory balance per product category.
Menu: Financial Reports → Inventory and COGS Reconciliation, Valuation by category tab.
Read: Stock at cost − GL balance = 0.00 per category; unposted moves are listed with the reason.
Failure remedy: Post the stock closing valuation entry (Inventory Valuation) or correct the category
valuation account; review every unposted move listed.

## R08 Cost of sales and gross margin
What it answers: whether opening inventory + purchases − closing inventory equals posted COGS and the margin.
Menu: Financial Reports → Inventory and COGS Reconciliation, COGS roll-forward group.
Read: COGS tie difference 0.00; margin is blank (never zero) where cost accounts are not fully resolved.
Failure remedy: Select the inventory, purchases, cost of sales and revenue accounts; post missing purchase or
closing entries; resolve the inventory mapping before reading the margin.

## R09 Depreciation schedule and fixed asset roll-forward
What it answers: opening, additions, disposals, depreciation and closing net book value by asset class.
Menu: Financial Reports → Fixed Asset Roll-Forward (also under Accounting → Assets).
Read: Opening + additions − disposals − depreciation = closing per class; per-asset charge total = posted
depreciation = accumulated depreciation credits, differences 0.00; closing NBV ties to the ledger.
Failure remedy: Post pending depreciation moves, check profile accounts and disposals, or correct the asset
record; the OCA Financial Assets report remains unchanged for reference.

## R10 Prepaid and accrued expense register
What it answers: what prepaid expense is still unamortised and what monthly release goes to expense.
Menu: Financial Reports → Prepaid and Accrual.
Read: Register balance (unreleased) equals the GL account balance at the as-of date, difference 0.00; each
schedule line shows its period, release date (first day of the following month), amount and source document.
Failure remedy: Verify the contract amount/dates; book the release entries on the release dates; check the
GL account type (prepaid asset or accrued liability) and that a supplier advance is not recorded there.

## R11 Deferred revenue schedule
What it answers: which contract liabilities remain and the revenue released each month.
Menu: Financial Reports → Deferred Revenue.
Read: Unreleased balance equals contract liability GL at the as-of date, difference 0.00; releases in a
period equal revenue recognised from deferral; a mid-month start keeps its partial first period.
Failure remedy: Post the monthly recognition entries on the release dates; fix period dates or amounts; confirm
the GL is a liability and the revenue account is income.

## R12 Loan and interest register
What it answers: outstanding principal and accrued interest by period.
Menu: Financial Reports → Loans.
Read: Closing principal = loan liability GL balance, difference 0.00; accrued interest per schedule =
interest expense posted for the period; liability debit movement = principal repaid.
Failure remedy: Post missing interest or repayment entries dated on schedule; correct the rate or term;
verify the loan and interest account selection.

## R14 Trial balance, general ledger, journal listings
What it answers: the ledger balances and the certified report hash.
Menu: Financial Reports → Trial Balance (plus the OCA financial report listings wrapped at the module menu).
Read: Debits equal credits; trial balance assertions pass; after Certify, the stored content hash identifies
the issued figures.
Failure remedy: Post or correct unbalanced entries; re-run and certify again; use the hash in the close certificate.

## R15 Income statement
What it answers: revenue, costs and profit for the month and year to date with prior-year comparatives.
Menu: Financial Reports → Income Statement (native statement definition).
Read: MTD, YTD, prior MTD and prior YTD columns; the assertion line checks net income ties to the balance
sheet movement and the cash flow result.
Failure remedy: Check definition mapping (account types, not codes), post missing revenue/expense entries,
confirm the fiscal year start; re-run Generate.

## R16 Balance sheet
What it answers: assets, liabilities and equity at the report date with prior-year comparatives.
Menu: Financial Reports → Balance Sheet.
Read: Assets = Liabilities + Equity at every column date; rows trace to account types; the equity split uses
account-group classification (configure Accounting → account group classification if classes are wrong).
Failure remedy: Post missing entries or adjust equity classification; verify all balance rows map to a
ledger account type; re-run Generate.

## R17 Cash flow statement
What it answers: cash movement by operating, investing and financing activity (indirect).
Menu: Financial Reports → Cash Flow.
Read: Net change = closing cash − opening cash, difference 0.00; each liquidity line is allocated once;
cross-ties to income statement and balance sheet pass.
Failure remedy: Review the cash flow configuration mapping for liquidity accounts; post missing entries;
re-run Generate.

## R18 Statement of changes in equity
What it answers: the movement in each equity class from opening to closing.
Menu: Financial Reports → Statement of Changes in Equity.
Read: Closing per class = balance sheet equity lines; opening = prior closing; net income, dividends and
transfers explained; each assertion passes.
Failure remedy: Configure equity classifications by account group; post missing equity movements or prior
period adjustments; check the closed-year register; re-run Generate.

## R19 VAT summary (output / input by classification)
What it answers: output and input VAT split taxable, zero-rated and exempt, by tax line.
Menu: Financial Reports → VAT and Withholding, VAT tax lines tab.
Read: Every tax line has one classification; unclassified lines are counted and reported, never defaulted.
Output and input VAT totals tie to posted tax lines and cross-check to the OCA tax balance report (0.00).
Failure remedy: Add the missing tax classification (Maintain report.tax.classification) or correct the tax
setup on invoices; review withheld (withholding) taxes separately; re-run Generate.

## R20 Withholding tax schedules
What it answers: withholding due per ATC and partner.
Menu: Financial Reports → VAT and Withholding, Withholding schedule tab.
Read: Withheld amount per ATC/partner equals the ATC-tagged tax lines and the withholding payable credit
movement, difference 0.00.
Failure remedy: Tag the withholding tax with its ATC and payable account in the classification; post the
withholding correctly on the vendor bill or payment; re-run Generate.

## R21 Sales book and purchase book extract
What it answers: the document listing for sales and purchases with TIN, ATC, tax base/amount and series.
Menu: Financial Reports → Sales and Purchase Books.
Read: Documents and totals tie to the invoice and bill registers; series gaps are listed with an explanation
field; unexplained gap count must reach zero before sign-off.
Failure remedy: Explain each gap (voided or reissued sequence) in the Series gaps tab; correct partner TIN or
document naming; re-run Generate.

## R22 Tax provision, book-to-tax reconciliation, NOLCO
What it answers: annual taxable income build-up, indicative provision and NOLCO expiry.
Menu: Financial Reports → Book-to-Tax Reconciliation, NOLCO Register.
Read: Accounting profit + permanent differences − NOLCO used = taxable income, printed step by step; NOLCO
schedule flags expiry this year/expired; unclassified tax lines are exceptions, never zero.
Failure remedy: Enter permanent differences with support; record NOLCO usages and carry-forward years;
resolve tax classification exceptions; the provision is indicative only and never a tax position.

## R23 Provision for doubtful accounts worksheet
What it answers: proposed allowance from aging buckets and a versioned rate table.
Menu: Financial Reports → Doubtful Accounts Worksheet; Allowance Rate Tables.
Read: Worksheet total equals the sum of bucket provisions; rate table version and every override with
reason and approver are printed.
Failure remedy: Every override needs a reason and an approver; check bucket bases against AR aging; create
a new rate table version rather than editing history, then Generate.

## R24 Prior-period adjustment register
What it answers: prior-period adjustments and closed-year retained earnings without a closing journal entry.
Menu: Financial Reports → Prior-Period Adjustments; Closed Years.
Read: Register total = SCE restatement column = balance sheet movement not routed through P&L; closed year
register records the closed-year end.
Failure remedy: Link each adjustment to a posted journal entry dated inside the affected period; review the
closed-year register; re-run the SCE.

## R25 Close certificate and locked-period evidence pack
What it answers: a provable snapshot of the close: trial balance hash, checklist result, lock dates, signer.
Menu: Financial Reports → Close Console, Close Checklists, Flux Review Sheet, Close Certificates, Statements Pack.
Read: The console shows checklist state, failing assertions (one click to the checklist), and report links.
The flux sheet blocks sign-off while a mover above the company threshold has no named cause. The certificate
stores the trial balance hash, checklist snapshot and the lock dates the approver had set; after issue it
cannot be edited or deleted. Verify hash re-runs the trial balance and compares.
Failure remedy: Complete checklist steps with evidence (failing assertions need a named accepted exception);
fix the cause and re-evaluate; explain flux movers; issue the certificate only when the checklist has no open
steps or failing assertions. Set lock dates yourself in Odoo; the module never sets them.
