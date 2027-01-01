#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-3.0-only
# Bug and regression scan run before a milestone transition:
# lint + compile check, source pattern scan, and the full Odoo test suite in the disposable stack.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== lint and compile =="
make check

echo "== pattern scan =="
python3 scripts/scan.py

echo "== odoo tests =="
bash scripts/test-odoo.sh

echo "== SCAN PASSED =="
