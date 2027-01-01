#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-3.0-only
# Upgrade and data-migration test for the registers in disposable containers.
set -uo pipefail

cd "$(dirname "$0")/.."
OCA_DIR="${OFR_OCA_DIR:-/tmp/ofr-oca}"
mkdir -p "$OCA_DIR"
for repo in account-financial-tools reporting-engine account-financial-reporting server-ux; do
  if [ ! -d "$OCA_DIR/oca-$repo" ]; then
    git clone --depth 1 -b 19.0 "https://github.com/OCA/$repo.git" "$OCA_DIR/oca-$repo" || exit 1
  fi
done
export OFR_OCA_DIR="$OCA_DIR"
COMPOSE=(docker compose -p ofr-upgrade -f docker-compose.upgrade.yml)
ADDONS=(--addons-path=/usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons,/mnt/oca/oca-account-financial-tools,/mnt/oca/oca-reporting-engine,/mnt/oca/oca-account-financial-reporting,/mnt/oca/oca-server-ux)

echo "== odoo upgrade test: starting =="
"${COMPOSE[@]}" up -d db
trap '"${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true' EXIT
for _ in $(seq 1 30); do
  "${COMPOSE[@]}" exec -T db pg_isready -U odoo -d postgres >/dev/null 2>&1 && break
  sleep 2
done
set -e
"${COMPOSE[@]}" run --rm odoo odoo "${ADDONS[@]}" --database=ofr_upgrade --init=odoo_financial_reports --without-demo=True --stop-after-init --no-http --log-level=warn
"${COMPOSE[@]}" run --rm -T odoo odoo shell "${ADDONS[@]}" --database=ofr_upgrade --no-http --log-level=warn < scripts/upgrade_fixture.py
"${COMPOSE[@]}" run --rm odoo odoo "${ADDONS[@]}" --database=ofr_upgrade -u odoo_financial_reports --without-demo=True --stop-after-init --no-http --log-level=warn
VERIFY_OUT=$("${COMPOSE[@]}" run --rm -T odoo odoo shell "${ADDONS[@]}" --database=ofr_upgrade --no-http --log-level=warn < scripts/upgrade_verify.py)
echo "$VERIFY_OUT" | grep -E "UPGRADE_OK|UPGRADE_FAIL|AssertionError|Traceback"
echo "$VERIFY_OUT" | grep -q "UPGRADE_OK"
set +e
echo "== odoo upgrade test passed =="
