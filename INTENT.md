# Intent contract: odoo_financial_reports

Purpose: give an Odoo 19 Community company the financial statements, closing schedules and
Philippine statutory filings it needs to close a period and run its books, using posted accounting data
already in Odoo, with every figure able to state what it ties to.

Users and jobs:
- The owner needs to read the business position and performance each month, so that decisions are based on
  the ledger rather than a spreadsheet rebuilt by hand.
- The bookkeeper needs the closing schedules (prepaids, accruals, fixed assets, tax, subledger ties), so
  that a period can be closed on evidence instead of judgement.
- The taxpayer needs the BIR forms and DAT files (2307, QAP, SAWT, SLSP, 2550Q, 0619-E, 1604-E) produced
  from the same posted data, so that a filing agrees with the books.
- An accountant needs to adapt a statement's layout without code (rows, columns, period, comparatives), so
  that two engagements' preferences do not need two releases, and a custom layout still ties to the ledger.

Non-goals (binding):
- NG1: No publication on the Odoo Apps Store and no sale. Distribution is through the public GitHub repository.
- NG2: No core patch of Odoo or of `l10n_ph`. Addon only.
- NG3: No force-balancing: no plug into suspense, retained earnings, rounding or a balancing account.
- NG4: No filing, eSubmission or tax position. The module generates files; the taxpayer files.
- NG5: No accounting policy decision by software: allocations, depreciation lives, thresholds and tolerances
  are configuration or approver input.
- NG6: No payroll alphalists (no payroll module), no intercompany mirror entries before entity 2 exists.
- NG7: No support for a second Odoo major in v1. One module version per Odoo major.
- NG8: Foreign-currency revaluation is deferred for the local-currency scope; no FX revaluation wizard or
  posting action is exposed until foreign-currency reporting is reintroduced.

Invariants (testable, never regress):
- INV1: Every report prints its tie target and the difference to 0.01 PHP; a failed tie blocks export.
- INV2: As-of versus for-the-period is derived from `account.account.account_type`, never a hardcoded
  account list, and no report references an account code or database id for classification.
- INV3: Posted only by default, with a visible count of excluded draft documents; drafts are never silently
  dropped.
- INV4: Reports never write accounting data. Registers write only their own rows and their source link.
- INV5: Money arithmetic uses decimal types and an explicit currency; rounding is presented, not absorbed.
- INV6: Multi-company data never appears in a single-company report; every query filters by company.
- INV7: No network call at install time and none during tests; tests use synthetic fixtures only.
- INV8: A stored export hash reproduces on re-render; re-running an export never mutates a prior run.
- INV9: A report definition can never originate an amount; it selects, orders, signs and presents ledger
  amounts only, and a formula may reference only rows it declares.
- INV10: A statutory statement definition is immutable from the UI. A clone loses the statutory flag, prints
  a CUSTOM banner, and cannot reuse the statutory file name, statement code, or claim audited or filed
  status.
- INV11: An account with activity in the period that no row selects appears in the unassigned set; a
  statutory definition refuses to export while it is non-empty, and an explicit exclusion is a stored entry
  that prints on the face.
- INV12: A prior-period comparative carries a fingerprint of the ledger population it was drawn from; if
  that population changes after an issued export, the comparative is recomputed, labelled restated, and
  reissue requires acknowledgement.

Acceptance criteria (numbered, observable):
- AC1: Given a clean Odoo 19 Community database, when the module is installed with no configuration, then
  install succeeds, no menu is broken and no network call is made.
- AC2: Given report options for a company and period, when any report runs, then the result states its date
  scope and excludes drafts with a printed count (INV3).
- AC3: Given a balance-sheet account and an income account, when the period mode is derived, then the first
  is as-of and the second for-the-period (INV2).
- AC4: Given an assertion whose figures differ by 0.01 PHP, when it is evaluated, then it fails and names
  the tie target and the difference (INV1).
- AC5: Given a company with posted data, when the trial balance is certified, then total debits equal total
  credits, assets = liabilities + equity + result, and a reproducible hash is stored (R14).
- AC6: Given AR/AP balances, when the aging and open items reports run, then bucket totals equal the GL
  control balance, a missing maturity lands in its own bucket, and contra balances are shown separately, not
  netted (R05, R06).
- AC7: Given a period with income and expense, when the income statement runs, then net income equals the
  balance sheet movement in the current-year result and the cash flow bottom line (R15).
- AC8: Given a period with bank movement, when the balance sheet runs, then A = L + E at each column date and
  each line traces to an account type range (R16).
- AC9: Given liquidity movements in a period, when the cash flow runs, then every liquidity line is allocated
  exactly once, net change equals closing minus opening cash, and investing shows gross additions rather
  than the net movement of fixed-asset accounts (R17).
- AC10: Given posted equity movements, when the SCE runs, then the closing column equals the balance sheet
  equity lines and every row traces to a posted entry (R18).
- AC11: Given a period closed in two independent sources, when the cross-tie suite runs, then the four
  statements agree and a deliberately inconsistent scenario fails at least one tie (R15–R18).
- AC12: Given a real account movement, when the flux review runs, then a mover above the configured threshold
  without a named cause blocks sign-off (R25 companion).
- AC13: Given a prepaid or accrued item, when the register releases it, then register balance equals the GL
  account, the release is monthly, and a supplier advance is refused (R10).
- AC14: Given billed-ahead services, when the deferred revenue register runs, then register balance equals
  the contract liability accounts and releases equal recognised revenue (R11).
- AC15: Given a loan schedule, when interest accrues, then accrued interest equals schedule interest and the
  liability movement equals principal repaid (R12).
- AC16: Given the local-currency scope, when the module is installed, then no FX revaluation wizard, menu,
  or posting action is exposed (NG8); the deferred FX schedule can return only through an approved scope change.
- AC17: Given a correction to a prior period, when it is recorded, then it appears in the SCE restatement
  column and is not netted through the P&L, and a closed year contributes its closing entry once (R24).
- AC18: Given an aging-driven allowance, when the doubtful debt worksheet runs, then the rate table version
  and every override with reason and approver are printed (R23).
- AC19: Given an asset addition, disposal and full-month charge, when the roll-forward runs, then per-asset
  charge equals posted depreciation equals the accumulated depreciation movement (R09).
- AC20: Given a bank journal with a statement, when the reconciliation status runs, then GL liquidity equals
  the statement ending balance, suspense is asserted zero, and residual items are aged (R02).
- AC21: Given a supplier advance and an accrual, when the subledger tie-out runs, then residual per partner
  equals the GL control account and contra balances are shown separately (R04).
- AC22: Given goods received and not yet invoiced, when the completeness report runs, then the line listing
  sums to the interim receiving account or accrues to zero with the entry named (R01).
- AC23: Given an invoice whose invoice date, posting date and delivery date disagree, when the cut-off report
  runs, then one exception row is produced per document (R03).
- AC24: Given stock and cost of sales in a period, when the reconciliation runs, then stock at cost equals
  the GL inventory balance by category and opening + purchases - closing = posted COGS (R07, R08).
- AC25: Given a quarter with VAT and withholding, when the VAT summary runs, then output and input VAT split
  by classification tie to the tax lines, and the withholding schedule by ATC equals the withholding payable
  movement (R19, R20).
- AC26: Given posted invoices, when the sales and purchase books run, then document totals tie to the
  registers and series gaps are listed and explained (R21).
- AC27: Given accounting profit and NOLCO, when the tax provision runs, then profit + permanent differences
  - NOLCO used = taxable income, and NOLCO expiry is flagged (R22).
- AC28: Given a filing period, when the taxpayer profile is missing, then every filing export is blocked and
  names what is missing; when a TIN is malformed, then rule TIN-001 blocks with the partner named (F01–F08).
- AC29: Given posted withholding, when 2307 and QAP are produced, then 2307 total per ATC equals QAP total
  equals the withholding payable movement; given posted sales, when SLSP sales and 2550Q are produced, then
  SLSP totals equal 2550Q output VAT (F01, F02, F04, F06).
- AC30: Given posted invoices with WHT to customers, when SAWT is produced, then SAWT total equals creditable
  withholding; given a quarter of purchases, when SLSP purchases and 1604-E are produced, then totals tie to
  the purchase tax lines and to the alphalist respectively (F03, F05, F08).
- AC31: Given a schema version change, when a DAT is rendered, then the column order comes from schema data
  and the round-trip read-back matches the dataset, or the export blocks (F01–F08).
- AC32: Given a locked quarter, when the export is re-run, then version 2 is created and version 1 survives
  with its hash (INV8).
- AC33: Given every close, when the close checklist and certificate run, then each step shows pass or a named
  accepted exception, the certificate references a reproducing hash, and the module never sets a lock date
  (R25).
- AC34: Given two companies, when any report runs, then only the selected company's data appears (INV6).
- AC35: Given a custom definition selecting accounts, when its preview runs, then each selected account
  contributes to one row, and the unassigned set lists the active accounts that no row selects (INV11).
- AC36: Given a row formula referencing an undeclared or circular row key, when the definition is
  validated, then it is refused and the row is named.
- AC37: Given a shipped statutory definition, when a user tries to edit it, then the form refuses and the
  only path is cloning to a custom report carrying the CUSTOM banner and a non-statutory file name (INV10).
- AC38: Given an issued export, when the definition later changes, then the export log reproduces the
  version, its hash and the figures as issued; nothing edits a version in place.
- AC39: Given a management report with a partner or analytic filter, when it prints, then the face states
  the scope and header level totals and the tie is to the filtered population.
- AC40: Given a report run including drafts, when the draft option is used, then the count and value of
  drafts are shown, and a statutory definition rejects the option.
- AC41: Given whole-peso presentation, when the statement prints, then amounts are summed unrounded and
  rounded at display with the rounding note, and no plug row exists.

Surfaces that must not change without explicit approval:
- Model names: `report.financial.options`, `report.assertion`, register models, `l10n_ph.taxpayer.profile`,
  `l10n_ph.export.schema`, `l10n_ph.export.run`.
- The assertion contract: every report prints tie target and difference to 0.01.
- Field names on `res.partner` contributed by `l10n_ph` (we consume them, we do not redefine them).
- Export schema table layout once a filing has been exported and filed.

Explicitly out of scope for the current milestone:
- All product code (M1–M7), including the report builder specified in `docs/SPEC-report-builder.md`.
- Second entity live data. Tracked in M5-02.
- BIR submission, e-filing and tax positions (NG4).

Known risks and how they are contained:
- Template migration assumptions -> baseline dump and hash (M0-03) before any statement work.
- Chart drift if accounts are renamed -> classification by account_type and account.group, assertion fails
  loudly (INV2).
- A figure that ties due to a shared bug -> cross-tie between independent sources (AC11).
- A BIR layout that parses but is rejected -> schema as data, round-trip read-back, one manual pass through
  the official BIR module before the first live filing (AC31).
- Second entity uses a different chart -> synthetic second company in tests (AC34, M5-02).

Last reviewed: 2026-12-15 by the maintainer (confirmed in writing on 2026-12-15). Amended the same day with
the custom report builder criteria (AC35–AC41, INV9–INV12) at the maintainer's request.
