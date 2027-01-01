# Contributing

## Development setup

- Odoo 19.0 Community with Accounting and the Philippine localization (`l10n_ph`).
- Odoo core addons `purchase` and `stock_account`.
- OCA 19.0 addons `account_asset_management` and `account_tax_balance`.
- Python `xlsxwriter`.
- Docker and Docker Compose for the disposable test and upgrade stacks.

The test scripts clone the required OCA repositories on a first run unless `OFR_OCA_DIR` points at
an existing checkout.

## Checks

Run these before opening a pull request:

```bash
make check
python3 scripts/scan.py
bash scripts/test-odoo.sh
bash scripts/upgrade-test.sh
```

## Pull requests

- Branch from `main` and keep each change focused.
- Add or update a test for a behaviour change. Tests must use synthetic fixtures only.
- Do not include production data, credentials, personal information or private business data.
- Explain any change to a report figure, tie rule, definition schema or statutory export.
- Keep the README and operator documentation in step with user-visible changes.

## License

This project is licensed under LGPL-3. By contributing, you agree that your contribution is
provided under the same license. Do not submit code you cannot license under those terms.
