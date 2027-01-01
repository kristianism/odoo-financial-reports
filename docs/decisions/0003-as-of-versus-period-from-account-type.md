# ADR 0003: As-of versus for-the-period comes from account_type

Status: accepted, 2026-12-15.

## Context

A balance sheet is a position at a date; an income statement is a flow over a period. The split has to be
decided somewhere. A list of account codes is the tempting option: it is explicit and reads easily.

## Decision

The mode is derived from `account.account.account_type`. Balance-sheet types (`asset_*`, `liability_*`,
`equity`, `equity_unaffected`) are as-of; income and expense types are for-the-period. No report classifies
an account by code or by database id.

## Alternatives

- A maintained list of account codes or ids. Rejected: it breaks the moment the chart is extended, on the
  second entity, and whenever an account is renumbered. A renamed account silently changes a total.

## Consequences

- Reports keep working on a different chart of accounts.
- `account_type` becomes part of the test fixtures for every report slice.
- Line labelling and grouping use `account_type` and `account.group` prefixes, never hardcoded codes.
- A chart that misclassifies an account is an accounting mapping problem surfaced by a failed assertion,
  not a code change.

Related: `docs/PLAN.md` §5 clause 3, `INTENT.md` INV2.
