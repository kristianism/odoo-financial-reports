# ADR 0006: License is LGPL-3

Status: accepted, 2026-12-30. Decided by the maintainer.

## Context

The module is prepared for public distribution as an Odoo 19 Community addon. Odoo Community
core is licensed under LGPL-3, and the repository needs one explicit license for the module,
its manifest and its documentation.

## Decision

The module is licensed under LGPL-3.0-only (SPDX `LGPL-3.0-only`; Odoo manifest key `LGPL-3`), the same license as Odoo Community core. `LICENSE` holds the verbatim LGPL-3.0 text.

## Alternatives

- MIT. Rejected because it permits a recipient to distribute a modified copy as closed source. The
  project prefers that distributed improvements remain under the same terms.
- No license. Rejected because it would not grant any rights to use, modify or redistribute the
  module.

## Consequences

- Anyone may use, copy and modify the module.
- A distributed modified copy must keep the LGPL-3 terms and provide its source.
- Separate addons can depend on this module without being forced to adopt LGPL-3, provided they
  are not derivative works of it.
- The license field in `__manifest__.py`, `LICENSE`, the README files and the module description
  must agree on LGPL-3.
