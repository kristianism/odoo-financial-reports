# Odoo Financial Reports — build plan

Status: implemented. Plan dated 2026-12-15.
Owner: the repository maintainers. Accounting scope reviewed on 2026-12-15.

## 1. Purpose and boundary

Give an Odoo 19 Community company the reports and schedules needed to close an accounting
period and to read the business's financial position without an Enterprise subscription.

This is an open-source module. It is not published on the Odoo Apps Store, not sold, and not bound
by the store's rule against duplicating Enterprise functionality. It is intended for an organisation's own books.

Boundaries:

- Management and close discipline first, PH statutory filings second. The module produces the BIR forms
  and DAT files from posted data; submission stays with the taxpayer through eBIRForms and eSubmission.
  The audited statements remain the auditor's.
- No core patches. Everything is an addon depending on `account`, `l10n_ph`, and, where reused,
  `account_financial_report` and `mis_builder`.
- No force-balancing. A difference is reported as a difference, never plugged into suspense, retained
  earnings or a rounding line.

## 2. What already exists (verified 2026-11-26, read-only)

| Component | Version | What it gives |
|---|---|---|
| `account` | 19.0.1.4 | journal items, `account.account.account_type`, `include_initial_balance`, `account.group` prefix groups, lock date fields on `res.company` |
| `l10n_ph` | 19.0.1.1 | PH chart, PH taxes with ATC, `l10n_account_withholding_tax`, BIR 2307 wizard, 2550Q `account.report` definition (inert without Enterprise) |
| `account_financial_report` (OCA) | 19.0.0.0.19 | General Ledger, Trial Balance, Journal Ledger, Aged Partner Balance, Open Items, VAT report, all with XLSX |
| `mis_builder` (OCA) | 19.0.1.2.0 | `mis.report` templates, PDF and XLSX report actions, comparatives, drill-down |
| `account_asset_management` (OCA) | 19.0 branch | `account.asset`, `account.asset.line`, `account.asset.profile`, asset report wizard with XLSX |
| `report_xlsx` (OCA) | 19.0 branch | XLSX writer |
| Not required | — | `account_reports` and `l10n_ph_reports` (Enterprise). Community's `account.report` is a definition schema with no computation engine and no client action component. |

The module does not depend on `mis_builder`; ADR 0005 explains why the statements are native reports.

## 3. Architecture decision

Reuse, wrap, build: rebuild nothing that OCA already does well, and write everything the statements and
builder need. ADR 0005 replaces an earlier plan to put the statements on `mis_builder` templates.

**Reuse as-is and certify.** Trial balance, general ledger, journal ledger, aged partner balance, open
items. The plugin adds an assertion line and a certification action, not a second copy.

**Statements as native reports.** Income statement, balance sheet, statement of changes in equity, cash
flow (indirect) and the executive summary are native definitions rendered to QWeb PDF and XLSX, with an
interactive Odoo view later if the workflow calls for one. Definitions ship as module data; the report
builder edits clones. `mis_builder` is not a dependency; it stays installed for ad-hoc management reports
and is otherwise left alone.

**Build the report builder with them:** a definition model an accountant can edit, covering account
selection, period filters, column definitions, comparative columns, formulas and saved or shared layouts,
with the guardrails in the capability model from the finance consult.

**Build the parts OCA does not cover:**

- row-per-item registers (prepaid and accrual, deferred revenue, loans, prior-period adjustments,
  doubtful debt worksheet, closed years);
- read-only reconciliation queries (bank recon status, subledger tie-out, GRNI and missing bills, cut-off
  exceptions, inventory valuation, COGS reconciliation, VAT summary, WHT schedules, sales and purchase
  books, FX revaluation);
- the counterparty-classified cash flow engine, which produces both the indirect statement and a direct
  validation from one dataset;
- the assertion layer and the close console.

## 4. Module layout

One module, `odoo_financial_reports`, in `odoo_financial_reports/` under the repo root. Internal packages:

```
odoo_financial_reports/
  engine/        options contract, balance service, currency and rounding
  assertions/    assertion model, evaluation, report panel
  registers/     register base and the six registers
  reports/       read-only query reports and their XLSX/PDF views
  statements/    native statement definitions (data records), computation, QWeb and XLSX templates, wizard
  builder/       report definition builder: layouts, columns, filters, save and share
  close/         close checklist, certificate, flux review, console
  ph/            PH statutory filings: 2307, QAP, SAWT, SLSP, 2550Q, 0619-E, 1601-EQ, 1604-E
  ph/export/     declarative export schemas, generic renderer, round-trip read-back
  data/          menus, groups, seeded reports
  tests/         one test module per slice, synthetic fixtures only
```

Split trigger: if any package passes roughly 3,000 lines, or needs independent install on another
database, it becomes its own module. Do not split speculatively.

## 5. The engine contract

Every report in the module, whether a statement definition or a register, honours these ten clauses. A
report that cannot state what it ties to does not ship.

1. Company scope is explicit; multi-company is filtered at query level, not in the view.
2. Date scope is explicit and printed: period start and end, comparative start and end.
3. As-of versus for-the-period is derived from `account.account.account_type`, never a hard-coded list.
   Balance sheet types are as-of; income and expense types are for the period.
4. Posted only by default, with a visible count of excluded draft documents. Never silently drop drafts.
5. Functional currency PHP; amounts computed in `Decimal`; rounding is presented in a printed line, never
   absorbed.
6. Deterministic row ordering, stable across runs.
7. Drill-down from any figure to the `account.move.line` rows behind it.
8. XLSX export on every report; PDF where a signed or filed copy is expected.
9. A printed assertion line: what the figure ties to, and the difference, to 0.01 PHP.
10. No writes to accounting data. Reports read. Registers write only their own rows and the source link.

## 6. Report catalogue

`Source`: **OCA** = wrap and certify existing; **BUILD** = new code.
`M` = milestone that delivers it.

| ID | Report | Source | M | Acceptance test |
|---|---|---|---|---|
| R01 | Received / billed completeness (GRNI, missing bills) | BUILD | 3 | Per-line listing sums to the interim receiving account balance, or to zero with the accrual entry named |
| R02 | Bank reconciliation status and unreconciled items | BUILD | 3 | GL liquidity = statement `balance_end_real` per journal; unreconciled count 0; suspense 0.00; every residual item aged and owned |
| R03 | Cut-off and accrual exceptions | BUILD | 3 | Every exception row explained or reclassified; count reaches zero before lock |
| R04 | Subledger tie-out panel | BUILD | 3 | Residual sum per control account = GL balance, difference 0.00, per account |
| R05 | AR and AP aging | OCA | 1 | Bucket total = GL balance; no document in two buckets; missing maturity in its own bucket |
| R06 | Open items (document level) | OCA | 1 | Count and total reconcile to aging; contra balances shown separately, never netted |
| R07 | Inventory valuation reconciliation | BUILD | 3 | Stock at cost = GL inventory, difference 0.00, by category; unposted moves listed |
| R08 | Cost of sales and gross margin reconciliation | BUILD | 3 | Opening + purchases − closing = posted COGS, difference 0.00; margin blank, never zero, where cost is unresolved |
| R09 | Depreciation schedule and fixed asset roll-forward | BUILD on OCA asset module | 3 | Per-asset charge sum = posted depreciation = accumulated depreciation movement; opening + additions − disposals − depreciation = closing, by class |
| R10 | Prepaid and accrued expense register | BUILD | 3 | Register balance per GL account = GL balance; every line carries a source document and a computed monthly release |
| R11 | Deferred revenue schedule | BUILD | 3 | Register balance = contract liability accounts; releases equal revenue recognised from deferral |
| R12 | Loan and interest register | BUILD | 3 | Accrued interest = schedule interest; liability movement = principal repaid; closing balance = GL |
| R13 | FX revaluation schedule | BUILD | 3 | Revalued balance = closing rate × foreign balance; unrealised difference = movement in the revaluation account; entry reversible and dated period end |
| R14 | Trial balance, general ledger, journal listings | OCA | 1 | TB balances; gate passes; TB hash stored at sign-off; GL and journal totals equal TB movement |
| R15 | Income statement | BUILD | 2 | Net income = BS movement in current-year result = CF bottom line |
| R16 | Balance sheet | BUILD | 2 | A = L + E at every column date; each line traces to a TB account range |
| R17 | Cash flow statement | BUILD | 2 | Net change = closing cash − opening cash, difference 0.00; every liquidity line allocated exactly once |
| R18 | Statement of changes in equity and equity roll-forward | BUILD | 2 | Closing column per class = BS equity lines; opening = prior audited closing; each row traced to a posted entry |
| R19 | VAT summary (output / input by classification) | BUILD | 3 | Output and input VAT split taxable / zero-rated / exempt tie line by line to the return; OCA VAT report cross-checks |
| R20 | Withholding tax schedules (2307 issued and received, 0619-E / 1601-EQ) | BUILD | 3 | WHT per ATC and partner = sum of ATC-tagged tax lines = WHT payable movement |
| R21 | Sales book and purchase book extract | BUILD | 3 | Document count and totals tie to invoice and bill registers; series gaps listed and explained |
| R22 | Tax provision, book-to-tax reconciliation, NOLCO | BUILD | 3 | Accounting profit + permanent differences − NOLCO used = taxable income; NOLCO schedule expiry-checked |
| R23 | Provision for doubtful accounts worksheet | BUILD | 3 | Worksheet total = proposed allowance; rate table version and every override with reason and approver printed |
| R24 | Prior-period adjustment register | BUILD | 3 | Register total = SCE restatement column = BS movement not routed through P&L |
| R25 | Close certificate and locked-period evidence pack | BUILD | 4 | Certificate references a TB hash that still reproduces; every checklist item shows pass or an accepted exception |
| F01 | BIR Form 2307, PDF and XLSX from one dataset | BUILD on `l10n_ph` | 6 | 2307 total per ATC = ATC-tagged withholding lines on posted payments = withholding payable movement |
| F02 | QAP (1601-EQ attachment) DAT | BUILD | 6 | QAP total = 2307 issued total = withholding payable movement for the quarter |
| F03 | SAWT DAT | BUILD | 6 | SAWT total = creditable withholding on customer invoices for the quarter |
| F04 | SLSP sales DAT | BUILD | 6 | VATable + zero-rated + exempt + VAT = sales tax lines = 2550Q output VAT |
| F05 | SLSP purchases DAT, threshold-driven | BUILD | 6 | Purchase totals = purchase tax lines; threshold applied from configuration |
| F06 | 2550Q worksheet, BIR-format PDF, tie to SLSP | BUILD | 6 | Output VAT − input VAT − carry-forward = VAT payable movement; every tax line classified |
| F07 | 0619-E and 1601-EQ schedule | BUILD | 6 | Schedule total per ATC = withholding payable movement for the month and the quarter |
| F08 | 1604-E annual alphalist | BUILD | 6 | Annual total per payee and ATC = 1601-EQ filings and withholding payable movement |

## 7. Milestones and slices

Each slice is one GitHub issue with its own acceptance criteria. Order is load-bearing; a slice starts
only when its dependencies are closed.

### M0 Foundation — no product behaviour

| Slice | Work | Depends on |
|---|---|---|
| M0-01 | `INTENT.md`: purpose, non-goals, invariants, numbered acceptance criteria for the whole module | — |
| M0-02 | Module skeleton, manifest, LICENSE, README, CI (lint, test), headless Odoo test harness against a throwaway database | — |
| M0-03 | Baseline evidence: dump the eight templates, hash the current trial balance, reproduce the cash flow investing defect numerically | M0-02 |
| M0-04 | Decision records: statements on `mis_builder` (superseded by ADR 0005), retained-earnings carry-over (no automatic closing entries), as-of derivation from `account_type`, no force-balancing | — |

### M1 Trust layer — the period can be closed on evidence

| Slice | Work | Delivers | Depends on |
|---|---|---|---|
| M1-01 | Shared report options contract and balance service: opening, movement, closing by account type and group, posted-only with draft count, multi-company, rounding | clause 1–6, 9 of §5 | M0-02 |
| M1-02 | Assertion framework: `report.assertion` model, pass/fail evaluation, report-side panel, tie target printed | clause 9 | M1-01 |
| M1-03 | Certify R14 TB, GL and journal listings; add prior-year columns; store the TB hash | R14 | M1-01, M1-02 |
| M1-04 | Certify R05 aging and R06 open items; missing-maturity bucket; contra balances shown separately | R05, R06 | M1-02 |

### M2 Statements

| Slice | Work | Delivers | Depends on |
|---|---|---|---|
| M2-01 | Income statement as a native statement definition rendered to QWeb PDF and XLSX, with MTD, YTD and prior-year columns, draft count and tie assertion | R15 | M1-01 |
| M2-02 | Balance sheet as a native definition with comparatives, computed current-year result, share capital and retained earnings split | R16 | M2-01 |
| M2-03 | Counterparty-classified cash flow engine (liquidity lines allocated across counterpart lines by account type plus override tag), indirect presentation to PDF/XLSX and direct validation | R17 | M1-01 |
| M2-04 | Statement of changes in equity from posted equity movements plus the net income line, restated-opening column, native rendering | R18 | M2-02, M3-05 |
| M2-05 | Cross-tie suite: net income IS = BS movement = CF bottom line; CF change = closing − opening cash; SCE closing = BS equity | R15–R18 | M2-03, M2-04 |

### M3 Schedules and registers

| Slice | Work | Delivers | Depends on |
|---|---|---|---|
| M3-01 | Register base model (company, source document link, schedule, computed tie to GL account) and the prepaid / accrual register | R10 | M1-01 |
| M3-02 | Deferred revenue register | R11 | M3-01 |
| M3-03 | Loan and interest register | R12 | M3-01 |
| M3-04 | FX revaluation schedule | R13 | M1-01 |
| M3-05 | Prior-period adjustment register and closed-years register | R24 | M3-01 |
| M3-06 | Doubtful debt worksheet: aging-driven, rate table version, overrides with reason and approver | R23 | M1-04 |
| M3-07 | Fixed asset roll-forward extending `account_asset_management`: opening, additions, disposals, depreciation, closing by class | R09 | M1-01 |
| M3-08 | Bank reconciliation status, unreconciled items with ageing, and the subledger tie-out panel | R02, R04 | M1-01 |
| M3-09 | GRNI, missing bills and cut-off exception list | R01, R03 | M1-01 |
| M3-10 | Inventory valuation reconciliation and COGS / gross margin reconciliation | R07, R08 | M1-01 |
| M3-11 | VAT summary, withholding tax schedules and sales / purchase books | R19, R20, R21 | M1-01 |
| M3-12 | Tax provision, book-to-tax reconciliation and NOLCO register | R22 | M1-01 |

### M4 Close console

| Slice | Work | Delivers | Depends on |
|---|---|---|---|
| M4-01 | Close checklist per period with assertion-driven pass/fail and named evidence per step | — | M1-02, M2-05 |
| M4-02 | Close certificate: TB hash, checklist result, lock dates, sign-off identity; immutable snapshot | R25 | M4-01 |
| M4-03 | Flux review sheet with a parameterised threshold; unexplained movers block sign-off | — | M1-01 |
| M4-04 | Close console UI: menu, per-period list, drill-down to the failing assertion | — | M4-01, M4-02, M4-03 |

### M5 Release and hardening

| Slice | Work | Depends on |
|---|---|---|
| M5-01 | One-click statements pack: PDF and XLSX bundle with comparatives, SCE and certificate cover | M2-05, M4-02 |
| M5-02 | Multi-entity proof: chart-independent mapping, company scoping audit, second synthetic company in tests | M3-12 |
| M5-03 | Performance and volume test on 100k+ journal items; upgrade and data-migration test | M5-02 |
| M5-04 | Operator documentation, closing runbook, acceptance run against a disposable copy of the production database | M5-01 |

### M6 PH statutory filings

One module, one repository. The PH filings are the `ph/` package of `odoo_financial_reports`, not a second
product. They consume the VAT and withholding data layer built in M3-11 and the assertion engine in M1-02.
Full requirement detail: `docs/SPEC-l10n-ph-statutory-reports.md`.

| Slice | Work | Delivers | Depends on |
|---|---|---|---|
| M6-01 | Taxpayer profile per company, TIN and branch validation, BIR name sanitisation, exception model | — | M1-02 |
| M6-02 | Declarative export schema model and generic renderer with round-trip read-back of the rendered file | — | M1-02 |
| M6-03 | BIR Form 2307 as PDF and XLSX from one dataset, extending the Community `l10n_ph` wizard data | F01 | M6-01, M6-02, M3-11 |
| M6-04 | QAP DAT | F02 | M6-03 |
| M6-05 | SAWT DAT | F03 | M6-01, M6-02, M3-11 |
| M6-06 | SLSP sales DAT | F04 | M6-02, M3-11 |
| M6-07 | SLSP purchases DAT with the threshold as configuration | F05 | M6-06 |
| M6-08 | 2550Q worksheet, BIR-format PDF, and the tie to SLSP | F06 | M6-06, M3-11 |
| M6-09 | 0619-E and 1601-EQ schedule | F07 | M6-03 |
| M6-10 | 1604-E annual alphalist | F08 | M6-04 |
| M6-11 | Export run record: versioning, file hash, quarter lock, tamper-evident history | — | M6-02 |
| M6-12 | Cross-quarter carry-forward of excess input VAT and credits, prior-version comparison | — | M6-08, M6-11 |
| M6-13 | Reconciliation dashboard and control-total gate in the UI | — | M6-03, M6-04, M6-05, M6-06, M6-08, M6-11 |

### M7 Report builder

Layout flexibility for accountants, in the spirit of Xero's custom report builder. A definition selects,
orders, signs and presents ledger amounts; it never originates them. Full capability model, guardrails and
governance: `docs/SPEC-report-builder.md`. The build order below follows the finance consult: query
service, definition model and version log first, then the tie-out engine, then the layout features that
sit on top.

| Slice | Work | Delivers | Depends on |
|---|---|---|---|
| M7-01 | Definition model: company, owner, visibility (`private`/`shared`/`standard`), `is_statutory`, version and content hash; roles for administrator, editor, viewer | — | M1-01 |
| M7-02 | Row model and resolver: explicit accounts, account groups, account-type assignment, sequence, section, display sign, subtotal over declared row keys; per-row amounts plus the unassigned set per column | — | M7-01 |
| M7-03 | Column model: `as_of` and `movement` with explicit dates, anchor period from the company fiscal year, derived prior-year column, column sanity validation | — | M7-01 |
| M7-04 | Tie-out engine for custom definitions: completeness, uniqueness, formula validity, articulation, unassigned set, refusal on any non-zero; blocks preview-as-final and both exports | — | M1-02, M7-02, M7-03 |
| M7-05 | Locked statutory definitions for the income statement and balance sheet plus clone-to-custom: CUSTOM marker, banner, no statutory code reuse, compare-with-statutory action | — | M7-01, M2-02 |
| M7-06 | Preview, QWeb PDF, XLSX with a tie sheet, export log, definition version and short hash in the header, snapshot taken with the ledger read | — | M7-04 |
| M7-07 | Zero-row hiding that respects comparatives and notes; centavo precision with optional whole-peso sum-then-round and rounding disclosure | — | M7-02 |
| M7-08 | v1.1: prior-period comparative, variance and percent change with zero-base handling, exclusion register with printed list, notes and header rows, grouping tags, management-only partner and analytic filters with scope disclosure, publish and share within a company, style template split | — | M7-06 |
| M7-09 | v1.5: opening, movement and closing column semantics for the statement of changes in equity; equity movement rows from non-P&L movements; indirect cash flow sections with the closing-cash tie; multi-range columns; budget column only with a declared budget source | — | M7-08, M2-04 |

## 8. Policy decisions that must be recorded before coding

These change the numbers, so they are configuration and documentation, not code constants.

- **Retained earnings carry-over.** No automatic closing entries. The open year's result is computed as
  income minus expense for that year; a year flagged closed in the closed-years register contributes its
  closing entry once, in a dedicated journal excluded from the P&L.
- **Depreciation convention.** Monthly charge = (cost − salvage) / life in months; first charge in the
  month of the in-service date, full month; no charge in the month of disposal. Read from the asset
  record; never hard-code a capitalisation threshold.
- **Prepayment amortisation.** Straight line over the service period, first charge in the month the period
  starts, residue at contract end to expense. Supplier advances are receivables and are never amortised.
- **Unreconciled bank items.** The close requires GL liquidity = statement ending balance. Residual items
  stay itemised and aged; post-dated cheques are not cash; suspense must be zero at lock.
- **Comparatives and restatement.** Comparatives are immutable once issued. Corrections pass through the
  prior-period adjustment register and print as as-previously-reported / restatement / restated.
- **Rounding.** Two decimals stored, whole pesos presented with a printed rounding line; never absorbed.
- **Cash flow.** Counterparty-classified from liquidity lines; indirect presentation in the statements,
  direct view as validation. Cash and cash equivalents are a configured set of accounts, not a type test.
- **Tolerances.** Arithmetic ties at 0.01 PHP. Flux threshold supplied per entity.

Software must not decide: accounting policy elections, tax treatment of an unresolved item (it must
surface as an exception, never as a silent zero), estimates and provisions, going-concern and impairment
judgements, and anything the external auditor signs.

## 9. Out of scope

BIR submission and e-filing: the module generates forms and DAT files, the taxpayer submits them. Tax
positions. Payroll alphalists (no payroll module). Intercompany mirror entries (built as company scoping
only, until entity 2 exists). Budget versus actual and daily cash position (useful, and `mis_budget.by.account`
already exists). Odoo Apps Store publication.

## 10. Risks

| Risk | Containment |
|---|---|
| Statement lines drift from the chart when accounts are renamed | Reference accounts by `account_type` and `account.group`, not by code or ID; the balance assertion fails loudly instead of drifting |
| A figure ties only because both sides share the same bug | Cross-tie between independent sources: IS against BS movement, CF against cash movement, register against GL |
| Statement layout work sprawls across four statements | one definition model and one renderer; M2-01 proves the shape on the income statement before the other three follow |
| Migration-era templates carry hidden assumptions | statement values are validated by ledger ties and the cross-tie suite instead of template definitions |
| Second entity uses a different chart | M5-02 proves it with a synthetic second company before the second entity goes live |
| Reports used as the book of record without review | Close certificate requires an approver; the module never sets a lock date itself |

## 11. Definition of done

A milestone is done when its slices are closed, every acceptance criterion in its slices has a test that
failed first and passes now, the suite runs headless, and the operator steps are written down. A report is
done when it prints what it ties to and the difference is 0.00.
