=================
Financial Reports
=================

Financial statements, closing schedules and Philippine statutory filings for Odoo 19 Community,
computed from posted accounting entries. Every report prints what its figure ties to and the
difference, to 0.01 PHP; a failed tie blocks the export instead of balancing the statement.

**Table of contents**

* `Requirements <#requirements>`_
* `Usage <#usage>`_
* `Available reports <#available-reports>`_
* `Limitations <#limitations>`_
* `Credits <#credits>`_

Requirements
============

Odoo 19.0 Community, the Accounting app, the Philippine localization (``l10n_ph``), the
Odoo core addons ``purchase`` and ``stock_account``, the OCA 19.0 addons
``account_asset_management`` and ``account_tax_balance`` (from
https://github.com/OCA/account-financial-tools), and Python ``xlsxwriter``. The test harness
also clones the OCA reporting-engine, account-financial-reporting and server-ux repositories.

Usage
=====

#. Install the module from **Apps** on an Odoo 19 Community database that already has the
   Accounting app and the Philippine localization (``l10n_ph``).
#. Open **Accounting -> Reporting -> Financial Reports**.
#. Choose the company, the period and whether drafts are included. Every report shows the
   date scope, the currency and the number of excluded drafts.
#. Read the tie line under the totals before exporting: it states what the figure ties to
   and the difference. When the difference is not zero the export is refused and the
   account is named.

Available reports
=================

* Financial statements: statement of comprehensive income, statement of financial position,
  statement of cash flows, statement of changes in equity, and the statements pack.
* Closing schedules and registers: prepaid and accrued expenses, deferred revenue, loans
  and interest, prior-period adjustments, doubtful debt worksheet, fixed asset
  roll-forward, bank reconciliation status, subledger tie-out, goods received not
  invoiced, cut-off exceptions, inventory and cost-of-sales reconciliation, VAT and
  withholding summaries, sales and purchase books, tax provision and NOLCO, close
  checklist, flux review and close certificate.
* Custom report builder: editable definitions with rows, formulas, columns, comparatives,
  exclusions, notes and filters, plus locked statutory definitions that can be cloned.
* Philippine statutory filings (2307, QAP, SAWT, SLSP, 2550Q, 0619-E, 1604-E) with
  declarative export schemas, versioned export runs and blocking control totals.

Limitations
===========

* Odoo 19.0 Community only; not tested on Odoo Enterprise or other major versions.
* Requires the Philippine localization and a Philippine chart of accounts. BIR forms and DAT
  exports apply to Philippine taxpayers only.
* Some printed labels still hardcode ``PHP`` and use ``Centavos`` / ``Whole pesos`` presentation
  choices. Amounts use the company currency but labels are not currency-neutral.
* Foreign-currency revaluation is not included. Alpha software; no Odoo Apps Store package; the
  module produces files only and does not file returns.

Credits
=======

* Maintained by the repository maintainers.

This module is open source under LGPL-3.0-only (SPDX ``LGPL-3.0-only``), the same license as Odoo
Community core. Its source files carry SPDX headers and ``__manifest__.py`` uses Odoo's ``LGPL-3``
manifest key. It is not published on the Odoo Apps Store.
