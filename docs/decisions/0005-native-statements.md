# ADR 0005: Statements are native reports, not mis_builder templates

Status: accepted, 2026-12-15. Supersedes ADR 0001.

## Context

ADR 0001 put the income statement, balance sheet, cash flow presentation and statement of changes in
equity on OCA `mis_builder` templates, on the argument that its PDF, XLSX, comparatives and drill-down
came free.

Three things changed that call:

1. The report mockup (`docs/mockups/reports-mockup.html`) sets a layout bar a generic KPI matrix does not
   meet: a grouped "Current period / Prior year" column header, collapsible sections, a per-movement
   drill-down and a printed tie line. The `mis_builder` PDF template even carries a comment that it
   cannot produce a grouped first header row.
2. The tie assertion is the core promise of this module. `mis_builder` has no concept of an assertion that
   blocks an export; a "balance_check" KPI would still need custom code to refuse the file, so the rule
   stays ours either way.
3. The maintainer requires a user-facing custom report builder, in the spirit of Xero's: accountants must be
   able to include or exclude accounts, choose the period, add columns and turn on prior-year
   comparisons, then save and share the layout. That means report definitions must be our editable data
   model regardless of which renderer draws them.

The reference implementation the maintainer pointed at, OCA `account_financial_report`, is a native module:
wizard, ORM aggregation, QWeb PDF and XLSX, menus under Accounting → Reporting. Its own repository carries
`mis_builder_cash_flow` as a separate module for the one report the template model cannot express, which
is another sign that the complex statements belong in code.

## Decision

Statements are implemented natively in `odoo_financial_reports`:

- One shared engine: the report options contract, the balance service and the assertion layer (M1).
- A native statement definition model, loaded from module XML as data and editable in the builder where
  the capability model allows. Standard statutory statements ship as locked templates; custom reports are
  clones.
- Rendering from the same definition: QWeb PDF, XLSX through `report_xlsx`, and an interactive Odoo view
  later if the workflow calls for one. The mockup is the layout target.
- `mis_builder` is not a dependency. It can stay installed in the database for ad-hoc management reports
  and is left alone.
- The deleted `mis.report` templates are no longer an oracle. The M0 baseline dump is the historical
  record of their formulas; the statement values are checked against the ledger and the cross-tie suite
  instead.

## Alternatives

- Keep statements on `mis_builder`, add a custom renderer on top. Rejected: the renderer is the native
  report, so the dependency buys nothing and adds `board`, `report_xlsx` and `date_range` to our chain.
- Use `mis.report` records as our definition model. Rejected: its expression language is account-balance
  oriented and does not cover the builder's row selection, formula and comparative semantics without
  fighting it.

## Consequences

- M2 slices deliver definitions, wizard options, QWeb and XLSX themselves; the engine from M1 carries the
  shared work.
- The report definition schema becomes a surface that needs approval once it is in use, because saved user
  layouts depend on it.
- A layout change to a standard statement is a release, softened by keeping definitions as data records
  and by the builder's override flow for clones.
- The historical `mis_builder` template audit is kept outside the repository; a database upgrading from
  that setup may hold zero `mis.report` rows.
