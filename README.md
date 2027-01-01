# SmartProcure AI

**AI-Powered Inventory & Procurement Assistant for Odoo 19**

SmartProcure AI adds a read-only, natural-language assistant inside Odoo 19. Users can ask questions about stock levels, low-stock and out-of-stock products, warehouses, stock movements, reordering rules, suppliers, and purchase orders. It uses a **LangGraph supervisor multi-agent architecture** and **Google Gemini** backed strictly by real-time **Odoo ORM** data.

---

## Features

- **Natural-language Q&A** inside a dedicated Odoo 19 menu (`SmartProcure AI → AI Procurement Assistant`).
- **LangGraph multi-agent orchestration** with a Supervisor Router, three specialist agents (**Inventory**, **Procurement**, **Supplier**), and a Supervisor Synthesizer.
- **17 typed read-only Odoo ORM tools** covering products, stock quants, warehouses, stock movements, reordering rules, purchase orders, replenishment recommendations, and vendor pricelists.
- **Zero duplicate business models** — reuses standard Odoo models (`product.product`, `product.template`, `stock.quant`, `stock.move`, `stock.warehouse`, `stock.location`, `stock.warehouse.orderpoint`, `purchase.order`, `purchase.order.line`, `res.partner`, `product.supplierinfo`).
- **Strict read-only & permission-safe** — never uses `sudo()`, `SUPERUSER_ID`, or raw SQL; always checks `check_access("read")` on the logged-in user's Odoo environment.
- **Graceful fallback & safe configuration** — Odoo loads normally even when `GEMINI_API_KEY` or AI Python packages are not yet configured.
- **Idempotent dummy-data generator** (`scripts/create_smartprocure_dummy_data.py`) for realistic testing and demos.

---

## Technology Stack

- **Odoo 19.0 Community Edition**
- **Python 3.12**
- **PostgreSQL 16**
- **LangChain (`1.x`) & LangGraph (`1.x`)**
- **Google Gemini API (`langchain-google-genai`)**
- **Pydantic v2**
- **python-dotenv**

---

## Architecture

```text
User Question (Odoo 19 UI)
        │
        ▼
smartprocure.ai.assistant (TransientModel)
        │
        ▼
services/ai_agent.py (lazy imports + safe error handling)
        │
        ▼
LangGraph Supervisor StateGraph (services/supervisor_agent.py)
        │
        ▼
supervisor_router (intent classification -> selected_agents)
        │
        ├──► inventory_agent    (8 read-only ORM tools)
        ├──► procurement_agent  (5 read-only ORM tools)
        └──► supplier_agent     (4 read-only ORM tools)
                │
                ▼
supervisor_synthesizer (combines findings into Pydantic AIResponse)
                │
                ▼
Odoo Interface (answer, agent badge, recommendations, grounded JSON)
```

---

## Project Structure

```text
smartprocure_ai/
├── __init__.py
├── __manifest__.py
├── requirements-ai.txt
├── .env.example
├── .gitignore
├── README.md
├── models/
│   ├── __init__.py
│   └── ai_assistant.py
├── services/
│   ├── __init__.py
│   ├── ai_config.py
│   ├── ai_schemas.py
│   ├── ai_tools.py
│   ├── inventory_agent.py
│   ├── procurement_agent.py
│   ├── supplier_agent.py
│   ├── supervisor_agent.py
│   └── ai_agent.py
├── security/
│   ├── security.xml
│   └── ir.model.access.csv
├── views/
│   └── ai_assistant_views.xml
├── static/
│   └── src/
│       └── css/
│           └── ai_assistant.css
├── scripts/
│   └── create_smartprocure_dummy_data.py
└── tests/
    ├── __init__.py
    └── test_smartprocure.py
```

---

## Setup & Installation

### 1. Install AI Python Dependencies

Run inside your Odoo 19 virtual environment:

```bash
cd /home/umair/odoo-19.0
./.venv/bin/pip install -r custom_addons/smartprocure_ai/requirements-ai.txt
```

### 2. Configure Gemini API Key

Copy `.env.example` to `.env` inside the module directory:

```bash
cp /home/umair/odoo-19.0/custom_addons/smartprocure_ai/.env.example \
   /home/umair/odoo-19.0/custom_addons/smartprocure_ai/.env
```

Edit `.env` and set your real API key (never commit `.env` to Git):

```env
GEMINI_API_KEY=your_real_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_REQUEST_TIMEOUT=60
GEMINI_TEMPERATURE=0.0
```

### 3. Install or Update the Odoo Module (`smartprocure19` only)

```bash
cd /home/umair/odoo-19.0

./.venv/bin/python odoo-bin \
  -c debian/odoo.conf \
  -d smartprocure19 \
  -i smartprocure_ai \
  --stop-after-init
```

For subsequent updates after code changes:

```bash
cd /home/umair/odoo-19.0

./.venv/bin/python odoo-bin \
  -c debian/odoo.conf \
  -d smartprocure19 \
  -u smartprocure_ai \
  --stop-after-init
```

Then restart your Odoo server and open `http://localhost:8071`.

### 4. Generate Realistic Dummy Data (Optional, One-Time)

The script is idempotent and uses standard Odoo ORM workflows (no `sudo()`, no raw SQL). Run it via Odoo shell as an administrator user:

```bash
cd /home/umair/odoo-19.0

./.venv/bin/python odoo-bin shell \
  -c debian/odoo.conf \
  -d smartprocure19 \
  --no-http \
  < custom_addons/smartprocure_ai/scripts/create_smartprocure_dummy_data.py
```

This creates (or skips if already present):
- 5 product categories
- 2 warehouses (reuses your existing warehouse first)
- 10 suppliers
- 30 storable products with vendor pricelist links
- Realistic inventory levels (sufficient, low, and zero/out-of-stock)
- 10 reordering rules
- 15 purchase orders across `draft`, `sent`, `purchase`, and `cancel` states
- Internal stock transfers generating ~50+ total stock movements

### 5. Running Automated Tests

```bash
cd /home/umair/odoo-19.0

./.venv/bin/python odoo-bin \
  -c debian/odoo.conf \
  -d smartprocure19 \
  --test-tags /smartprocure_ai \
  --stop-after-init
```

---

## Example Questions

1. How many products are currently available?
2. Which products are running low on stock?
3. Which products are completely out of stock?
4. Show products with stock below their reorder level.
5. What is the current stock of Business Laptop 14-inch Pro?
6. Which warehouse has the highest inventory?
7. Show recent stock movements.
8. Which suppliers provide laptops?
9. Which suppliers are available for procurement?
10. Show recent purchase orders.
11. What is the total value of purchase orders?
12. Which purchase orders are pending?
13. Which products should we purchase this week?
14. Recommend suitable suppliers for low-stock products.
15. Analyze our inventory and suggest procurement priorities.

---

## Security Model

- **Access group:** `SmartProcure AI User` (`smartprocure_ai.group_smartprocure_ai_user`). Only members can open the assistant menu or create transient wizard records.
- **No privilege escalation:** Tools never call `sudo()`, `SUPERUSER_ID`, or raw SQL. Every query checks `check_access("read")` on the calling user's environment.
- **Read-only operations:** The assistant cannot create, modify, confirm, or cancel purchase orders or stock moves.
- **Secret protection:** `GEMINI_API_KEY` is never stored in database fields, returned to the UI, or printed in logs/error messages. `.env` is ignored in `.gitignore`.
- **Safe HTML rendering:** AI output is HTML-escaped before rendering minimal markdown formatting inside Odoo.

---

## Common Issues & Solutions

| Issue | Solution |
|---|---|
| `GEMINI_API_KEY is not configured` | Copy `.env.example` to `.env`, add a valid key, and retry (no Odoo restart needed). |
| `Required AI Python packages are not installed` | Run `./.venv/bin/pip install -r custom_addons/smartprocure_ai/requirements-ai.txt`. |
| `Invalid or unauthorized Gemini API key` | Verify your key in Google AI Studio and ensure no extra quotes/spaces exist in `.env`. |
| `The configured GEMINI_MODEL was not found` | Update `GEMINI_MODEL` in `.env` to a model enabled for your API key. |
| `AccessError` when querying data | Grant the user appropriate Inventory / Purchase read permissions in Odoo Settings. |
| Menu not visible | Ensure your user is assigned to the **SmartProcure AI User** group and refresh the browser. |

---

## License

LGPL-3
