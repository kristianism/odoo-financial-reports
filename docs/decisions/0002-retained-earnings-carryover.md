# ADR 0002: Retained earnings carry-over without automatic closing entries

Status: accepted, 2026-12-15. Confirmed in writing by the maintainer on 2026-12-15.

## Context

Odoo does not automatically post year-end closing entries for a Community database. A statement module
must decide whether the balance sheet computes the open year's result from income and expense accounts,
whether a closing entry moves it into retained earnings, or both. Doing both double counts.

## Decision

No automatic closing entries are generated.

- The open year's result is computed as income minus expense for that year.
- A year flagged closed in the closed-years register contributes its closing entry exactly once, from a
  dedicated journal that the P&L excludes.
- Share capital and retained earnings are presented separately; prior-period corrections pass through the
  prior-period adjustment register and the SCE restatement column.

## Alternatives

- Post a closing entry at year end and read retained earnings only from equity accounts. Rejected: it makes
  the result depend on an action nobody can prove was taken, and a missed entry silently misstates equity.
- Compute the result forever from income and expense accounts without a closed-years register. Rejected: it
  double counts once any closing entry exists.

## Consequences

- The balance sheet balances with or without a closing entry.
- The retained earnings KPI must exclude the closing journal.
- A test proves the two-year, one-closed-year case yields no double count.

Related: `docs/PLAN.md` §8, M3-05, M2-04.
