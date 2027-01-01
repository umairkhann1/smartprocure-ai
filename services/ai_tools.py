# -*- coding: utf-8 -*-
"""Read-only LangChain tools backed strictly by the caller's Odoo 19 ORM env.

Security rules enforced by every tool:
- Uses only the caller-supplied Odoo `env`.
- Never calls `sudo()`, `SUPERUSER_ID`, or raw SQL.
- Checks `check_access("read")` before querying models.
- Validates inputs and caps record limits.
- Strictly read-only: never creates, modifies, confirms, or cancels records.
"""

from datetime import date
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

DEFAULT_LIMIT = 20
MAX_LIMIT = 50
DEFAULT_LOW_STOCK_THRESHOLD = 10.0
DEFAULT_FALLBACK_MAX_ZERO_STOCK = 20.0
DEFAULT_FALLBACK_MAX_LOW_STOCK = 15.0
OPEN_MOVE_STATES = ("waiting", "confirmed", "partially_available", "assigned")


def _clamp_limit(limit: int, default: int = DEFAULT_LIMIT) -> int:
    try:
        val = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(val, MAX_LIMIT))


def _check_read(env, model_name: str):
    """Return model recordset after checking read access, or raise AccessError."""
    model = env[model_name]
    if hasattr(model, "check_access"):
        model.check_access("read")
    else:  # pragma: no cover - defensive fallback
        model.check_access_rights("read")
    return model


def _storable_domain(env) -> list:
    """Return domain matching storable inventory products in Odoo 19."""
    product_model = env["product.product"]
    if "is_storable" in product_model._fields:
        return [("type", "=", "consu"), ("is_storable", "=", True), ("active", "=", True)]
    return [("type", "=", "product"), ("active", "=", True)]


def _supplier_domain(env) -> list:
    """Return domain distinguishing actual suppliers from ordinary contacts."""
    partner_model = env["res.partner"]
    if "supplier_rank" in partner_model._fields:
        return [("supplier_rank", ">", 0), ("active", "=", True)]
    return [("active", "=", True)]


def _safe_error(tool_name: str, exc: Exception) -> dict[str, Any]:
    exc_type = type(exc).__name__
    if exc_type == "AccessError":
        return {
            "tool": tool_name,
            "error": "access_denied",
            "message": f"You do not have read permission for the required records ({exc}).",
        }
    return {
        "tool": tool_name,
        "error": exc_type,
        "message": str(exc),
    }


def _record(collector: dict[str, Any], key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Store tool output in the per-request collector for grounded responses."""
    collector.setdefault(key, []).append(payload)
    return payload


# ---------------------------------------------------------------------------
# Shared, single-source-of-truth Odoo 19 stock & procurement calculators
# ---------------------------------------------------------------------------

def _get_scope_locations(env, warehouse=None) -> tuple[set[int], str]:
    """Return deduplicated internal location IDs and human-readable scope label."""
    location_model = _check_read(env, "stock.location")
    company_id = env.company.id if env.company else False
    base_domain: list = [("usage", "=", "internal")]
    if company_id:
        base_domain.extend(["|", ("company_id", "=", False), ("company_id", "=", company_id)])

    if warehouse:
        locs = location_model.search(base_domain + [("id", "child_of", warehouse.lot_stock_id.id)])
        code = warehouse.code or ""
        label = f"{warehouse.name} ({code})" if code else warehouse.name
    else:
        locs = location_model.search(base_domain)
        company_name = env.company.name if env.company else "Company"
        label = f"All Internal Locations ({company_name})"
    return set(locs.ids), label


def _move_qty_in_product_uom(move, product) -> float:
    """Return the remaining planned quantity of an open move in product's base UoM."""
    if "product_qty" in move._fields and move.product_qty is not None:
        return max(float(move.product_qty), 0.0)
    raw_qty = float(move.product_uom_qty or 0.0)
    if move.product_uom and product.uom_id and move.product_uom.id != product.uom_id.id:
        try:
            return max(float(move.product_uom._compute_quantity(raw_qty, product.uom_id)), 0.0)
        except Exception:
            return max(raw_qty, 0.0)
    return max(raw_qty, 0.0)


def _compute_product_stock_snapshot(
    env,
    product,
    warehouse=None,
    scope_cache: tuple[set[int], str] | None = None,
) -> dict[str, Any]:
    """Compute consistent on-hand, reserved, incoming, outgoing, and forecast quantities.

    Rules:
    - On-hand stock sums deduplicated `stock.quant` rows strictly within the scope's
      internal locations (never double-counting nested locations).
    - Incoming moves include only open states (`waiting`, `confirmed`,
      `partially_available`, `assigned`) arriving INTO the scope from OUTSIDE the scope
      (excludes internal transfers between two locations in the same scope).
    - Outgoing moves include only open states leaving the scope to OUTSIDE the scope.
    - Deduplicates moves by record ID.
    """
    quant_model = _check_read(env, "stock.quant")
    move_model = _check_read(env, "stock.move")

    scope_loc_ids, scope_label = scope_cache or _get_scope_locations(env, warehouse=warehouse)
    if not scope_loc_ids:
        return {
            "warehouse_scope": scope_label,
            "on_hand_qty": 0.0,
            "reserved_qty": 0.0,
            "available_qty": 0.0,
            "incoming_qty": 0.0,
            "incoming_move_count": 0,
            "outgoing_qty": 0.0,
            "outgoing_move_count": 0,
            "forecast_qty": 0.0,
        }

    loc_id_list = list(scope_loc_ids)
    company_id = env.company.id if env.company else False

    quant_domain: list = [
        ("product_id", "=", product.id),
        ("location_id", "in", loc_id_list),
    ]
    if company_id:
        quant_domain.extend(["|", ("company_id", "=", False), ("company_id", "=", company_id)])
    quants = quant_model.search(quant_domain)

    seen_quant_ids: set[int] = set()
    on_hand = 0.0
    reserved = 0.0
    for qt in quants:
        if qt.id in seen_quant_ids:
            continue
        seen_quant_ids.add(qt.id)
        on_hand += float(qt.quantity or 0.0)
        reserved += float(qt.reserved_quantity or 0.0)

    move_base_domain: list = [
        ("product_id", "=", product.id),
        ("state", "in", list(OPEN_MOVE_STATES)),
    ]
    if company_id:
        move_base_domain.extend(["|", ("company_id", "=", False), ("company_id", "=", company_id)])

    in_moves = move_model.search(move_base_domain + [
        ("location_dest_id", "in", loc_id_list),
        ("location_id", "not in", loc_id_list),
    ])
    seen_in_ids: set[int] = set()
    incoming = 0.0
    for mv in in_moves:
        if mv.id in seen_in_ids:
            continue
        seen_in_ids.add(mv.id)
        incoming += _move_qty_in_product_uom(mv, product)

    out_moves = move_model.search(move_base_domain + [
        ("location_id", "in", loc_id_list),
        ("location_dest_id", "not in", loc_id_list),
    ])
    seen_out_ids: set[int] = set()
    outgoing = 0.0
    for mv in out_moves:
        if mv.id in seen_out_ids:
            continue
        seen_out_ids.add(mv.id)
        outgoing += _move_qty_in_product_uom(mv, product)

    available = on_hand - reserved
    forecast = on_hand + incoming - outgoing

    return {
        "warehouse_scope": scope_label,
        "on_hand_qty": round(on_hand, 2),
        "reserved_qty": round(reserved, 2),
        "available_qty": round(available, 2),
        "incoming_qty": round(incoming, 2),
        "incoming_move_count": len(seen_in_ids),
        "outgoing_qty": round(outgoing, 2),
        "outgoing_move_count": len(seen_out_ids),
        "forecast_qty": round(forecast, 2),
    }


def _calculate_replenishment(
    on_hand: float,
    incoming: float,
    outgoing: float,
    min_qty: float,
    max_qty: float,
    has_orderpoint: bool,
) -> dict[str, Any]:
    """Calculate explainable replenishment quantity and priority from explicit stock components."""
    forecast = round(on_hand + incoming - outgoing, 2)
    on_hand_r = round(on_hand, 2)
    in_r = round(incoming, 2)
    out_r = round(outgoing, 2)
    min_r = round(max(float(min_qty or 0.0), 0.0), 2)
    max_r = round(max(float(max_qty or 0.0), 0.0), 2)

    if has_orderpoint:
        rule_source = "reordering_rule"
        fallback_min_qty = None
        fallback_target_qty = None
        below_reorder = forecast < min_r
        if max_r > 0:
            target = max_r
            suggested = round(max(target - forecast, 0.0), 2) if below_reorder else 0.0
            formula = (
                f"Configured rule: target max ({target}) - forecast ({forecast}) = {suggested} "
                f"[forecast = on_hand ({on_hand_r}) + incoming ({in_r}) - outgoing ({out_r})]"
                if below_reorder
                else f"Configured rule: forecast ({forecast}) >= min ({min_r}); no replenishment needed"
            )
        else:
            target = min_r if min_r > 0 else DEFAULT_LOW_STOCK_THRESHOLD
            suggested = round(max(target - forecast, 0.0), 2) if below_reorder else 0.0
            formula = (
                f"Configured rule (no max set): target min ({target}) - forecast ({forecast}) = {suggested} "
                f"[forecast = on_hand ({on_hand_r}) + incoming ({in_r}) - outgoing ({out_r})]"
                if below_reorder
                else f"Configured rule (no max set): forecast ({forecast}) >= min ({min_r}); no replenishment needed"
            )
        if not below_reorder:
            reason = (
                "Zero on-hand stock — covered by incoming supply"
                if on_hand_r <= 0
                else "Forecast is at or above configured reordering rule minimum"
            )
        else:
            reason = (
                "Zero on-hand stock (reordering rule active)"
                if on_hand_r <= 0
                else "Forecast below configured reordering rule minimum"
            )
    else:
        rule_source = "fallback_default"
        fallback_min_qty = DEFAULT_LOW_STOCK_THRESHOLD
        target = DEFAULT_FALLBACK_MAX_ZERO_STOCK if on_hand_r <= 0 else DEFAULT_FALLBACK_MAX_LOW_STOCK
        fallback_target_qty = target
        below_reorder = forecast < DEFAULT_LOW_STOCK_THRESHOLD
        min_r = None
        max_r = None
        suggested = round(max(target - forecast, 0.0), 2) if below_reorder else 0.0
        formula = (
            f"No configured reordering rule; fallback target ({target}) - forecast ({forecast}) = {suggested} "
            f"[forecast = on_hand ({on_hand_r}) + incoming ({in_r}) - outgoing ({out_r})]"
            if below_reorder
            else f"No configured reordering rule; forecast ({forecast}) >= fallback threshold ({fallback_min_qty}); no replenishment needed"
        )
        if not below_reorder:
            reason = (
                "Zero on-hand stock — covered by incoming supply"
                if on_hand_r <= 0
                else f"Forecast is at or above fallback threshold ({fallback_min_qty})"
            )
        else:
            reason = (
                f"Out of stock (no reordering rule; fallback target {target})"
                if on_hand_r <= 0
                else f"Forecast below fallback threshold (< {fallback_min_qty}; fallback target {target})"
            )

    if on_hand_r <= 0 and suggested > 0:
        priority = "CRITICAL"
    elif on_hand_r <= 0:
        priority = "HIGH"
    elif has_orderpoint and below_reorder and suggested > 0:
        priority = "HIGH"
    elif below_reorder and suggested > 0:
        priority = "MEDIUM"
    else:
        priority = "LOW"

    return {
        "rule_source": rule_source,
        "forecast_qty": forecast,
        "min_qty": min_r,
        "max_qty": max_r,
        "fallback_min_qty": fallback_min_qty,
        "fallback_target_qty": fallback_target_qty,
        "target_qty": target,
        "suggested_order_qty": suggested,
        "below_reorder": below_reorder,
        "priority": priority,
        "reason": reason,
        "calculation_explanation": formula,
    }


def _select_best_supplier(env, product, order_qty: float) -> dict[str, Any]:
    """Select the lowest applicable supplier price respecting variant, validity dates, and MOQ."""
    supplierinfo_model = _check_read(env, "product.supplierinfo")
    today = date.today()
    company_id = env.company.id if env.company else False
    fallback_currency = env.company.currency_id.name if env.company and env.company.currency_id else ""

    domain: list = [
        ("product_tmpl_id", "=", product.product_tmpl_id.id),
        "|", ("product_id", "=", False), ("product_id", "=", product.id),
        ("partner_id.active", "=", True),
    ]
    if company_id:
        domain.extend(["|", ("company_id", "=", False), ("company_id", "=", company_id)])

    candidates = []
    for info in supplierinfo_model.search(domain):
        if info.date_start and info.date_start > today:
            continue
        if info.date_end and info.date_end < today:
            continue
        if not info.partner_id:
            continue
        candidates.append(info)

    if not candidates:
        return {
            "supplier_name": "No supplier configured",
            "unit_price": round(float(product.standard_price or 0.0), 2),
            "currency": fallback_currency,
            "min_qty": 0.0,
            "min_qty_met": True,
            "lead_time_days": None,
            "price_source": "product_standard_price_fallback",
            "note": "No active vendor pricelist entry found; using product cost as estimate.",
        }

    priced = [c for c in candidates if float(c.price or 0.0) > 0]
    pool = priced if priced else candidates

    effective_qty = float(order_qty or 0.0)
    eligible = [c for c in pool if float(c.min_qty or 0.0) <= effective_qty] if effective_qty > 0 else pool

    if eligible:
        best = min(
            eligible,
            key=lambda c: (float(c.price or 0.0), int(c.delay or 0), float(c.min_qty or 0.0)),
        )
        min_qty_met = True
        note = "Selected lowest valid supplier price meeting order quantity."
    else:
        best = min(
            pool,
            key=lambda c: (float(c.price or 0.0), float(c.min_qty or 0.0), int(c.delay or 0)),
        )
        min_qty_met = False
        note = (
            f"Suggested qty ({round(effective_qty, 2)}) is below minimum order qty "
            f"({round(float(best.min_qty or 0.0), 2)}) for {best.partner_id.name}."
        )

    return {
        "supplier_name": best.partner_id.name,
        "unit_price": round(float(best.price or 0.0), 2),
        "currency": best.currency_id.name if best.currency_id else fallback_currency,
        "min_qty": round(float(best.min_qty or 0.0), 2),
        "min_qty_met": min_qty_met,
        "lead_time_days": int(best.delay or 0),
        "price_source": "supplier_pricelist",
        "note": note,
    }


# ---------------------------------------------------------------------------
# Input schemas (Pydantic v2)
# ---------------------------------------------------------------------------

class SearchProductsInput(BaseModel):
    query: str = Field(..., min_length=1, description="Product name, SKU, or category keyword.")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


class ProductIdentifierInput(BaseModel):
    product_query: str = Field(..., min_length=1, description="Product name or internal reference (SKU).")


class LowStockInput(BaseModel):
    threshold: float = Field(
        default=DEFAULT_LOW_STOCK_THRESHOLD,
        ge=0.0,
        description="Fallback low-stock threshold for products without a reordering rule.",
    )
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


class LimitInput(BaseModel):
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


class StockMovementsInput(BaseModel):
    product_query: str = Field(default="", description="Optional product name or SKU filter.")
    limit: int = Field(default=20, ge=1, le=MAX_LIMIT)


class PurchaseOrdersInput(BaseModel):
    state: str = Field(
        default="",
        description="Optional state filter: draft, sent, to approve, purchase, done, cancel.",
    )
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


class PurchaseOrderDetailInput(BaseModel):
    po_name: str = Field(..., min_length=1, description="Purchase order reference, e.g. P00001.")


class SupplierSearchInput(BaseModel):
    query: str = Field(default="", description="Optional supplier name, email, or city filter.")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


class SupplierDetailInput(BaseModel):
    supplier_name: str = Field(..., min_length=1, description="Supplier name to look up.")


# ---------------------------------------------------------------------------
# Inventory tool builders
# ---------------------------------------------------------------------------

def build_inventory_tools(env, collector: dict[str, Any]) -> list:
    """Build the 8 read-only Inventory tools bound to the caller's Odoo env."""

    @tool
    def get_product_count() -> dict[str, Any]:
        """Count total active products, storable products, in-stock, low-stock, and out-of-stock products."""
        try:
            product_model = _check_read(env, "product.product")
            scope_cache = _get_scope_locations(env)
            all_active = product_model.search_count([("active", "=", True)])
            storable_products = product_model.search(_storable_domain(env))
            in_stock = 0
            out_of_stock = 0
            low_stock = 0
            total_on_hand = 0.0
            total_incoming = 0.0
            for p in storable_products:
                snap = _compute_product_stock_snapshot(env, p, scope_cache=scope_cache)
                on_hand = snap["on_hand_qty"]
                total_on_hand += on_hand
                total_incoming += snap["incoming_qty"]
                if on_hand > 0:
                    in_stock += 1
                    if on_hand <= DEFAULT_LOW_STOCK_THRESHOLD:
                        low_stock += 1
                else:
                    out_of_stock += 1
            return _record(collector, "product_count", {
                "warehouse_scope": scope_cache[1],
                "total_active_products": all_active,
                "storable_products": len(storable_products),
                "in_stock_count": in_stock,
                "out_of_stock_count": out_of_stock,
                "low_stock_at_or_below_10": low_stock,
                "total_on_hand_units": round(total_on_hand, 2),
                "total_incoming_units": round(total_incoming, 2),
            })
        except Exception as exc:
            return _safe_error("get_product_count", exc)

    @tool(args_schema=SearchProductsInput)
    def search_products(query: str, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """Search active products by name, internal reference (default_code), or category."""
        try:
            product_model = _check_read(env, "product.product")
            scope_cache = _get_scope_locations(env)
            q = (query or "").strip()
            if not q:
                return {"error": "invalid_input", "message": "Search query cannot be empty."}
            cap = _clamp_limit(limit)
            products = product_model.search([
                ("active", "=", True),
                "|", "|",
                ("name", "ilike", q),
                ("default_code", "ilike", q),
                ("categ_id.name", "ilike", q),
            ], limit=cap)
            items = []
            for p in products:
                snap = _compute_product_stock_snapshot(env, p, scope_cache=scope_cache)
                items.append({
                    "id": p.id,
                    "name": p.display_name,
                    "default_code": p.default_code or "",
                    "category": p.categ_id.complete_name if p.categ_id else "",
                    "warehouse_scope": snap["warehouse_scope"],
                    "qty_available": snap["on_hand_qty"],
                    "incoming_qty": snap["incoming_qty"],
                    "outgoing_qty": snap["outgoing_qty"],
                    "virtual_available": snap["forecast_qty"],
                    "standard_price": round(p.standard_price, 2),
                    "list_price": round(p.list_price, 2),
                    "uom": p.uom_id.name if p.uom_id else "",
                })
            return _record(collector, "search_products", {
                "query": q,
                "warehouse_scope": scope_cache[1],
                "count": len(items),
                "products": items,
            })
        except Exception as exc:
            return _safe_error("search_products", exc)

    @tool(args_schema=ProductIdentifierInput)
    def get_product_stock(product_query: str) -> dict[str, Any]:
        """Get detailed on-hand, forecasted, incoming, outgoing, and per-warehouse stock for a product."""
        try:
            product_model = _check_read(env, "product.product")
            quant_model = _check_read(env, "stock.quant")
            warehouse_model = _check_read(env, "stock.warehouse")
            scope_cache = _get_scope_locations(env)
            warehouses = warehouse_model.search([])
            q = (product_query or "").strip()
            if not q:
                return {"error": "invalid_input", "message": "Product query cannot be empty."}
            products = product_model.search([
                ("active", "=", True),
                "|", ("name", "ilike", q), ("default_code", "ilike", q),
            ], limit=10)
            if not products:
                return _record(collector, "product_stock", {
                    "query": q,
                    "count": 0,
                    "message": f"No product found matching '{q}'.",
                    "products": [],
                })
            results = []
            for p in products:
                snap = _compute_product_stock_snapshot(env, p, scope_cache=scope_cache)
                quants = quant_model.search([
                    ("product_id", "=", p.id),
                    ("location_id", "in", list(scope_cache[0])),
                ])
                by_location = []
                seen_qt = set()
                for qt in quants:
                    if qt.id in seen_qt:
                        continue
                    seen_qt.add(qt.id)
                    by_location.append({
                        "location": qt.location_id.complete_name,
                        "warehouse": qt.warehouse_id.name if qt.warehouse_id else "",
                        "quantity": round(qt.quantity, 2),
                        "reserved_quantity": round(qt.reserved_quantity, 2),
                        "available_quantity": round(qt.available_quantity, 2),
                    })
                by_warehouse = []
                for wh in warehouses:
                    wh_snap = _compute_product_stock_snapshot(env, p, warehouse=wh)
                    if wh_snap["on_hand_qty"] or wh_snap["incoming_qty"] or wh_snap["outgoing_qty"]:
                        by_warehouse.append(wh_snap)
                results.append({
                    "id": p.id,
                    "name": p.display_name,
                    "default_code": p.default_code or "",
                    "warehouse_scope": snap["warehouse_scope"],
                    "qty_available": snap["on_hand_qty"],
                    "reserved_qty": snap["reserved_qty"],
                    "available_qty": snap["available_qty"],
                    "virtual_available": snap["forecast_qty"],
                    "incoming_qty": snap["incoming_qty"],
                    "incoming_move_count": snap["incoming_move_count"],
                    "outgoing_qty": snap["outgoing_qty"],
                    "outgoing_move_count": snap["outgoing_move_count"],
                    "uom": p.uom_id.name if p.uom_id else "",
                    "by_warehouse": by_warehouse,
                    "locations": by_location,
                })
            return _record(collector, "product_stock", {
                "query": q,
                "warehouse_scope": scope_cache[1],
                "count": len(results),
                "products": results,
            })
        except Exception as exc:
            return _safe_error("get_product_stock", exc)

    @tool(args_schema=LowStockInput)
    def get_low_stock_products(
        threshold: float = DEFAULT_LOW_STOCK_THRESHOLD,
        limit: int = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        """Find storable products whose stock is below their reordering rule minimum or the threshold."""
        try:
            product_model = _check_read(env, "product.product")
            orderpoint_model = _check_read(env, "stock.warehouse.orderpoint")
            scope_cache = _get_scope_locations(env)
            cap = _clamp_limit(limit)
            thresh = max(0.0, float(threshold))

            # Map product_id -> orderpoint rules (sum min_qty only per distinct warehouse? Use max rule min per product)
            min_qty_by_product: dict[int, float] = {}
            max_qty_by_product: dict[int, float] = {}
            for op in orderpoint_model.search([]):
                pid = op.product_id.id
                min_qty_by_product[pid] = max(min_qty_by_product.get(pid, 0.0), float(op.product_min_qty or 0.0))
                max_qty_by_product[pid] = max(max_qty_by_product.get(pid, 0.0), float(op.product_max_qty or 0.0))

            products = product_model.search(_storable_domain(env))
            low_items = []
            for p in products:
                snap = _compute_product_stock_snapshot(env, p, scope_cache=scope_cache)
                on_hand = snap["on_hand_qty"]
                has_rule = p.id in min_qty_by_product
                cutoff = min_qty_by_product[p.id] if has_rule else thresh
                if on_hand < cutoff:
                    low_items.append({
                        "id": p.id,
                        "name": p.display_name,
                        "default_code": p.default_code or "",
                        "category": p.categ_id.name if p.categ_id else "",
                        "warehouse_scope": snap["warehouse_scope"],
                        "qty_available": on_hand,
                        "incoming_qty": snap["incoming_qty"],
                        "outgoing_qty": snap["outgoing_qty"],
                        "virtual_available": snap["forecast_qty"],
                        "threshold_used": round(cutoff, 2),
                        "max_qty": round(max_qty_by_product.get(p.id, 0.0), 2),
                        "threshold_source": "reordering_rule" if has_rule else "default_threshold",
                        "shortage": round(cutoff - on_hand, 2),
                        "uom": p.uom_id.name if p.uom_id else "",
                    })
            low_items.sort(key=lambda x: (0 if x["qty_available"] <= 0 else 1, x["qty_available"], -x["shortage"]))
            return _record(collector, "low_stock_products", {
                "warehouse_scope": scope_cache[1],
                "total_low_stock": len(low_items),
                "returned": min(len(low_items), cap),
                "products": low_items[:cap],
            })
        except Exception as exc:
            return _safe_error("get_low_stock_products", exc)

    @tool(args_schema=LimitInput)
    def get_out_of_stock_products(limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """List storable products that currently have zero or negative on-hand stock."""
        try:
            product_model = _check_read(env, "product.product")
            scope_cache = _get_scope_locations(env)
            cap = _clamp_limit(limit)
            products = product_model.search(_storable_domain(env))
            out_items = []
            for p in products:
                snap = _compute_product_stock_snapshot(env, p, scope_cache=scope_cache)
                if snap["on_hand_qty"] <= 0:
                    out_items.append({
                        "id": p.id,
                        "name": p.display_name,
                        "default_code": p.default_code or "",
                        "category": p.categ_id.name if p.categ_id else "",
                        "warehouse_scope": snap["warehouse_scope"],
                        "qty_available": snap["on_hand_qty"],
                        "incoming_qty": snap["incoming_qty"],
                        "outgoing_qty": snap["outgoing_qty"],
                        "virtual_available": snap["forecast_qty"],
                        "standard_price": round(p.standard_price, 2),
                        "uom": p.uom_id.name if p.uom_id else "",
                    })
            out_items.sort(key=lambda x: x["name"])
            return _record(collector, "out_of_stock_products", {
                "warehouse_scope": scope_cache[1],
                "total_out_of_stock": len(out_items),
                "returned": min(len(out_items), cap),
                "products": out_items[:cap],
            })
        except Exception as exc:
            return _safe_error("get_out_of_stock_products", exc)

    @tool
    def get_warehouse_stock() -> dict[str, Any]:
        """Compare inventory quantities, distinct products, and approximate cost value across warehouses."""
        try:
            warehouse_model = _check_read(env, "stock.warehouse")
            quant_model = _check_read(env, "stock.quant")
            warehouses = warehouse_model.search([])
            summary = []
            for wh in warehouses:
                loc_ids, label = _get_scope_locations(env, warehouse=wh)
                quants = quant_model.search([
                    ("location_id", "in", list(loc_ids)),
                    ("quantity", ">", 0),
                ])
                seen_qt = set()
                total_units = 0.0
                total_reserved = 0.0
                approx_value = 0.0
                product_ids = set()
                for qt in quants:
                    if qt.id in seen_qt:
                        continue
                    seen_qt.add(qt.id)
                    total_units += float(qt.quantity or 0.0)
                    total_reserved += float(qt.reserved_quantity or 0.0)
                    product_ids.add(qt.product_id.id)
                    approx_value += float(qt.quantity or 0.0) * float(qt.product_id.standard_price or 0.0)
                summary.append({
                    "warehouse_id": wh.id,
                    "name": wh.name,
                    "code": wh.code,
                    "warehouse_scope": label,
                    "distinct_products_in_stock": len(product_ids),
                    "total_units_on_hand": round(total_units, 2),
                    "total_reserved_units": round(total_reserved, 2),
                    "available_units": round(total_units - total_reserved, 2),
                    "estimated_inventory_value": round(approx_value, 2),
                })
            summary.sort(key=lambda x: x["total_units_on_hand"], reverse=True)
            currency = env.company.currency_id.name if env.company.currency_id else ""
            return _record(collector, "warehouse_stock", {
                "currency": currency,
                "warehouse_count": len(summary),
                "highest_inventory_warehouse": summary[0]["name"] if summary else "",
                "warehouses": summary,
            })
        except Exception as exc:
            return _safe_error("get_warehouse_stock", exc)

    @tool(args_schema=StockMovementsInput)
    def get_recent_stock_movements(product_query: str = "", limit: int = 20) -> dict[str, Any]:
        """Retrieve recent stock movements, optionally filtered by product name or SKU."""
        try:
            move_model = _check_read(env, "stock.move")
            cap = _clamp_limit(limit, default=20)
            domain: list = []
            q = (product_query or "").strip()
            if q:
                domain.extend([
                    "|",
                    ("product_id.name", "ilike", q),
                    ("product_id.default_code", "ilike", q),
                ])
            moves = move_model.search(domain, order="date desc, id desc", limit=cap)
            items = [{
                "id": m.id,
                "reference": m.reference or "",
                "origin": m.origin or "",
                "date": m.date.strftime("%Y-%m-%d %H:%M") if m.date else "",
                "product": m.product_id.display_name if m.product_id else "",
                "product_uom_qty": round(m.product_uom_qty, 2),
                "quantity_done": round(m.quantity, 2) if "quantity" in m._fields else 0.0,
                "uom": m.product_uom.name if m.product_uom else "",
                "from_location": m.location_id.complete_name if m.location_id else "",
                "to_location": m.location_dest_id.complete_name if m.location_dest_id else "",
                "state": m.state,
            } for m in moves]
            return _record(collector, "recent_stock_movements", {
                "count": len(items),
                "filter_product": q,
                "movements": items,
            })
        except Exception as exc:
            return _safe_error("get_recent_stock_movements", exc)

    @tool(args_schema=LimitInput)
    def get_reordering_rules(limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """Retrieve stock reordering rules (min/max quantities) and flag rules currently below minimum."""
        try:
            op_model = _check_read(env, "stock.warehouse.orderpoint")
            cap = _clamp_limit(limit)
            orderpoints = op_model.search([], limit=cap)
            items = []
            below_min_count = 0
            for op in orderpoints:
                wh_snap = _compute_product_stock_snapshot(env, op.product_id, warehouse=op.warehouse_id)
                qty_on_hand = wh_snap["on_hand_qty"]
                qty_incoming = wh_snap["incoming_qty"]
                qty_outgoing = wh_snap["outgoing_qty"]
                qty_forecast = wh_snap["forecast_qty"]
                repl = _calculate_replenishment(
                    on_hand=qty_on_hand,
                    incoming=qty_incoming,
                    outgoing=qty_outgoing,
                    min_qty=op.product_min_qty,
                    max_qty=op.product_max_qty,
                    has_orderpoint=True,
                )
                below_min = repl["below_reorder"]
                if below_min:
                    below_min_count += 1
                items.append({
                    "id": op.id,
                    "product": op.product_id.display_name if op.product_id else "",
                    "default_code": op.product_id.default_code or "",
                    "warehouse": op.warehouse_id.name if op.warehouse_id else "",
                    "warehouse_scope": wh_snap["warehouse_scope"],
                    "location": op.location_id.complete_name if op.location_id else "",
                    "min_qty": repl["min_qty"],
                    "max_qty": repl["max_qty"],
                    "qty_on_hand": qty_on_hand,
                    "incoming_qty": qty_incoming,
                    "outgoing_qty": qty_outgoing,
                    "qty_forecast": qty_forecast,
                    "qty_to_order": repl["suggested_order_qty"],
                    "below_min": below_min,
                    "calculation_explanation": repl["calculation_explanation"],
                })
            return _record(collector, "reordering_rules", {
                "total_returned": len(items),
                "below_min_count": below_min_count,
                "rules": items,
            })
        except Exception as exc:
            return _safe_error("get_reordering_rules", exc)

    return [
        get_product_count,
        search_products,
        get_product_stock,
        get_low_stock_products,
        get_out_of_stock_products,
        get_warehouse_stock,
        get_recent_stock_movements,
        get_reordering_rules,
    ]


# ---------------------------------------------------------------------------
# Procurement tool builders
# ---------------------------------------------------------------------------

def build_procurement_tools(env, collector: dict[str, Any]) -> list:
    """Build the 5 read-only Procurement tools bound to the caller's Odoo env."""

    @tool(args_schema=PurchaseOrdersInput)
    def get_purchase_orders(state: str = "", limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """Retrieve recent purchase orders, optionally filtered by state."""
        try:
            po_model = _check_read(env, "purchase.order")
            cap = _clamp_limit(limit)
            valid_states = {"draft", "sent", "to approve", "purchase", "done", "cancel"}
            domain: list = []
            st = (state or "").strip().lower()
            if st:
                if st not in valid_states:
                    return {
                        "error": "invalid_state",
                        "message": f"Invalid state '{st}'. Allowed: {sorted(valid_states)}.",
                    }
                domain.append(("state", "=", st))
            orders = po_model.search(domain, order="date_order desc, id desc", limit=cap)
            items = [{
                "name": po.name,
                "vendor": po.partner_id.name if po.partner_id else "",
                "state": po.state,
                "date_order": po.date_order.strftime("%Y-%m-%d") if po.date_order else "",
                "date_planned": po.date_planned.strftime("%Y-%m-%d") if po.date_planned else "",
                "amount_untaxed": round(po.amount_untaxed, 2),
                "amount_tax": round(po.amount_tax, 2),
                "amount_total": round(po.amount_total, 2),
                "currency": po.currency_id.name if po.currency_id else "",
                "line_count": len(po.order_line),
            } for po in orders]
            return _record(collector, "purchase_orders", {
                "filter_state": st or "all",
                "count": len(items),
                "orders": items,
            })
        except Exception as exc:
            return _safe_error("get_purchase_orders", exc)

    @tool(args_schema=PurchaseOrderDetailInput)
    def get_purchase_order_details(po_name: str) -> dict[str, Any]:
        """Get full details and line items for a specific purchase order by reference."""
        try:
            po_model = _check_read(env, "purchase.order")
            ref = (po_name or "").strip()
            if not ref:
                return {"error": "invalid_input", "message": "Purchase order reference is required."}
            po = po_model.search([("name", "ilike", ref)], limit=1)
            if not po:
                return _record(collector, "purchase_order_details", {
                    "found": False,
                    "message": f"No purchase order found matching '{ref}'.",
                })
            lines = [{
                "product": line.product_id.display_name if line.product_id else line.name,
                "product_qty": round(line.product_qty, 2),
                "qty_received": round(line.qty_received, 2),
                "qty_invoiced": round(line.qty_invoiced, 2),
                "price_unit": round(line.price_unit, 2),
                "price_subtotal": round(line.price_subtotal, 2),
                "uom": line.product_uom_id.name if "product_uom_id" in line._fields and line.product_uom_id else "",
            } for line in po.order_line]
            return _record(collector, "purchase_order_details", {
                "found": True,
                "name": po.name,
                "vendor": po.partner_id.name if po.partner_id else "",
                "state": po.state,
                "date_order": po.date_order.strftime("%Y-%m-%d") if po.date_order else "",
                "date_planned": po.date_planned.strftime("%Y-%m-%d") if po.date_planned else "",
                "amount_untaxed": round(po.amount_untaxed, 2),
                "amount_tax": round(po.amount_tax, 2),
                "amount_total": round(po.amount_total, 2),
                "currency": po.currency_id.name if po.currency_id else "",
                "origin": po.origin or "",
                "lines": lines,
            })
        except Exception as exc:
            return _safe_error("get_purchase_order_details", exc)

    @tool(args_schema=LimitInput)
    def get_pending_purchase_orders(limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """List pending purchase orders (draft RFQs, sent RFQs, waiting approval, or confirmed with unreceived qty)."""
        try:
            po_model = _check_read(env, "purchase.order")
            cap = _clamp_limit(limit)
            candidates = po_model.search(
                [("state", "in", ["draft", "sent", "to approve", "purchase"])],
                order="date_order desc, id desc",
                limit=MAX_LIMIT,
            )
            pending = []
            for po in candidates:
                unreceived_lines = sum(
                    1 for line in po.order_line if line.product_qty > line.qty_received
                )
                if po.state in ("draft", "sent", "to approve") or unreceived_lines > 0:
                    pending.append({
                        "name": po.name,
                        "vendor": po.partner_id.name if po.partner_id else "",
                        "state": po.state,
                        "date_order": po.date_order.strftime("%Y-%m-%d") if po.date_order else "",
                        "amount_total": round(po.amount_total, 2),
                        "currency": po.currency_id.name if po.currency_id else "",
                        "unreceived_lines": unreceived_lines,
                    })
            total_value = round(sum(p["amount_total"] for p in pending), 2)
            return _record(collector, "pending_purchase_orders", {
                "total_pending_count": len(pending),
                "total_pending_value": total_value,
                "returned": min(len(pending), cap),
                "orders": pending[:cap],
            })
        except Exception as exc:
            return _safe_error("get_pending_purchase_orders", exc)

    @tool
    def get_purchase_order_summary() -> dict[str, Any]:
        """Calculate exact purchase order counts and total values grouped by state using Odoo records."""
        try:
            po_model = _check_read(env, "purchase.order")
            orders = po_model.search([])
            by_state: dict[str, dict[str, Any]] = {}
            grand_total = 0.0
            active_total = 0.0
            for po in orders:
                st = po.state or "unknown"
                bucket = by_state.setdefault(st, {"count": 0, "amount_total": 0.0})
                bucket["count"] += 1
                bucket["amount_total"] = round(bucket["amount_total"] + po.amount_total, 2)
                grand_total += po.amount_total
                if st != "cancel":
                    active_total += po.amount_total
            currency = env.company.currency_id.name if env.company.currency_id else ""
            return _record(collector, "purchase_order_summary", {
                "currency": currency,
                "total_order_count": len(orders),
                "total_value_all_states": round(grand_total, 2),
                "total_value_excluding_cancelled": round(active_total, 2),
                "by_state": by_state,
            })
        except Exception as exc:
            return _safe_error("get_purchase_order_summary", exc)

    @tool(args_schema=LimitInput)
    def get_procurement_recommendations(limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """Analyze reordering rules, zero-stock, and low-stock products using shared stock & supplier calculations."""
        try:
            op_model = _check_read(env, "stock.warehouse.orderpoint")
            product_model = _check_read(env, "product.product")
            company_scope = _get_scope_locations(env)
            cap = _clamp_limit(limit)

            recommendations = []
            handled_product_ids: set[int] = set()

            # Priority 1: Products with configured reordering rules
            for op in op_model.search([]):
                p = op.product_id
                if not p:
                    continue
                handled_product_ids.add(p.id)
                wh_snap = _compute_product_stock_snapshot(env, p, warehouse=op.warehouse_id)
                co_snap = _compute_product_stock_snapshot(env, p, scope_cache=company_scope)
                repl = _calculate_replenishment(
                    on_hand=wh_snap["on_hand_qty"],
                    incoming=wh_snap["incoming_qty"],
                    outgoing=wh_snap["outgoing_qty"],
                    min_qty=op.product_min_qty,
                    max_qty=op.product_max_qty,
                    has_orderpoint=True,
                )
                if not repl["below_reorder"] or repl["suggested_order_qty"] <= 0:
                    continue

                suggested_qty = repl["suggested_order_qty"]
                supplier = _select_best_supplier(env, p, suggested_qty)
                est_cost = round(suggested_qty * supplier["unit_price"], 2)

                recommendations.append({
                    "priority": repl["priority"],
                    "product": p.display_name,
                    "default_code": p.default_code or "",
                    "warehouse": op.warehouse_id.name if op.warehouse_id else "",
                    "warehouse_scope": wh_snap["warehouse_scope"],
                    "orderpoint_configured": True,
                    "rule_source": repl["rule_source"],
                    "qty_on_hand": wh_snap["on_hand_qty"],
                    "company_qty_on_hand": co_snap["on_hand_qty"],
                    "incoming_qty": wh_snap["incoming_qty"],
                    "company_incoming_qty": co_snap["incoming_qty"],
                    "outgoing_qty": wh_snap["outgoing_qty"],
                    "forecast_qty": repl["forecast_qty"],
                    "min_qty": repl["min_qty"],
                    "max_qty": repl["max_qty"],
                    "fallback_min_qty": None,
                    "fallback_target_qty": None,
                    "suggested_order_qty": suggested_qty,
                    "preferred_supplier": supplier["supplier_name"],
                    "supplier_min_qty": supplier["min_qty"],
                    "supplier_min_qty_met": supplier["min_qty_met"],
                    "supplier_lead_time_days": supplier["lead_time_days"],
                    "unit_price": supplier["unit_price"],
                    "price_source": supplier["price_source"],
                    "supplier_note": supplier["note"],
                    "currency": supplier["currency"],
                    "estimated_cost": est_cost,
                    "reason": repl["reason"],
                    "calculation_explanation": repl["calculation_explanation"],
                })

            # Priority 2: Other storable products with forecast strictly below fallback threshold
            for p in product_model.search(_storable_domain(env)):
                if p.id in handled_product_ids:
                    continue
                co_snap = _compute_product_stock_snapshot(env, p, scope_cache=company_scope)
                repl = _calculate_replenishment(
                    on_hand=co_snap["on_hand_qty"],
                    incoming=co_snap["incoming_qty"],
                    outgoing=co_snap["outgoing_qty"],
                    min_qty=DEFAULT_LOW_STOCK_THRESHOLD,
                    max_qty=0.0,
                    has_orderpoint=False,
                )
                if not repl["below_reorder"] or repl["suggested_order_qty"] <= 0:
                    continue

                suggested_qty = repl["suggested_order_qty"]
                supplier = _select_best_supplier(env, p, suggested_qty)
                est_cost = round(suggested_qty * supplier["unit_price"], 2)

                recommendations.append({
                    "priority": repl["priority"],
                    "product": p.display_name,
                    "default_code": p.default_code or "",
                    "warehouse": "",
                    "warehouse_scope": co_snap["warehouse_scope"],
                    "orderpoint_configured": False,
                    "rule_source": repl["rule_source"],
                    "qty_on_hand": co_snap["on_hand_qty"],
                    "company_qty_on_hand": co_snap["on_hand_qty"],
                    "incoming_qty": co_snap["incoming_qty"],
                    "company_incoming_qty": co_snap["incoming_qty"],
                    "outgoing_qty": co_snap["outgoing_qty"],
                    "forecast_qty": repl["forecast_qty"],
                    "min_qty": None,
                    "max_qty": None,
                    "fallback_min_qty": repl["fallback_min_qty"],
                    "fallback_target_qty": repl["fallback_target_qty"],
                    "suggested_order_qty": suggested_qty,
                    "preferred_supplier": supplier["supplier_name"],
                    "supplier_min_qty": supplier["min_qty"],
                    "supplier_min_qty_met": supplier["min_qty_met"],
                    "supplier_lead_time_days": supplier["lead_time_days"],
                    "unit_price": supplier["unit_price"],
                    "price_source": supplier["price_source"],
                    "supplier_note": supplier["note"],
                    "currency": supplier["currency"],
                    "estimated_cost": est_cost,
                    "reason": repl["reason"],
                    "calculation_explanation": repl["calculation_explanation"],
                })

            # Prioritize zero-stock products first, then priority rank, then estimated cost descending
            order_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
            recommendations.sort(
                key=lambda x: (
                    0 if x["qty_on_hand"] <= 0 else 1,
                    order_rank.get(x["priority"], 9),
                    -x["estimated_cost"],
                )
            )
            currency = env.company.currency_id.name if env.company.currency_id else ""
            total_est = round(sum(r["estimated_cost"] for r in recommendations[:cap]), 2)
            return _record(collector, "procurement_recommendations", {
                "currency": currency,
                "warehouse_scope": company_scope[1],
                "total_recommendations": len(recommendations),
                "returned": min(len(recommendations), cap),
                "estimated_replenishment_cost_shown": total_est,
                "recommendations": recommendations[:cap],
            })
        except Exception as exc:
            return _safe_error("get_procurement_recommendations", exc)

    return [
        get_purchase_orders,
        get_purchase_order_details,
        get_pending_purchase_orders,
        get_purchase_order_summary,
        get_procurement_recommendations,
    ]


# ---------------------------------------------------------------------------
# Supplier tool builders
# ---------------------------------------------------------------------------

def build_supplier_tools(env, collector: dict[str, Any]) -> list:
    """Build the 4 read-only Supplier tools bound to the caller's Odoo env."""

    @tool(args_schema=SupplierSearchInput)
    def search_suppliers(query: str = "", limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """Search registered suppliers (vendors) in Odoo, distinguishing them from ordinary contacts."""
        try:
            partner_model = _check_read(env, "res.partner")
            cap = _clamp_limit(limit)
            domain = _supplier_domain(env)
            q = (query or "").strip()
            if q:
                domain.extend([
                    "|", "|",
                    ("name", "ilike", q),
                    ("email", "ilike", q),
                    ("city", "ilike", q),
                ])
            suppliers = partner_model.search(domain, order="name asc", limit=cap)
            items = [{
                "id": s.id,
                "name": s.name,
                "email": s.email or "",
                "phone": s.phone or "",
                "city": s.city or "",
                "country": s.country_id.name if s.country_id else "",
                "supplier_rank": getattr(s, "supplier_rank", 0),
            } for s in suppliers]
            return _record(collector, "suppliers", {
                "query": q,
                "count": len(items),
                "suppliers": items,
            })
        except Exception as exc:
            return _safe_error("search_suppliers", exc)

    @tool(args_schema=ProductIdentifierInput)
    def get_product_suppliers(product_query: str) -> dict[str, Any]:
        """Find suppliers associated with a product using Odoo's vendor pricelist (product.supplierinfo)."""
        try:
            product_model = _check_read(env, "product.product")
            supplierinfo_model = _check_read(env, "product.supplierinfo")
            q = (product_query or "").strip()
            if not q:
                return {"error": "invalid_input", "message": "Product query cannot be empty."}
            products = product_model.search([
                ("active", "=", True),
                "|", ("name", "ilike", q), ("default_code", "ilike", q),
            ], limit=10)
            if not products:
                return _record(collector, "product_suppliers", {
                    "query": q,
                    "count": 0,
                    "message": f"No product found matching '{q}'.",
                    "products": [],
                })
            results = []
            for p in products:
                infos = supplierinfo_model.search(
                    [("product_tmpl_id", "=", p.product_tmpl_id.id)],
                    order="price asc, delay asc",
                )
                vendors = [{
                    "supplier_name": info.partner_id.name if info.partner_id else "",
                    "price": round(info.price, 2),
                    "currency": info.currency_id.name if info.currency_id else "",
                    "min_qty": round(info.min_qty, 2),
                    "lead_time_days": info.delay,
                } for info in infos]
                results.append({
                    "product": p.display_name,
                    "default_code": p.default_code or "",
                    "supplier_count": len(vendors),
                    "suppliers": vendors,
                })
            return _record(collector, "product_suppliers", {
                "query": q,
                "count": len(results),
                "products": results,
            })
        except Exception as exc:
            return _safe_error("get_product_suppliers", exc)

    @tool(args_schema=SupplierDetailInput)
    def get_supplier_details(supplier_name: str) -> dict[str, Any]:
        """Get contact details, supplied products, and purchase order count for a specific supplier."""
        try:
            partner_model = _check_read(env, "res.partner")
            supplierinfo_model = _check_read(env, "product.supplierinfo")
            po_model = _check_read(env, "purchase.order")
            q = (supplier_name or "").strip()
            if not q:
                return {"error": "invalid_input", "message": "Supplier name is required."}
            domain = _supplier_domain(env) + [("name", "ilike", q)]
            supplier = partner_model.search(domain, limit=1)
            if not supplier:
                return _record(collector, "supplier_details", {
                    "found": False,
                    "message": f"No supplier found matching '{q}'.",
                })
            infos = supplierinfo_model.search([("partner_id", "=", supplier.id)], limit=30)
            supplied_products = [{
                "product": info.product_tmpl_id.name,
                "price": round(info.price, 2),
                "currency": info.currency_id.name if info.currency_id else "",
                "min_qty": round(info.min_qty, 2),
                "lead_time_days": info.delay,
            } for info in infos]
            po_count = po_model.search_count([("partner_id", "=", supplier.id)])
            return _record(collector, "supplier_details", {
                "found": True,
                "name": supplier.name,
                "email": supplier.email or "",
                "phone": supplier.phone or "",
                "street": supplier.street or "",
                "city": supplier.city or "",
                "country": supplier.country_id.name if supplier.country_id else "",
                "purchase_order_count": po_count,
                "supplied_products_count": len(supplied_products),
                "supplied_products": supplied_products,
            })
        except Exception as exc:
            return _safe_error("get_supplier_details", exc)

    @tool(args_schema=ProductIdentifierInput)
    def compare_product_suppliers(product_query: str) -> dict[str, Any]:
        """Compare supplier prices, minimum order quantities, and lead times for a product."""
        try:
            product_model = _check_read(env, "product.product")
            supplierinfo_model = _check_read(env, "product.supplierinfo")
            q = (product_query or "").strip()
            if not q:
                return {"error": "invalid_input", "message": "Product query cannot be empty."}
            products = product_model.search([
                ("active", "=", True),
                "|", ("name", "ilike", q), ("default_code", "ilike", q),
            ], limit=5)
            if not products:
                return _record(collector, "compare_product_suppliers", {
                    "query": q,
                    "count": 0,
                    "message": f"No product found matching '{q}'.",
                    "comparisons": [],
                })
            comparisons = []
            for p in products:
                infos = supplierinfo_model.search(
                    [("product_tmpl_id", "=", p.product_tmpl_id.id)],
                    order="price asc, delay asc",
                )
                offers = [{
                    "supplier_name": info.partner_id.name if info.partner_id else "",
                    "price": round(info.price, 2),
                    "currency": info.currency_id.name if info.currency_id else "",
                    "min_qty": round(info.min_qty, 2),
                    "lead_time_days": info.delay,
                } for info in infos]
                lowest_price = min(offers, key=lambda x: x["price"])["supplier_name"] if offers else ""
                fastest = min(offers, key=lambda x: x["lead_time_days"])["supplier_name"] if offers else ""
                comparisons.append({
                    "product": p.display_name,
                    "default_code": p.default_code or "",
                    "offers": offers,
                    "lowest_price_supplier": lowest_price,
                    "fastest_lead_time_supplier": fastest,
                })
            return _record(collector, "compare_product_suppliers", {
                "query": q,
                "count": len(comparisons),
                "comparisons": comparisons,
            })
        except Exception as exc:
            return _safe_error("compare_product_suppliers", exc)

    return [
        search_suppliers,
        get_product_suppliers,
        get_supplier_details,
        compare_product_suppliers,
    ]
