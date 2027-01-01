# ADR 0004: A difference is reported, never balanced away

Status: accepted, 2026-12-15.

## Context

A report that should tie does not, because of a mis-mapped account, a duplicate posting, an unposted
document, or a bug. The fastest way to a green check is to put the residue in a suspense, rounding or
"balancing" line. That converts a visible difference into a hidden one, and every later report inherits it.

## Decision

No plug. Every report prints what its figure ties to and the difference to 0.01 PHP; a failed tie blocks
the export and names the account and the amount. A difference is an exception the user must resolve or
accept by name, never an adjusting entry the software posts.

## Alternatives

- A balancing line so the statement always balances. Rejected: it destroys the only control the report
  has, and hides the accounting error instead of surfacing it.
- A warning badge that does not block. Rejected: warnings are ignored, and a statutory file that does not
  tie must not be generatable.

## Consequences

- Exports can refuse to produce a file. That is intended.
- A blocked export must name its cause precisely enough to be fixed.
- The same rule binds the statements, the registers and the PH filings, through one assertion engine.

Related: `docs/PLAN.md` §5 clause 9, §7, `INTENT.md` INV1 and NG3.
