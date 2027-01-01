# Specification: custom financial report builder

Owner: the repository maintainers. Specification dated 2026-12-15. Status: implemented.
Companion to `docs/PLAN.md` and `docs/SPEC-l10n-ph-statutory-reports.md`.

## 1. What it is

A builder where an accountant adjusts how a statement is laid out without touching code: which accounts
appear in which row, in what order, under which heading; which period and which columns the report shows;
and which comparative columns sit beside the current figures. It is inspired by Xero's custom report
builder. It is not a BI tool, and it does not write to the ledger: a definition selects, orders, signs and
presents amounts the ledger query already returns.

Every capability is an explicit setting stored on the definition record. No behaviour is implied by the
renderer.

## 2. Capability model

### 2.1 Rows

- **Account selection.** Explicit account IDs, account groups, account type assignment, and a computed set
  ("accounts of type X with activity"). Three-tier resolution: account type assigns the section; explicit
  account IDs drive exceptions and residual lines; account groups provide management subtotals only, since
  they match code prefixes and a renumbering moves a balance. Exclusion beats inclusion. An account may
  belong to at most one data row. Rows bind to IDs, never to code strings.
- **Ordering.** Explicit sequence per statement; drag-and-drop writes the sequence, it never reorders
  implicitly.
- **Computed rows and subtotals.** A declarative expression over declared row keys: add, subtract, unary
  negate, sum of declared rows; division returns blank on a zero denominator. Totals are recomputed server
  side at render, never trusted from save. No free-form expressions, no eval, no SQL, no ORM in a formula.
- **Sign convention.** Raw signed balance stored internally (`debit - credit`). Display sign is applied by
  section: revenue is negative-multiplied, liabilities and equity positive; contra accounts take a negative
  contribution rather than a flipped sign. Tie-out always uses raw signs.
- **Hidden zero rows.** Default: hide a row only when every displayed column is zero within half a centavo,
  the row has no movement in any column window, and no note or comparative refers to it. Hidden rows remain
  in the tie-out.

### 2.2 Columns and periods

- **Column semantics.** `as_of` (balance at a date), `movement` (over a range), and for the statement of
  changes in equity an explicit opening plus movement plus closing triple. A column never switches
  semantics by row; stock and flow columns never add together.
- **Ranges.** An anchor period taken from the company's fiscal-year configuration. Relative columns derive
  from the anchor (year start, quarter, month, prior year); literal start and end dates are allowed but
  printed with their exact dates. Bounds are inclusive; start cannot follow end.
- **Comparatives.** Prior period (same length, immediately preceding, not crossing the fiscal-year boundary
  unless labelled), prior year (same relative dates minus one), variance, percent change, and programme
  budget only when a declared budget source exists. Percent change is blank when the base is zero or the
  sign reverses. A comparative whose source period holds no data is flagged, not printed as zero.
- **Period filter.** Report-level anchor; column specifications may pin their own range. The exact period
  and basis are printed in the header.
- **State filter.** One state per report run, report-level, posted only by default. Drafts are permitted
  on a management definition and printed as "includes unposted"; a statutory definition rejects the option
  entirely. The report also states how many drafts and what value sit in the period.
- **Company filter.** Single company, forced from the definition and the user's allowed company.
  Multi-company consolidation without elimination is out of scope.
- **Partner, analytic, journal filters.** Management definitions only. Analytic filters select whole
  journal items whose distribution names the analytic account; they do not allocate percentage shares, so
  the filtered sum need not equal a ledger control total, and the scope is printed on the face.
- **Currency.** Company currency only in v1; amounts are already translated by Odoo. A presentation-currency
  column needs its own rate source and is out of scope.
- **Rounding.** Computed in `Decimal`, presented in centavos by default. Whole-peso display sums unrounded
  and rounds only displayed values, with the footnote "Figures are rounded and may not add." Half a
  centavo of float artifact is zero; a real 0.01 is never rounded away.

### 2.3 Presentation

- **Row style.** Indentation, bold, underline, header rows, blank rows, notes and page breaks derived from
  row kind, not hand-painted per cell. Statutory house style is fixed.
- **Document.** Company legal name, TIN, title, exact period, currency, rounding, framework and basis note,
  preparation, signatories, page x of y. Header and footer come from a style template separate from the
  definition, so a layout clone is not needed for a logo.
- **Saving, cloning, sharing.** The definition is a record with company, owner, visibility and an
  `is_statutory` flag. Private, shared to a group within the company, or standard. Clone creates a record
  owned by the cloner. A published standard is never edited in place; a change is a new version. Archive
  replaces delete once a definition is referenced by an export.
- **Output.** Preview, QWeb PDF, and XLSX whose formulas live only on a separate tie sheet; the file name
  carries entity, statement, period and version. CSV, scheduled email and streaming are out of scope.

## 3. Guardrails every definition must pass

The ledger is the only source of figures. One query service returns both the mapped row amounts and the
ledger control totals for the same population, so the tie-out compares two views of one population.

1. **Completeness.** Per value column, the ledger total for the declared scope minus the sum of all rows
   must be 0.00 PHP after quantising to centavos.
2. **Uniqueness.** No account contributes to two data rows; a subtotal references only data rows.
3. **Formula validity.** Keys exist, no self or circular reference, no division by a possibly-zero
   denominator, recomputed at render.
4. **Articulation.** Balance sheet assets = liabilities + equity with the current-year result included;
   cash flow closing cash = balance sheet cash; equity statement closing = balance sheet equity; net
   income = movement in retained earnings plus dividends, or the difference is reported.
5. **Draft disclosure.** A posted-only report states the count and value of drafts excluded; a report with
   drafts on its face says so.
6. **Scope disclosure.** A filtered management report ties to its filtered population and prints the scope.
7. **Column sanity.** `as_of` and `movement` never sum; literal date ranges validated; empty comparatives
   flagged.
8. **Currency and rate.** Company currency; missing rate is an exception, not a zero.
9. **Rounding disclosure.** Whole-peso output prints the note; no request that only a plug could satisfy.
10. **Freshness.** A definition snapshot and a ledger read are taken at the same moment.
11. **Lock-date awareness.** A period ending on or before the lock date must have zero drafts; a moved lock
    date is noted.

**Unassigned accounts are never silently dropped.** The resolver produces an unassigned set per column
(account, code, name, amount). When it is non-empty a statutory or published definition refuses the export.
A management definition may print an "Unassigned accounts" section, which cannot be suppressed while it is
non-empty. An explicit exclusion is a stored entry with a reason and appears on the printed face when the
account had activity.

**What the software must never let a layout do:** change or create a journal item; include drafts in a
statutory statement or hide that drafts exist; select rows by code string or by an "everything else"
bucket; compute a total from anything but declared rows; sign-flip in a way that changes the debit or
credit character for the tie; hide an active account without an exclusion record; apply partner or analytic
filters to a statutory statement; add a plug, suspense or rounding row; override currency or rounding per
row or column; export on a non-zero check, stale cache or unsaved edit; delete a version referenced by an
issued output; stamp "audited" or "filed".

## 4. Governance

- **Roles.** Report administrator (maintains the shipped statutory definitions and style templates; only a
  module upgrade changes a published one), editor (creates, clones and shares management definitions within
  a company), viewer (runs published and shared definitions).
- **Statutory versus management.** Separate records and separate outputs, not one record with a buried
  checkbox. A clone of a statutory definition loses the flag, gets a CUSTOM marker and prints "Management
  report, not the statutory financial statements" in its header; it cannot reuse the statutory file name or
  statement code. A "compare with statutory" action lists the line differences.
- **On every printed report.** Legal entity name and TIN, statement title, exact period, accounting basis
  (PFRS, posted journal items, PHP), definition name, version and short hash, custom or statutory marker,
  preparer, generated-at timestamp, rounding and currency, page x of y, and the audit status when not
  audited. "Audited" appears only when an authorised record names the auditor and the date.
- **Comparatives and restatement.** Comparatives are recomputed by applying the current definition to
  prior dates, and each comparative column stores a fingerprint of the prior-period ledger population. When
  that population changes after an issued export, the comparative is recomputed, labelled "restated", and
  the export requires acknowledgement and reissue. Material restatements offer the three-column form: as
  previously reported, adjustment, as restated. Prior-year figures are never hard-coded.

## 5. Versioning and audit trail

- A definition is immutable once used for an export. Each save creates a version with author, timestamp,
  parent, content hash and diff.
- Each export appends a log row: definition, version, hash, company, anchor period, column specifications,
  state filter, extra filters, rounding, user, timestamp, output hashes and tie-out result.
- Every published PDF and XLSX header carries the definition version and short hash.

## 6. Build order

**v1, the minimum useful and safe builder:** ledger query service with a single state/date/company filter
path and Decimal handling (M1-01 covers most of this); definition model with company, owner, visibility,
`is_statutory`, version and hash; row model; column model; tie-out engine with the unassigned set and
refusal; locked statutory definitions for the income statement and balance sheet plus clone-to-custom;
preview, QWeb PDF, XLSX with a tie sheet, export log; zero-row hiding; centavo precision with an optional
whole-peso presentation.

**v1.1:** prior-period comparative; variance and percent change with zero-base handling; exclusion register
with printed list; notes and header rows; grouping tags; management-only partner and analytic filters with
scope disclosure; publish and share within a company; style template split.

**v1.5:** opening, movement and closing column semantics for the statement of changes in equity; equity
movement rows from non-P&L movements; indirect cash flow sections with the mandatory closing-cash tie;
multi-range columns; budget column only with a declared budget source.

**Later:** restatement fingerprint and three-column form with acknowledged reissue; prior-period snapshot
pins; variance explanation notes; row-to-journal-item drill-down; multi-period schedule matrices.

**Explicitly declined:** free-form expressions or scripts; arbitrary pivot over non-account tables; account
creation from the builder; multi-company consolidation without eliminations; ledger corrections from a
report; BIR e-filing or XBRL; scheduled email delivery; real-time streaming; cell-level amount overrides;
balancing plugs; user-added statutory statement codes; audit or filing status set as a side effect of export.

## 7. What Finance flagged that the original request missed

- The tie-out has to be visible per row and column (which accounts a row selected, which accounts no row
  selected). "Refuse if not zero" without that tells the accountant something is wrong, not where.
- Current-year earnings on the balance sheet is a computed row from income and expense accounts; how it
  behaves after a fiscal-year close must be tested, not assumed.
- State is one setting per report run, never per column.
- Analytic filters are selectors, not allocations; a filtered total need not equal a control account.
- Whole-peso rounding cannot have rows that add to the total unless a plug exists: sum-then-round with a note.
- Odoo's `balance` is a float: quantise deliberately and treat a half centavo as zero.
- Prior-year columns need a ledger fingerprint, or a late posting quietly changes issued comparatives.
- "Audited" must not be a formatting option.
- Fiscal year and lock dates come from the company record, never a hard-coded December.
- `account.group` is prefix-based and fragile for statutory lines.
- Off-balance accounts and lines with no account are excluded by rule before any tie.
- Drafts need a warning of count and value, not only exclusion.
- Version and hash on the face distinguish two printings of the "same" report.

Recommendation accepted: build the completeness engine, the single ledger query service and the immutable
version log first; every layout feature after that is presentation over a result that already ties.
