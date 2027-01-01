# -*- coding: utf-8 -*-
"""Automated tests for SmartProcure AI (Odoo 19)."""

from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSmartProcureAI(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ai_group = cls.env.ref("smartprocure_ai.group_smartprocure_ai_user")
        cls.stock_group = cls.env.ref("stock.group_stock_user")
        cls.purchase_group = cls.env.ref("purchase.group_purchase_user")

        cls.authorized_user = cls.env["res.users"].create({
            "name": "SP Authorized Tester",
            "login": "sp_auth_tester",
            "group_ids": [(6, 0, [cls.ai_group.id, cls.stock_group.id, cls.purchase_group.id])],
        }) if "group_ids" in cls.env["res.users"]._fields else cls.env["res.users"].create({
            "name": "SP Authorized Tester",
            "login": "sp_auth_tester",
            "groups_id": [(6, 0, [cls.ai_group.id, cls.stock_group.id, cls.purchase_group.id])],
        })

        cls.unauthorized_user = cls.env["res.users"].create({
            "name": "SP Unauthorized Tester",
            "login": "sp_unauth_tester",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id])],
        }) if "group_ids" in cls.env["res.users"]._fields else cls.env["res.users"].create({
            "name": "SP Unauthorized Tester",
            "login": "sp_unauth_tester",
            "groups_id": [(6, 0, [cls.env.ref("base.group_user").id])],
        })

    def test_01_unauthorized_user_blocked(self):
        """Users outside SmartProcure AI User cannot access the assistant."""
        assistant_model = self.env["smartprocure.ai.assistant"].with_user(self.unauthorized_user)
        with self.assertRaises(AccessError):
            assistant_model.create({"question": "How many products are in stock?"})

    def test_02_authorized_user_empty_question_raises(self):
        """Asking AI with an empty question raises UserError."""
        assistant = self.env["smartprocure.ai.assistant"].with_user(self.authorized_user).create({
            "question": "   ",
        })
        with self.assertRaises(UserError):
            assistant.action_ask_ai()

    def test_03_assistant_handles_mocked_success_and_clear(self):
        """Assistant records structured answer, agent_used, recommendations, and clears cleanly."""
        fake_result = {
            "success": True,
            "answer": "**Inventory Summary**\n- 2 products are low in stock.",
            "agent_used": "Inventory Agent",
            "data": {"low_stock_products": [{"total_low_stock": 2}]},
            "recommendations": ["Reorder Business Laptop 14-inch Pro."],
            "error_message": "",
        }
        assistant = self.env["smartprocure.ai.assistant"].with_user(self.authorized_user).create({
            "question": "Which products are low in stock?",
        })
        with patch(
            "odoo.addons.smartprocure_ai.services.ai_agent.run_procurement_assistant",
            return_value=fake_result,
        ):
            assistant.action_ask_ai()

        self.assertEqual(assistant.state, "answered")
        self.assertEqual(assistant.agent_used, "Inventory Agent")
        self.assertIn("Inventory Summary", assistant.answer)
        self.assertIn("<strong>Inventory Summary</strong>", str(assistant.answer_html))
        self.assertIn("Reorder Business Laptop", assistant.recommendations)
        self.assertIn("low_stock_products", assistant.response_data)

        assistant.action_clear()
        self.assertEqual(assistant.state, "draft")
        self.assertFalse(assistant.question)
        self.assertFalse(assistant.answer)

    def test_04_markdown_html_escaping(self):
        """Untrusted HTML/script tags in AI output are escaped safely."""
        assistant = self.env["smartprocure.ai.assistant"].with_user(self.authorized_user).create({
            "question": "Test",
            "answer": "<script>alert('xss')</script> **safe**",
        })
        rendered = str(assistant.answer_html)
        self.assertNotIn("<script>", rendered)
        self.assertIn("<strong>safe</strong>", rendered)

    def test_05_read_only_tools_return_real_orm_data(self):
        """Inventory, procurement, and supplier tools execute cleanly against Odoo ORM."""
        from odoo.addons.smartprocure_ai.services.ai_tools import (
            build_inventory_tools,
            build_procurement_tools,
            build_supplier_tools,
        )

        env = self.env(user=self.authorized_user)
        collector = {}
        inv_tools = {t.name: t for t in build_inventory_tools(env, collector)}
        proc_tools = {t.name: t for t in build_procurement_tools(env, collector)}
        sup_tools = {t.name: t for t in build_supplier_tools(env, collector)}

        self.assertEqual(len(inv_tools), 8)
        self.assertEqual(len(proc_tools), 5)
        self.assertEqual(len(sup_tools), 4)

        count_res = inv_tools["get_product_count"].invoke({})
        self.assertIn("storable_products", count_res)

        wh_res = inv_tools["get_warehouse_stock"].invoke({})
        self.assertIn("warehouses", wh_res)

        po_res = proc_tools["get_purchase_order_summary"].invoke({})
        self.assertIn("total_order_count", po_res)

        sup_res = sup_tools["search_suppliers"].invoke({})
        self.assertIn("suppliers", sup_res)

    def _create_storable_product(self, name, code, cost=100.0):
        vals = {
            "name": name,
            "default_code": code,
            "standard_price": cost,
            "list_price": cost * 1.5,
            "type": "consu" if "is_storable" in self.env["product.product"]._fields else "product",
        }
        if "is_storable" in self.env["product.product"]._fields:
            vals["is_storable"] = True
        return self.env["product.product"].create(vals)

    def _set_stock(self, product, location, qty):
        quant = self.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": product.id,
            "location_id": location.id,
            "inventory_quantity": float(qty),
        })
        quant.action_apply_inventory()
        return quant

    def test_06_stock_incoming_and_cross_agent_consistency(self):
        """Stock, incoming, and forecast match across inventory and procurement tools."""
        from odoo.addons.smartprocure_ai.services.ai_tools import (
            _compute_product_stock_snapshot,
            build_inventory_tools,
            build_procurement_tools,
        )

        wh = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        wh2 = self.env["stock.warehouse"].create({"name": "SP Test WH2", "code": "SPTW2"})
        supplier_loc = self.env.ref("stock.stock_location_suppliers")

        product = self._create_storable_product("SP Calc Laptop", "SP-CALC-001", cost=500.0)
        self._set_stock(product, wh.lot_stock_id, 4.0)
        self._set_stock(product, wh2.lot_stock_id, 2.0)

        # Open incoming move into WH1 (must be counted)
        open_move = self.env["stock.move"].create({
            "product_id": product.id,
            "product_uom_qty": 5.0,
            "product_uom": product.uom_id.id,
            "location_id": supplier_loc.id,
            "location_dest_id": wh.lot_stock_id.id,
        })
        open_move._action_confirm()

        # Cancelled incoming move into WH1 (must NOT be counted)
        cancelled_move = self.env["stock.move"].create({
            "product_id": product.id,
            "product_uom_qty": 9.0,
            "product_uom": product.uom_id.id,
            "location_id": supplier_loc.id,
            "location_dest_id": wh.lot_stock_id.id,
        })
        cancelled_move._action_confirm()
        cancelled_move._action_cancel()

        # Internal transfer WH1 -> WH2 (must count as incoming to WH2, NOT company-wide incoming)
        internal_move = self.env["stock.move"].create({
            "product_id": product.id,
            "product_uom_qty": 3.0,
            "product_uom": product.uom_id.id,
            "location_id": wh.lot_stock_id.id,
            "location_dest_id": wh2.lot_stock_id.id,
        })
        internal_move._action_confirm()

        # Reordering rule on WH1: min=10, max=25
        self.env["stock.warehouse.orderpoint"].create({
            "product_id": product.id,
            "warehouse_id": wh.id,
            "location_id": wh.lot_stock_id.id,
            "product_min_qty": 10.0,
            "product_max_qty": 25.0,
        })

        # Company-wide snapshot: on_hand = 6 (4+2), incoming = 5 (internal excluded)
        co_snap = _compute_product_stock_snapshot(self.env, product)
        self.assertEqual(co_snap["on_hand_qty"], 6.0)
        self.assertEqual(co_snap["incoming_qty"], 5.0)
        self.assertEqual(co_snap["outgoing_qty"], 0.0)
        self.assertEqual(co_snap["forecast_qty"], 11.0)

        # WH1 snapshot: on_hand = 4, incoming = 5, outgoing = 3 (to WH2), forecast = 6
        wh1_snap = _compute_product_stock_snapshot(self.env, product, warehouse=wh)
        self.assertEqual(wh1_snap["on_hand_qty"], 4.0)
        self.assertEqual(wh1_snap["incoming_qty"], 5.0)
        self.assertEqual(wh1_snap["outgoing_qty"], 3.0)
        self.assertEqual(wh1_snap["forecast_qty"], 6.0)

        # Verify Inventory tool & Procurement tool report identical figures for their scopes
        env = self.env(user=self.authorized_user)
        collector = {}
        inv_tools = {t.name: t for t in build_inventory_tools(env, collector)}
        proc_tools = {t.name: t for t in build_procurement_tools(env, collector)}

        stock_res = inv_tools["get_product_stock"].invoke({"product_query": "SP-CALC-001"})
        prod_row = stock_res["products"][0]
        self.assertEqual(prod_row["qty_available"], 6.0)
        self.assertEqual(prod_row["incoming_qty"], 5.0)

        rec_res = proc_tools["get_procurement_recommendations"].invoke({"limit": 50})
        match = [r for r in rec_res["recommendations"] if r["default_code"] == "SP-CALC-001"]
        self.assertTrue(match)
        rec = match[0]
        self.assertEqual(rec["qty_on_hand"], 4.0)
        self.assertEqual(rec["company_qty_on_hand"], 6.0)
        self.assertEqual(rec["incoming_qty"], 5.0)
        self.assertEqual(rec["company_incoming_qty"], 5.0)
        self.assertEqual(rec["outgoing_qty"], 3.0)
        self.assertEqual(rec["forecast_qty"], 6.0)
        # Replenishment: max(25) - forecast(6) = 19
        self.assertEqual(rec["suggested_order_qty"], 19.0)

    def test_07_replenishment_formulas_and_supplier_selection(self):
        """Verify replenishment formulas, cheapest MOQ-eligible supplier, and cost calculation."""
        from odoo.addons.smartprocure_ai.services.ai_tools import (
            _calculate_replenishment,
            _select_best_supplier,
        )

        # Orderpoint with max configured
        r1 = _calculate_replenishment(on_hand=4, incoming=5, outgoing=3, min_qty=10, max_qty=25, has_orderpoint=True)
        self.assertEqual(r1["forecast_qty"], 6.0)
        self.assertEqual(r1["suggested_order_qty"], 19.0)
        self.assertEqual(r1["priority"], "HIGH")

        # Orderpoint with NO max configured
        r2 = _calculate_replenishment(on_hand=2, incoming=0, outgoing=0, min_qty=12, max_qty=0, has_orderpoint=True)
        self.assertEqual(r2["suggested_order_qty"], 10.0)
        self.assertIn("no max set", r2["calculation_explanation"])

        # Zero stock with full incoming coverage
        r3 = _calculate_replenishment(on_hand=0, incoming=25, outgoing=0, min_qty=10, max_qty=20, has_orderpoint=True)
        self.assertEqual(r3["suggested_order_qty"], 0.0)
        self.assertIn("covered by incoming supply", r3["reason"])

        # Supplier selection respects MOQ and picks lowest eligible price
        product = self._create_storable_product("SP Supplier Test Item", "SP-SUP-TST", cost=120.0)
        v_cheap_high_moq = self.env["res.partner"].create({"name": "SP Bulk Cheap", "supplier_rank": 1})
        v_eligible_low = self.env["res.partner"].create({"name": "SP Fair Low", "supplier_rank": 1})
        v_eligible_high = self.env["res.partner"].create({"name": "SP Fair High", "supplier_rank": 1})

        self.env["product.supplierinfo"].create({
            "partner_id": v_cheap_high_moq.id,
            "product_tmpl_id": product.product_tmpl_id.id,
            "price": 75.0,
            "min_qty": 100.0,
            "delay": 10,
        })
        self.env["product.supplierinfo"].create({
            "partner_id": v_eligible_low.id,
            "product_tmpl_id": product.product_tmpl_id.id,
            "price": 90.0,
            "min_qty": 5.0,
            "delay": 6,
        })
        self.env["product.supplierinfo"].create({
            "partner_id": v_eligible_high.id,
            "product_tmpl_id": product.product_tmpl_id.id,
            "price": 105.0,
            "min_qty": 1.0,
            "delay": 3,
        })

        # Order qty 10 -> skips bulk vendor (MOQ 100), selects SP Fair Low ($90, delay 6)
        best = _select_best_supplier(self.env, product, 10.0)
        self.assertEqual(best["supplier_name"], "SP Fair Low")
        self.assertEqual(best["unit_price"], 90.0)
        self.assertEqual(best["lead_time_days"], 6)
        self.assertTrue(best["min_qty_met"])
        self.assertEqual(round(10.0 * best["unit_price"], 2), 900.0)

        # Order qty 2 -> below all eligible MOQs except SP Fair High ($105, MOQ 1)
        best_small = _select_best_supplier(self.env, product, 2.0)
        self.assertEqual(best_small["supplier_name"], "SP Fair High")
        self.assertEqual(best_small["unit_price"], 105.0)
        self.assertTrue(best_small["min_qty_met"])

    def test_08_zero_stock_prioritized_first(self):
        """Zero-stock products appear before non-zero low-stock products in recommendations."""
        from odoo.addons.smartprocure_ai.services.ai_tools import build_procurement_tools

        p_zero = self._create_storable_product("SP Zero Item", "SP-ZERO-001", cost=50.0)
        p_low = self._create_storable_product("SP Low Item", "SP-LOW-001", cost=50.0)
        wh = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        self._set_stock(p_low, wh.lot_stock_id, 3.0)

        env = self.env(user=self.authorized_user)
        collector = {}
        proc_tools = {t.name: t for t in build_procurement_tools(env, collector)}
        res = proc_tools["get_procurement_recommendations"].invoke({"limit": 50})
        codes = [r["default_code"] for r in res["recommendations"] if r["default_code"] in ("SP-ZERO-001", "SP-LOW-001")]
        self.assertEqual(codes, ["SP-ZERO-001", "SP-LOW-001"])
        zero_rec = next(r for r in res["recommendations"] if r["default_code"] == "SP-ZERO-001")
        self.assertEqual(zero_rec["qty_on_hand"], 0.0)
        self.assertEqual(zero_rec["priority"], "CRITICAL")
        self.assertEqual(p_zero.id, p_zero.id)

    def test_09_procurement_eligibility_conditions(self):
        """Verify strict forecast < minimum eligibility, zero-stock with incoming, and fallback labeling."""
        from odoo.addons.smartprocure_ai.services.ai_tools import build_procurement_tools

        wh = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1)
        supplier_loc = self.env.ref("stock.stock_location_suppliers")

        def add_incoming(product, qty):
            mv = self.env["stock.move"].create({
                "product_id": product.id,
                "product_uom_qty": float(qty),
                "product_uom": product.uom_id.id,
                "location_id": supplier_loc.id,
                "location_dest_id": wh.lot_stock_id.id,
            })
            mv._action_confirm()

        def add_op(product, min_qty, max_qty):
            self.env["stock.warehouse.orderpoint"].create({
                "product_id": product.id,
                "warehouse_id": wh.id,
                "location_id": wh.lot_stock_id.id,
                "product_min_qty": float(min_qty),
                "product_max_qty": float(max_qty),
            })

        # 1. Configured rule: forecast (7) < min (10) -> ELIGIBLE, suggested = 20 - 7 = 13
        p_below = self._create_storable_product("SP Elig Below", "SP-ELIG-BELOW", cost=40.0)
        self._set_stock(p_below, wh.lot_stock_id, 5.0)
        add_incoming(p_below, 2.0)
        add_op(p_below, 10.0, 20.0)

        # 2. Configured rule: forecast (10) == min (10) -> EXCLUDED
        p_equal_op = self._create_storable_product("SP Elig Equal OP", "SP-ELIG-EQ-OP", cost=40.0)
        self._set_stock(p_equal_op, wh.lot_stock_id, 6.0)
        add_incoming(p_equal_op, 4.0)
        add_op(p_equal_op, 10.0, 20.0)

        # 3. Configured rule: forecast (14) > min (10) -> EXCLUDED
        p_above = self._create_storable_product("SP Elig Above", "SP-ELIG-ABOVE", cost=40.0)
        self._set_stock(p_above, wh.lot_stock_id, 14.0)
        add_op(p_above, 10.0, 20.0)

        # 4. Zero stock, NO incoming -> ELIGIBLE (CRITICAL, prioritized first)
        p_zero_no_in = self._create_storable_product("SP Elig Zero NoIn", "SP-ELIG-Z0", cost=50.0)
        add_op(p_zero_no_in, 8.0, 20.0)

        # 5. Zero stock, WITH incoming covering min (incoming=12 >= min=8) -> EXCLUDED
        p_zero_in = self._create_storable_product("SP Elig Zero In", "SP-ELIG-ZIN", cost=50.0)
        add_incoming(p_zero_in, 12.0)
        add_op(p_zero_in, 8.0, 20.0)

        # 6. No configured rule: forecast (10) == fallback threshold (10) -> EXCLUDED
        p_equal_fb = self._create_storable_product("SP Elig Equal FB", "SP-ELIG-EQ-FB", cost=30.0)
        self._set_stock(p_equal_fb, wh.lot_stock_id, 10.0)

        # 7. No configured rule: forecast (6) < fallback threshold (10) -> ELIGIBLE with fallback labels
        p_low_fb = self._create_storable_product("SP Elig Low FB", "SP-ELIG-LOW-FB", cost=30.0)
        self._set_stock(p_low_fb, wh.lot_stock_id, 6.0)

        env = self.env(user=self.authorized_user)
        collector = {}
        proc_tools = {t.name: t for t in build_procurement_tools(env, collector)}
        res = proc_tools["get_procurement_recommendations"].invoke({"limit": 50})
        recs_by_code = {r["default_code"]: r for r in res["recommendations"]}

        # Eligible products must be present
        self.assertIn("SP-ELIG-Z0", recs_by_code)
        self.assertIn("SP-ELIG-BELOW", recs_by_code)
        self.assertIn("SP-ELIG-LOW-FB", recs_by_code)

        # Ineligible products (== min, > min, zero covered by incoming, == fallback) must NOT be present
        self.assertNotIn("SP-ELIG-EQ-OP", recs_by_code)
        self.assertNotIn("SP-ELIG-ABOVE", recs_by_code)
        self.assertNotIn("SP-ELIG-ZIN", recs_by_code)
        self.assertNotIn("SP-ELIG-EQ-FB", recs_by_code)

        # Verify configured rule values vs fallback labeling
        below_rec = recs_by_code["SP-ELIG-BELOW"]
        self.assertTrue(below_rec["orderpoint_configured"])
        self.assertEqual(below_rec["rule_source"], "reordering_rule")
        self.assertEqual(below_rec["min_qty"], 10.0)
        self.assertEqual(below_rec["max_qty"], 20.0)
        self.assertEqual(below_rec["suggested_order_qty"], 13.0)
        self.assertEqual(below_rec["estimated_cost"], round(13.0 * 40.0, 2))

        fb_rec = recs_by_code["SP-ELIG-LOW-FB"]
        self.assertFalse(fb_rec["orderpoint_configured"])
        self.assertEqual(fb_rec["rule_source"], "fallback_default")
        self.assertIsNone(fb_rec["min_qty"])
        self.assertIsNone(fb_rec["max_qty"])
        self.assertEqual(fb_rec["fallback_min_qty"], 10.0)
        self.assertEqual(fb_rec["fallback_target_qty"], 15.0)
        self.assertEqual(fb_rec["suggested_order_qty"], 9.0)
        self.assertEqual(fb_rec["estimated_cost"], round(9.0 * 30.0, 2))

        # Verify zero-stock prioritization and total estimated cost matches returned rows only
        test_codes = [r["default_code"] for r in res["recommendations"] if r["default_code"] in ("SP-ELIG-Z0", "SP-ELIG-BELOW", "SP-ELIG-LOW-FB")]
        self.assertEqual(test_codes[0], "SP-ELIG-Z0")
        self.assertEqual(
            res["estimated_replenishment_cost_shown"],
            round(sum(r["estimated_cost"] for r in res["recommendations"]), 2),
        )
