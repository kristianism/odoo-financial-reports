# ADR 0001: Statements ship as mis.report data, not as new report code

Status: superseded by ADR 0005 on 2026-12-15 (statements are native reports).

## Context

An Odoo 19 Community database can already run `mis_builder` 19.0.1.2.0 with `mis.report` templates and
saved instances. `mis_builder` provides QWeb PDF and XLSX report actions, comparatives, styles and
drill-down. Community's own `account.report` is a definition schema with no computation engine, so it
cannot be reused.

## Decision

The income statement, balance sheet, cash flow presentation, statement of changes in equity and executive
summary ship as versioned `mis.report` XML data loaded by the module. New Python models are reserved for
what `mis_builder` structurally cannot express: row-per-item registers, reconciliation queries, the
assertion layer, the close console and the PH statutory export.

## Alternatives

- Build a statement engine from scratch. Rejected: it would re-earn PDF, XLSX, comparatives and drill-down
  at high cost, and the existing templates already encode this chart's account-type taxonomy.
- Extend the templates in the database only. Rejected: they would not be versioned, tested or portable to
  the second entity.

## Consequences

- Statement definitions are data with a version; changing them is a reviewed data change.
- The assertion that a figure ties to the ledger is computed as a KPI and printed on the report.
- Custom report needs that mis_builder cannot express fall back to a native wizard in the OCA
  `account_financial_report` shape, decided per report, not pre-empted.

Related: `docs/PLAN.md` §3, M2 milestones.
