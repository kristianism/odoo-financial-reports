#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-3.0-only
# Run the Odoo test suite of odoo_financial_reports in disposable containers.
# Creates its own postgres container and database, then removes both.
set -uo pipefail

cd "$(dirname "$0")/.."
# OCA modules required as dependencies: use a local checkout when present, otherwise clone 19.0 branches.
OCA_DIR="${OFR_OCA_DIR:-/tmp/ofr-oca}"
mkdir -p "$OCA_DIR"
if [ ! -d "$OCA_DIR/oca-account-financial-tools" ]; then
  git clone --depth 1 -b 19.0 https://github.com/OCA/account-financial-tools.git "$OCA_DIR/oca-account-financial-tools" || exit 1
fi
if [ ! -d "$OCA_DIR/oca-reporting-engine" ]; then
  git clone --depth 1 -b 19.0 https://github.com/OCA/reporting-engine.git "$OCA_DIR/oca-reporting-engine" || exit 1
fi
if [ ! -d "$OCA_DIR/oca-account-financial-reporting" ]; then
  git clone --depth 1 -b 19.0 https://github.com/OCA/account-financial-reporting.git "$OCA_DIR/oca-account-financial-reporting" || exit 1
fi
if [ ! -d "$OCA_DIR/oca-server-ux" ]; then
  git clone --depth 1 -b 19.0 https://github.com/OCA/server-ux.git "$OCA_DIR/oca-server-ux" || exit 1
fi
export OFR_OCA_DIR="$OCA_DIR"
COMPOSE=(docker compose -p ofr-test -f docker-compose.test.yml)

echo "== odoo test harness: starting =="
"${COMPOSE[@]}" up --abort-on-container-exit --exit-code-from odoo
status=$?

"${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true

if [ "$status" -eq 0 ]; then
  echo "== odoo tests passed =="
else
  echo "== odoo tests FAILED (exit $status) =="
fi
exit "$status"
