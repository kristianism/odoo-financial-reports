# Design direction: printed statement

The report surfaces borrow from a printed annual report: a white paper sheet with a masthead,
section bands, indented composition rows and right-aligned tabular figures. They refuse the raw
Odoo notebook grid of row codes and editable options, and keep controls behind the paper and a
single disclosure for options and tie-out assertions.

## Tokens

- Paper: `#ffffff`; wash: `#fcfaf6`; ruled ink: `#1c1b18`; muted ink: `#655f52`; hairline: `#d8d2c4`.
- Accent: Odoo link purple `#71639e` for the disclosure caret and focus ring only.
- Pass chip: surface `#eef5ee`, border `#b8cdbb`, text `#24552c`. Fail chip: `#fbeeea`, `#d6b1a8`, `#8a2d1b`.
- Type: system UI sans for labels and titles (`28px` masthead title), UI monospace for row codes and account codes at `10-11px`; amounts are `font-variant-numeric: tabular-nums`.
- Rules: 2px ink for masthead and total rows, 1px ink for section heads, 1px hairline for detail rows; no shadows on rows, only a low sheet shadow `0 2px 8px rgba(28,27,24,.08)`.
- Disclosure: native `<details>/<summary>` with a rotated caret; account composition sits in a washed panel with a single hairline left rule.
- Print: sheet border and shadow removed, disclosure carets hidden; amounts keep accounting parentheses for negatives.
