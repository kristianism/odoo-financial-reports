# SPDX-License-Identifier: LGPL-3.0-only
.PHONY: check lint test-odoo

# Declared gate: verify-gate.sh runs this target when a Makefile exposes `check:`.
check: lint
	@python3 -m compileall -q odoo_financial_reports
	@echo "check ok"

RUFF ?= uvx ruff

lint:
	@$(RUFF) check .

# Full Odoo test run in disposable containers (Linux, Docker required).
test-odoo:
	@bash scripts/test-odoo.sh
