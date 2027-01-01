# Financial Reports (`odoo_financial_reports`)

## About

Financial statements, closing schedules and Philippine statutory filings for Odoo 19 Community, computed
from posted accounting entries. Every report prints what its figure ties to and the difference to 0.01
PHP; a failed tie refuses the export instead of balancing the statement.

Open source under LGPL-3. Not published on the Odoo Apps Store and not sold. Status: Alpha, tested on Odoo 19.0 Community.

## What this repository is for

This repository holds a single Odoo 19 Community addon, `odoo_financial_reports`, for an
accounting team that closes periods and files Philippine returns from the same ledger. It adds the
statements and closing schedules that Odoo Enterprise normally supplies, plus a report builder and the
BIR schedules and DAT exports, without patching Odoo core or `l10n_ph`.

The module is built around a simple contract: reports read posted accounting data, compute in decimal
amounts with an explicit currency, and never force-balance. Every report carries an assertion line naming
its tie target and the difference. A non-zero difference blocks export and names the account or figure
responsible.

## Functionality

### Financial statements

- Statement of Comprehensive Income (income statement) with month-to-date, year-to-date and prior-year
  comparative columns.
- Statement of Financial Position (balance sheet) with comparatives and an explicit equity split.
- Statement of Cash Flows using counterparty-classified operating, investing and financing sections,
  with a direct-method validation of the same data.
- Statement of Changes in Equity including restated openings and prior-period adjustments.
- Statements Pack bundling the statements, comparatives and close certificate cover into PDF and XLSX.

### Trust and certification layer

- Shared report options contract and balance service driven by `account.account.account_type`, never an
  account-code list.
- Posted-only by default, with a visible count of excluded drafts; drafts are never silently dropped.
- Assertion engine and tie-out panels; export is refused while a tie fails.
- Trial balance certification with a reproducible content hash stored against the issued figures.
- Multi-company scoping at query level, decimal arithmetic, explicit currency, whole-peso presentation
  with a printed rounding line, and no force-balancing.

### Closing schedules and review

- Close Console, close checklists per period, close certificate with hash verification, and flux review
  with a configurable threshold.
- Prepaid and accrued expense register, deferred revenue schedule, loan and interest register,
  prior-period adjustment register and closed-years register.
- Doubtful accounts worksheet with versioned rate tables and named overrides.
- Fixed asset roll-forward, bank reconciliation status and unreconciled items, subledger tie-out, GRNI
  and missing bills, cut-off exceptions, inventory valuation and cost-of-sales reconciliation.
- VAT summary, withholding tax schedules, sales and purchase books, book-to-tax reconciliation and
  NOLCO register.

### Report builder

- Editable report definitions with explicit account and account-group selection, row ordering, section
  bands, display signs and validated formulas over declared rows.
- As-of and movement columns anchored to the company fiscal year, prior-year derivations, variance and
  percent-change columns, comparatives, exclusions, notes, and management-only partner or analytic
  filters with scope disclosure.
- Locked statutory definitions; a custom clone drops the statutory flag, prints a CUSTOM banner and
  cannot reuse the statutory code or file name.
- Unassigned-account detection, tie-out gates, PDF and XLSX export with a tie sheet, a version and short
  hash in the header, and an append-only export log.

### Philippine statutory filings

- Taxpayer profile per company, TIN and branch validation, BIR name sanitisation and an exception model.
- Declarative export schemas with round-trip read-back; column order is data, not code.
- BIR Form 2307 (PDF and XLSX), QAP, SAWT, SLSP sales and purchases, 2550Q worksheet and BIR-format PDF,
  0619-E / 1601-EQ schedule, and 1604-E annual alphalist.
- Versioned export runs with file hashes, quarter locking, cross-quarter carry-forward of excess input
  VAT and credits, and a reconciliation dashboard with blocking control totals.
- Filing is out of scope: the module produces files and schedules; the taxpayer files.

### Operator documentation

- [docs/OPERATOR-GUIDE.md](docs/OPERATOR-GUIDE.md): what each report answers, how to read its assertion
  line and how to remedy a failed tie.
- [docs/RUNBOOK.md](docs/RUNBOOK.md): the monthly and annual close sequence.
- [docs/PLAN.md](docs/PLAN.md): milestones, slices and report catalogue.
- [docs/SPEC-l10n-ph-statutory-reports.md](docs/SPEC-l10n-ph-statutory-reports.md): PH statutory scope.
- [docs/SPEC-report-builder.md](docs/SPEC-report-builder.md): report builder requirements and guardrails.
- [INTENT.md](INTENT.md): purpose, non-goals, invariants and numbered acceptance criteria.
- [DESIGN.md](DESIGN.md): visual direction for the printed-statement surfaces.
- `docs/decisions/`: architecture decision records.

## Requirements

- Odoo 19.0 Community with Accounting and the Philippine localization (`l10n_ph`). Other Odoo majors and
  non-PH localizations are not supported.
- Odoo core addons `purchase` and `stock_account`.
- OCA 19.0 addons `account_asset_management` and `account_tax_balance`, from
  [OCA/account-financial-tools](https://github.com/OCA/account-financial-tools). The test harness also
  clones [OCA/reporting-engine](https://github.com/OCA/reporting-engine),
  [OCA/account-financial-reporting](https://github.com/OCA/account-financial-reporting) and
  [OCA/server-ux](https://github.com/OCA/server-ux) for their related addons.
- Python `xlsxwriter`.
- Docker and Docker Compose for the disposable Odoo/PostgreSQL test and upgrade stacks.

## Installation

1. Put this repository (or the `odoo_financial_reports` directory) on the Odoo addons path.
2. Ensure the dependencies above are installed.
3. Install **Financial Reports** from **Apps**, or run Odoo with `-i odoo_financial_reports`.

The module installs with no configuration and makes no network call at install time.

## Usage

Open **Accounting → Reporting → Financial Reports**. Choose the company, period and whether drafts are
included. Read the date scope, currency, excluded-draft count and the tie line under the totals before
exporting. When a tie fails, fix the ledger or mapping cause and re-run; do not plug the difference.

## Limitations

- Odoo 19.0 Community only; not tested on Odoo Enterprise or other major versions.
- Requires the Philippine localization (`l10n_ph`) and a Philippine chart of accounts. BIR forms and
  DAT exports apply to Philippine taxpayers only.
- Some printed labels still hardcode `PHP`, and the presentation choices are `Centavos` and `Whole pesos`.
  Amounts use the company currency, but the labels are not currency-neutral.
- Foreign-currency revaluation is not included.
- Alpha software. It is not published on the Odoo Apps Store and produces files only; it does not file
  returns or submit to the BIR.
- The OCA dependency modules must be installed separately; they do not ship with this repository.

## Repository layout

- `odoo_financial_reports/` — the Odoo addon: models, security, data, views, static assets and tests.
- `docs/` — operator guide, runbook, plan, specifications, decision records and UI mockup.
- `scripts/` — Odoo test and upgrade harness, acceptance runner and source scan.
- `INTENT.md`, `DESIGN.md`, `README.md` — contract, design direction and repository overview.

## Development checks

```bash
make check                  # ruff lint + Python compile check
python3 scripts/scan.py     # source pattern and credential scan
bash scripts/test-odoo.sh   # full Odoo test suite in disposable containers
bash scripts/upgrade-test.sh  # upgrade and data-migration test in disposable containers
```

Tests use synthetic fixtures only. No production data or credentials belong in this repository.

## License

LGPL-3.0-only, the same license as Odoo Community core. The `LICENSE` file holds the verbatim
LGPL-3.0 text, source files carry `SPDX-License-Identifier: LGPL-3.0-only`, and `__manifest__.py` uses
Odoo's `LGPL-3` manifest key for the same license.
