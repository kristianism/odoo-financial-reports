# Part of Odoo Financial Reports. See LICENSE file for full copyright and licensing details.
# SPDX-License-Identifier: LGPL-3.0-only
from datetime import date

from odoo import fields
from odoo.tests.common import tagged

from .common import FinancialReportCase


@tagged("post_install", "-at_install")
class TestInventoryCogs(FinancialReportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Account = cls.env["account.account"].with_company(cls.company)
        cls.inv_account = Account.create(
            {"name": "IC Inventory", "code": "159300", "account_type": "asset_current"}
        )
        cls.purchases_account = Account.create(
            {"name": "IC Purchases", "code": "519300", "account_type": "expense"}
        )
        cls.cogs_account = Account.create(
            {"name": "IC Cost of Sales", "code": "519400", "account_type": "expense"}
        )
        cls.revenue_account = Account.create(
            {"name": "IC Revenue", "code": "419300", "account_type": "income"}
        )
        cls.company.write({"account_stock_valuation_id": cls.inv_account.id})
        cls.category = cls.env["product.category"].with_company(cls.company).create(
            {
                "name": "IC Inventory Category",
                "property_stock_valuation_account_id": cls.inv_account.id,
            }
        )
        cls.product = cls.env["product.product"].create(
            {
                "name": "IC Widget",
                "type": "consu",
                "is_storable": True,
                "standard_price": 50.0,
                "categ_id": cls.category.id,
            }
        )

    def _receive(self, quantity):
        supplier_location = self.env.ref("stock.stock_location_suppliers")
        stock_location = self.env.ref("stock.stock_location_stock")
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.env.ref("stock.picking_type_in").id,
                "location_id": supplier_location.id,
                "location_dest_id": stock_location.id,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "product_uom_qty": quantity,
                            "location_id": supplier_location.id,
                            "location_dest_id": stock_location.id,
                        },
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.move_ids.quantity = quantity
        picking.move_ids.picked = True
        picking.button_validate()
        return picking

    def _wizard(self, **kw):
        vals = {
            "company_id": self.company.id,
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 1, 31),
        }
        vals.update(kw)
        return self.env["report.inventory.cogs.wizard"].create(vals)

    def test_stock_at_cost_equals_gl_inventory_balance_by_category(self):
        today = fields.Date.today()
        self._receive(10.0)
        self._post_move(
            today,
            [
                (self.inv_account, 500.0, 0, "inventory at cost"),
                (self.purchases_account, 0, 500.0, "inventory at cost"),
            ],
        )
        wizard = self._wizard(date_from=today.replace(day=1), date_to=today)
        wizard.action_generate()
        lines = wizard.category_line_ids.filtered(lambda line: line.category_id == self.category)
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual(line.category_name, "IC Inventory Category")
        self.assertAlmostEqual(line.stock_at_cost, 500.0)
        self.assertAlmostEqual(line.gl_balance, 500.0)
        self.assertEqual(line.difference, 0.0)
        self.assertEqual(line.tie_state, "pass")
        self.assertAlmostEqual(wizard.stock_total, 500.0)
        self.assertAlmostEqual(wizard.gl_inventory_total, 500.0)
        self.assertEqual(wizard.stock_difference, 0.0)
        self.assertEqual(wizard.stock_state, "pass")
        self.assertTrue(wizard.unposted_line_ids)
        self.assertTrue(any("IC Widget" in (row.product_name or "") for row in wizard.unposted_line_ids))

    def test_opening_plus_purchases_minus_closing_equals_posted_cogs_and_margin(self):
        self._post_move(
            date(2025, 12, 31),
            [(self.inv_account, 1000.0, 0, "opening inventory"), (self.income_account, 0, 1000.0, "opening")],
        )
        self._post_move(
            date(2026, 1, 10),
            [(self.purchases_account, 500.0, 0, "purchases"), (self.income_account, 0, 500.0, "purchases")],
        )
        self._post_move(
            date(2026, 1, 20),
            [
                (self.cogs_account, 900.0, 0, "closing coGS"),
                (self.inv_account, 0, 400.0, "closing inventory"),
                (self.purchases_account, 0, 500.0, "closing purchases"),
            ],
        )
        self._post_move(
            date(2026, 1, 25),
            [(self.asset_account, 1500.0, 0, "sale"), (self.revenue_account, 0, 1500.0, "sale")],
        )
        wizard = self._wizard(
            inventory_account_ids=[(6, 0, [self.inv_account.id])],
            purchases_account_ids=[(6, 0, [self.purchases_account.id])],
            cogs_account_ids=[(6, 0, [self.cogs_account.id])],
            revenue_account_ids=[(6, 0, [self.revenue_account.id])],
        )
        wizard.action_generate()
        self.assertAlmostEqual(wizard.opening_inventory, 1000.0)
        self.assertAlmostEqual(wizard.purchases, 500.0)
        self.assertAlmostEqual(wizard.closing_inventory, 600.0)
        self.assertAlmostEqual(wizard.posted_cogs, 900.0)
        self.assertEqual(wizard.cogs_rollforward_difference, 0.0)
        self.assertEqual(wizard.cogs_state, "pass")
        self.assertAlmostEqual(wizard.revenue, 1500.0)
        self.assertTrue(wizard.cost_resolved)
        self.assertAlmostEqual(wizard.gross_margin, 600.0)
        self.assertEqual(wizard.gross_margin_display, "600.00")

    def test_margin_is_blank_where_cost_is_unresolved(self):
        self._post_move(
            date(2026, 1, 25),
            [(self.asset_account, 1500.0, 0, "sale"), (self.revenue_account, 0, 1500.0, "sale")],
        )
        wizard = self._wizard(
            inventory_account_ids=[(6, 0, [self.inv_account.id])],
            purchases_account_ids=[(6, 0, [self.purchases_account.id])],
            revenue_account_ids=[(6, 0, [self.revenue_account.id])],
        )
        wizard.action_generate()
        self.assertAlmostEqual(wizard.revenue, 1500.0)
        self.assertFalse(wizard.cost_resolved)
        self.assertEqual(wizard.gross_margin_display, "")
        self.assertFalse(wizard.gross_margin)
