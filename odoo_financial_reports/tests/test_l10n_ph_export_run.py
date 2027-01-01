# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
import hashlib
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestL10nPhExportRun(FinancialReportCase):
    def _register(self, content, **extra):
        vals = {
            "company": self.company,
            "filing_type": "qap",
            "schema_version": "1.0",
            "period_start": date(2026, 1, 1),
            "period_end": date(2026, 3, 31),
            "content": content,
            "control_total": 100.0,
            "assertion_result": "pass",
            "file_name": "qap.dat",
        }
        vals.update(extra)
        return self.env["l10n_ph.export.run"].register(**vals)

    def test_rerun_creates_next_version_and_preserves_previous_hash(self):
        content = b"D123456789|000|ACME|100.00\n"
        first = self._register(content)
        self.assertEqual(first.version, 1)
        self.assertEqual(first.file_hash, hashlib.sha256(content).hexdigest())
        self.assertEqual(first.generated_by_id, self.env.user)
        self.assertTrue(first.generated_at)
        self.assertEqual(first.schema_version, "1.0")
        self.assertAlmostEqual(first.control_total, 100.0)
        self.assertTrue(first.verify_content(content))
        self.assertFalse(first.verify_content(b"changed data\n"))
        second = self._register(content)
        self.assertEqual(second.version, 2)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(first.version, 1)
        self.assertEqual(first.file_hash, hashlib.sha256(content).hexdigest())
        with self.assertRaisesRegex(UserError, "append-only"):
            first.write({"control_total": 999.0})
        with self.assertRaisesRegex(UserError, "append-only"):
            first.unlink()
        third = self._register(b"D123456789|000|ACME|250.00\n")
        self.assertEqual(third.version, 3)
        self.assertNotEqual(third.file_hash, first.file_hash)
        self.assertEqual(first.version, 1)

    def test_locked_quarter_only_allows_a_new_version(self):
        content = b"original filing\n"
        first = self._register(content)
        lock = self.env["l10n_ph.period.lock"].create(
            {
                "company_id": self.company.id,
                "period_type": "quarter",
                "date_from": date(2026, 1, 1),
                "date_to": date(2026, 3, 31),
            }
        )
        lock.action_lock()
        self.assertTrue(lock.locked)
        self.assertEqual(lock.locked_by_id, self.env.user)
        second = self._register(b"corrected filing\n")
        self.assertEqual(second.version, 2)
        self.assertTrue(second.period_locked)
        self.assertFalse(first.period_locked)
        self.assertEqual(first.version, 1)
        self.assertEqual(first.file_hash, hashlib.sha256(content).hexdigest())
        self.assertTrue(first.verify_content(content))
        third = self._register(b"second correction\n")
        self.assertEqual(third.version, 3)
        self.assertEqual(first.version, 1)
        self.assertEqual(second.version, 2)
        lock.action_unlock()
        self.assertFalse(lock.locked)
