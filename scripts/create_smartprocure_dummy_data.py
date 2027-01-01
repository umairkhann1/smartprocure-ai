# -*- coding: utf-8 -*-
"""Idempotent dummy data generator for SmartProcure AI (Odoo 19).

Run manually via Odoo shell (recommended as an administrator user):
    cd /home/umair/odoo-19.0
    ./.venv/bin/python odoo-bin shell -c debian/odoo.conf -d smartprocure19 \
        --no-http < custom_addons/smartprocure_ai/scripts/create_smartprocure_dummy_data.py

Safety rules:
- Uses standard Odoo ORM only (no sudo(), no SUPERUSER_ID, no raw SQL).
- Idempotent: re-running skips records identified by reliable unique keys.
- Never runs automatically during module installation.
- Uses valid Odoo 19 inventory and purchase workflows.
"""

from datetime import datetime, timedelta

from odoo.exceptions import AccessError


CATEGORIES = [
    "Electronics",
    "Computer Accessories",
    "Office Equipment",
    "Networking Equipment",
    "Storage Devices",
]

SUPPLIERS = [
    ("SP-SUP-001", "TechNova Distribution", "orders@technova.example.com", "+1-555-0101", "Austin", "US"),
    ("SP-SUP-002", "Apex Hardware Supply", "sales@apexhw.example.com", "+1-555-0102", "Seattle", "US"),
    ("SP-SUP-003", "NetCore Systems Ltd", "rfq@netcore.example.com", "+1-555-0103", "San Jose", "US"),
    ("SP-SUP-004", "PrimeOffice Solutions", "procurement@primeoffice.example.com", "+1-555-0104", "Chicago", "US"),
    ("SP-SUP-005", "DataVault Components", "vendors@datavault.example.com", "+1-555-0105", "Denver", "US"),
    ("SP-SUP-006", "GlobalByte Imports", "supply@globalbyte.example.com", "+1-555-0106", "Newark", "US"),
    ("SP-SUP-007", "Meridian Peripherals", "desk@meridianp.example.com", "+1-555-0107", "Boston", "US"),
    ("SP-SUP-008", "PowerGrid Office Tech", "sales@powergrid.example.com", "+1-555-0108", "Dallas", "US"),
    ("SP-SUP-009", "CloudLink Networking", "quotes@cloudlink.example.com", "+1-555-0109", "Atlanta", "US"),
    ("SP-SUP-010", "OptiStore Wholesale", "orders@optistore.example.com", "+1-555-0110", "Phoenix", "US"),
]

# (sku, name, category, cost, sale_price, qty_wh1, qty_wh2, supplier_refs)
PRODUCTS = [
    # Electronics (6)
    ("SP-ELE-001", "Business Laptop 14-inch Pro", "Electronics", 780.0, 1199.0, 4, 2, ["SP-SUP-001", "SP-SUP-002"]),
    ("SP-ELE-002", "Workstation Desktop PC i7", "Electronics", 920.0, 1450.0, 12, 6, ["SP-SUP-001", "SP-SUP-006"]),
    ("SP-ELE-003", "27-inch 4K IPS Monitor", "Electronics", 290.0, 449.0, 0, 0, ["SP-SUP-002", "SP-SUP-007"]),
    ("SP-ELE-004", "Ultrabook Laptop 13-inch Air", "Electronics", 690.0, 1049.0, 3, 1, ["SP-SUP-001", "SP-SUP-006"]),
    ("SP-ELE-005", "Mini Desktop Computer i5", "Electronics", 480.0, 729.0, 18, 10, ["SP-SUP-002"]),
    ("SP-ELE-006", "24-inch Full HD Office Monitor", "Electronics", 145.0, 229.0, 22, 14, ["SP-SUP-007"]),
    # Computer Accessories (6)
    ("SP-ACC-001", "Mechanical Wireless Keyboard", "Computer Accessories", 55.0, 95.0, 5, 2, ["SP-SUP-007", "SP-SUP-001"]),
    ("SP-ACC-002", "Ergonomic Wireless Mouse", "Computer Accessories", 24.0, 45.0, 45, 25, ["SP-SUP-007"]),
    ("SP-ACC-003", "USB-C Docking Station 11-in-1", "Computer Accessories", 72.0, 129.0, 0, 0, ["SP-SUP-001", "SP-SUP-006"]),
    ("SP-ACC-004", "Noise-Cancelling USB Headset", "Computer Accessories", 48.0, 89.0, 16, 8, ["SP-SUP-007", "SP-SUP-004"]),
    ("SP-ACC-005", "1080p Conference Webcam", "Computer Accessories", 38.0, 69.0, 6, 3, ["SP-SUP-007"]),
    ("SP-ACC-006", "Adjustable Aluminum Laptop Stand", "Computer Accessories", 22.0, 42.0, 30, 20, ["SP-SUP-004"]),
    # Office Equipment (6)
    ("SP-OFF-001", "Monochrome Laser Printer", "Office Equipment", 185.0, 299.0, 2, 1, ["SP-SUP-004", "SP-SUP-008"]),
    ("SP-OFF-002", "All-in-One Color Inkjet Printer", "Office Equipment", 210.0, 339.0, 0, 0, ["SP-SUP-004", "SP-SUP-008"]),
    ("SP-OFF-003", "Line-Interactive UPS 1500VA", "Office Equipment", 155.0, 249.0, 4, 2, ["SP-SUP-008", "SP-SUP-002"]),
    ("SP-OFF-004", "Heavy-Duty Paper Shredder", "Office Equipment", 95.0, 165.0, 14, 7, ["SP-SUP-004"]),
    ("SP-OFF-005", "Smart LED Meeting Projector", "Office Equipment", 420.0, 689.0, 8, 4, ["SP-SUP-008"]),
    ("SP-OFF-006", "Desktop Barcode Label Printer", "Office Equipment", 115.0, 189.0, 11, 5, ["SP-SUP-004", "SP-SUP-008"]),
    # Networking Equipment (6)
    ("SP-NET-001", "Wi-Fi 6 Dual-Band Business Router", "Networking Equipment", 98.0, 169.0, 3, 2, ["SP-SUP-003", "SP-SUP-009"]),
    ("SP-NET-002", "24-Port Managed Gigabit Switch", "Networking Equipment", 175.0, 295.0, 0, 0, ["SP-SUP-003", "SP-SUP-009"]),
    ("SP-NET-003", "8-Port PoE+ Network Switch", "Networking Equipment", 85.0, 149.0, 15, 9, ["SP-SUP-009"]),
    ("SP-NET-004", "Ceiling-Mount Wi-Fi Access Point", "Networking Equipment", 110.0, 189.0, 6, 4, ["SP-SUP-003", "SP-SUP-009"]),
    ("SP-NET-005", "Cat6A Ethernet Patch Cable 5m", "Networking Equipment", 6.5, 14.0, 120, 80, ["SP-SUP-009"]),
    ("SP-NET-006", "Firewall Security Appliance", "Networking Equipment", 340.0, 560.0, 5, 2, ["SP-SUP-003"]),
    # Storage Devices (6)
    ("SP-STR-001", "1TB NVMe M.2 Internal SSD", "Storage Devices", 68.0, 119.0, 4, 3, ["SP-SUP-005", "SP-SUP-010"]),
    ("SP-STR-002", "2TB External Portable Hard Drive", "Storage Devices", 62.0, 105.0, 28, 16, ["SP-SUP-005", "SP-SUP-010"]),
    ("SP-STR-003", "32GB DDR5 RAM Kit (2x16GB)", "Storage Devices", 94.0, 159.0, 0, 0, ["SP-SUP-005", "SP-SUP-010"]),
    ("SP-STR-004", "4-Bay Network Attached Storage", "Storage Devices", 380.0, 599.0, 7, 3, ["SP-SUP-005", "SP-SUP-006"]),
    ("SP-STR-005", "512GB SATA III Internal SSD", "Storage Devices", 36.0, 64.0, 35, 22, ["SP-SUP-010"]),
    ("SP-STR-006", "128GB Encrypted USB Flash Drive", "Storage Devices", 18.0, 34.0, 60, 40, ["SP-SUP-010"]),
]

# 10 Reordering rules: (sku, min_qty, max_qty)
REORDER_RULES = [
    ("SP-ELE-001", 10.0, 30.0),
    ("SP-ELE-003", 8.0, 24.0),
    ("SP-ELE-004", 8.0, 20.0),
    ("SP-ACC-001", 15.0, 50.0),
    ("SP-ACC-003", 10.0, 30.0),
    ("SP-OFF-001", 6.0, 18.0),
    ("SP-OFF-003", 8.0, 20.0),
    ("SP-NET-001", 10.0, 25.0),
    ("SP-NET-002", 6.0, 18.0),
    ("SP-STR-001", 12.0, 40.0),
]

# 15 Purchase orders: (origin_key, supplier_ref, target_state, days_ago, lines[(sku, qty)])
PURCHASE_ORDERS = [
    ("SP-PO-001", "SP-SUP-001", "purchase", 30, [("SP-ELE-001", 8), ("SP-ELE-002", 4)]),
    ("SP-PO-002", "SP-SUP-002", "purchase", 25, [("SP-ELE-005", 10), ("SP-OFF-003", 6)]),
    ("SP-PO-003", "SP-SUP-003", "purchase", 22, [("SP-NET-001", 10), ("SP-NET-006", 3)]),
    ("SP-PO-004", "SP-SUP-004", "purchase", 18, [("SP-OFF-004", 8), ("SP-OFF-006", 6)]),
    ("SP-PO-005", "SP-SUP-005", "purchase", 15, [("SP-STR-001", 15), ("SP-STR-002", 12)]),
    ("SP-PO-006", "SP-SUP-007", "purchase", 12, [("SP-ACC-002", 30), ("SP-ACC-004", 12)]),
    ("SP-PO-007", "SP-SUP-009", "purchase", 10, [("SP-NET-003", 10), ("SP-NET-005", 80)]),
    ("SP-PO-008", "SP-SUP-001", "sent", 7, [("SP-ELE-003", 10), ("SP-ACC-003", 15)]),
    ("SP-PO-009", "SP-SUP-003", "sent", 5, [("SP-NET-002", 8), ("SP-NET-004", 6)]),
    ("SP-PO-010", "SP-SUP-008", "sent", 4, [("SP-OFF-001", 6), ("SP-OFF-002", 5)]),
    ("SP-PO-011", "SP-SUP-005", "draft", 3, [("SP-STR-003", 14), ("SP-STR-004", 4)]),
    ("SP-PO-012", "SP-SUP-006", "draft", 2, [("SP-ELE-004", 6), ("SP-ELE-006", 10)]),
    ("SP-PO-013", "SP-SUP-010", "draft", 1, [("SP-STR-005", 20), ("SP-STR-006", 25)]),
    ("SP-PO-014", "SP-SUP-004", "cancel", 20, [("SP-OFF-005", 5)]),
    ("SP-PO-015", "SP-SUP-007", "cancel", 14, [("SP-ACC-001", 20), ("SP-ACC-005", 10)]),
]


def _bump_stat(stats, bucket, created):
    stats[bucket]["created" if created else "skipped"] += 1


def generate_dummy_data(env):
    stats = {
        "categories": {"created": 0, "skipped": 0},
        "warehouses": {"created": 0, "skipped": 0},
        "suppliers": {"created": 0, "skipped": 0},
        "products": {"created": 0, "skipped": 0},
        "supplierinfo": {"created": 0, "skipped": 0},
        "stock_quants": {"created": 0, "skipped": 0},
        "orderpoints": {"created": 0, "skipped": 0},
        "purchase_orders": {"created": 0, "skipped": 0},
        "stock_pickings": {"created": 0, "skipped": 0},
        "stock_moves": {"created": 0, "skipped": 0},
    }

    # 1. Categories (5)
    categ_model = env["product.category"]
    categories = {}
    for name in CATEGORIES:
        rec = categ_model.search([("name", "=", name)], limit=1)
        if not rec:
            rec = categ_model.create({"name": name})
            _bump_stat(stats, "categories", True)
        else:
            _bump_stat(stats, "categories", False)
        categories[name] = rec

    # 2. Warehouses (2 total; reuse existing first)
    wh_model = env["stock.warehouse"]
    existing_whs = wh_model.search([("company_id", "=", env.company.id)], order="id asc", limit=2)
    if len(existing_whs) >= 2:
        wh1, wh2 = existing_whs[0], existing_whs[1]
        _bump_stat(stats, "warehouses", False)
        _bump_stat(stats, "warehouses", False)
    else:
        if len(existing_whs) == 1:
            wh1 = existing_whs[0]
            _bump_stat(stats, "warehouses", False)
        else:
            wh1 = wh_model.create({"name": "Main Warehouse", "code": "SPWH1"})
            _bump_stat(stats, "warehouses", True)
        wh2 = wh_model.search([("code", "=", "SPWH2")], limit=1)
        if not wh2:
            wh2 = wh_model.create({"name": "Secondary Distribution Hub", "code": "SPWH2"})
            _bump_stat(stats, "warehouses", True)
        else:
            _bump_stat(stats, "warehouses", False)

    # 3. Suppliers (10)
    partner_model = env["res.partner"]
    country_model = env["res.country"]
    suppliers = {}
    for ref, name, email, phone, city, country_code in SUPPLIERS:
        rec = partner_model.search([("ref", "=", ref)], limit=1)
        if not rec:
            country = country_model.search([("code", "=", country_code)], limit=1)
            vals = {
                "ref": ref,
                "name": name,
                "email": email,
                "phone": phone,
                "city": city,
                "is_company": True,
                "country_id": country.id if country else False,
            }
            if "supplier_rank" in partner_model._fields:
                vals["supplier_rank"] = 1
            rec = partner_model.create(vals)
            _bump_stat(stats, "suppliers", True)
        else:
            if "supplier_rank" in partner_model._fields and rec.supplier_rank < 1:
                rec.write({"supplier_rank": 1})
            _bump_stat(stats, "suppliers", False)
        suppliers[ref] = rec

    # 4. Products (30) + Vendor Pricelist (product.supplierinfo)
    product_model = env["product.product"]
    si_model = env["product.supplierinfo"]
    quant_model = env["stock.quant"]
    products = {}
    has_is_storable = "is_storable" in product_model._fields

    for sku, name, categ_name, cost, sale_price, qty_wh1, qty_wh2, sup_refs in PRODUCTS:
        prod = product_model.search([("default_code", "=", sku)], limit=1)
        if not prod:
            vals = {
                "name": name,
                "default_code": sku,
                "categ_id": categories[categ_name].id,
                "standard_price": cost,
                "list_price": sale_price,
                "type": "consu" if has_is_storable else "product",
            }
            if has_is_storable:
                vals["is_storable"] = True
            prod = product_model.create(vals)
            _bump_stat(stats, "products", True)
        else:
            _bump_stat(stats, "products", False)
        products[sku] = prod

        # Vendor relationships
        for idx, sref in enumerate(sup_refs):
            partner = suppliers[sref]
            existing_si = si_model.search([
                ("product_tmpl_id", "=", prod.product_tmpl_id.id),
                ("partner_id", "=", partner.id),
            ], limit=1)
            if not existing_si:
                vendor_price = round(cost * (1.0 + idx * 0.04), 2)
                lead_days = 5 + idx * 3
                si_model.create({
                    "partner_id": partner.id,
                    "product_tmpl_id": prod.product_tmpl_id.id,
                    "price": vendor_price,
                    "min_qty": 1.0 if idx == 0 else 5.0,
                    "delay": lead_days,
                })
                _bump_stat(stats, "supplierinfo", True)
            else:
                _bump_stat(stats, "supplierinfo", False)

        # Initial stock quantities via valid inventory adjustment workflow
        for wh, target_qty in ((wh1, qty_wh1), (wh2, qty_wh2)):
            if target_qty <= 0:
                continue
            existing_q = quant_model.search([
                ("product_id", "=", prod.id),
                ("location_id", "=", wh.lot_stock_id.id),
            ], limit=1)
            if not existing_q or existing_q.quantity == 0:
                q_rec = quant_model.with_context(inventory_mode=True).create({
                    "product_id": prod.id,
                    "location_id": wh.lot_stock_id.id,
                    "inventory_quantity": float(target_qty),
                })
                q_rec.action_apply_inventory()
                _bump_stat(stats, "stock_quants", True)
            else:
                _bump_stat(stats, "stock_quants", False)

    # 5. Reordering rules (10)
    op_model = env["stock.warehouse.orderpoint"]
    for sku, min_qty, max_qty in REORDER_RULES:
        prod = products[sku]
        existing_op = op_model.search([
            ("product_id", "=", prod.id),
            ("warehouse_id", "=", wh1.id),
        ], limit=1)
        if not existing_op:
            op_model.create({
                "product_id": prod.id,
                "warehouse_id": wh1.id,
                "location_id": wh1.lot_stock_id.id,
                "product_min_qty": min_qty,
                "product_max_qty": max_qty,
            })
            _bump_stat(stats, "orderpoints", True)
        else:
            _bump_stat(stats, "orderpoints", False)

    # 6. Purchase orders (15) across draft, sent, purchase, cancel
    po_model = env["purchase.order"]
    now = datetime.now()
    for origin_key, sup_ref, target_state, days_ago, lines in PURCHASE_ORDERS:
        existing_po = po_model.search([("origin", "=", origin_key)], limit=1)
        if existing_po:
            _bump_stat(stats, "purchase_orders", False)
            continue

        partner = suppliers[sup_ref]
        order_date = now - timedelta(days=days_ago)
        order_lines = []
        for sku, qty in lines:
            prod = products[sku]
            order_lines.append((0, 0, {
                "product_id": prod.id,
                "product_qty": float(qty),
                "price_unit": prod.standard_price,
                "date_planned": order_date + timedelta(days=7),
            }))

        po = po_model.create({
            "partner_id": partner.id,
            "origin": origin_key,
            "date_order": order_date,
            "order_line": order_lines,
        })

        if target_state == "sent":
            po.write({"state": "sent"})
        elif target_state == "purchase":
            po.button_confirm()
        elif target_state == "cancel":
            po.button_cancel()

        _bump_stat(stats, "purchase_orders", True)

    # 7. Additional internal stock transfer pickings to reach ~50 meaningful stock movements
    picking_model = env["stock.picking"]
    picking_type = env["stock.picking.type"].search([
        ("code", "=", "internal"),
        ("warehouse_id", "=", wh1.id),
    ], limit=1)
    if picking_type:
        transfer_skus = [
            "SP-ACC-002", "SP-ACC-004", "SP-ACC-006", "SP-ELE-002", "SP-ELE-005",
            "SP-ELE-006", "SP-OFF-004", "SP-OFF-005", "SP-OFF-006", "SP-NET-003",
            "SP-NET-005", "SP-STR-002", "SP-STR-005", "SP-STR-006", "SP-STR-004",
        ]
        for idx, sku in enumerate(transfer_skus, start=1):
            origin_ref = f"SP-INT-{idx:03d}"
            if picking_model.search([("origin", "=", origin_ref)], limit=1):
                _bump_stat(stats, "stock_pickings", False)
                continue
            prod = products[sku]
            move_vals = {
                "product_id": prod.id,
                "product_uom_qty": 2.0,
                "product_uom": prod.uom_id.id,
                "location_id": wh1.lot_stock_id.id,
                "location_dest_id": wh2.lot_stock_id.id,
            }
            picking = picking_model.create({
                "picking_type_id": picking_type.id,
                "location_id": wh1.lot_stock_id.id,
                "location_dest_id": wh2.lot_stock_id.id,
                "origin": origin_ref,
                "move_ids": [(0, 0, move_vals)],
            })
            picking.action_confirm()
            picking.action_assign()
            for mv in picking.move_ids:
                if "quantity" in mv._fields:
                    mv.quantity = mv.product_uom_qty
                mv.picked = True
            picking.button_validate()
            _bump_stat(stats, "stock_pickings", True)
            _bump_stat(stats, "stock_moves", True)

    total_moves = env["stock.move"].search_count([])
    print("\n=== SmartProcure AI Dummy Data Summary ===")
    for key, counts in stats.items():
        print(f"  {key:<18} created: {counts['created']:>3} | skipped: {counts['skipped']:>3}")
    print(f"  Total stock.move records now in DB: {total_moves}")
    print("==========================================\n")
    return stats


if __name__ in ("__main__", "__builtin__", "builtins") or "env" in globals():
    if "env" in globals():
        try:
            generate_dummy_data(env)
            env.cr.commit()
            print("Dummy data generation committed successfully.")
        except AccessError as exc:
            env.cr.rollback()
            print(
                f"ACCESS ERROR: {exc}\n"
                "Please run this one-time dummy-data script as an Odoo administrator user."
            )
        except Exception as exc:
            env.cr.rollback()
            print(f"ERROR during dummy data generation (rolled back): {exc}")
            raise
