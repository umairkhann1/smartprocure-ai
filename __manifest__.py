# -*- coding: utf-8 -*-
{
    "name": "SmartProcure AI",
    "version": "19.0.1.0.0",
    "category": "Supply Chain/Purchase",
    "summary": "AI-Powered Inventory & Procurement Assistant using LangGraph and Google Gemini",
    "description": """
SmartProcure AI provides a read-only, natural-language inventory and procurement
assistant inside Odoo 19. Powered by a LangGraph supervisor multi-agent workflow
and Google Gemini, it answers questions using real-time Odoo ORM data while
strictly respecting user access rights.
    """,
    "author": "SmartProcure AI",
    "website": "https://github.com",
    "license": "LGPL-3",
    "depends": [
        "base",
        "product",
        "stock",
        "purchase",
    ],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "views/ai_assistant_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "smartprocure_ai/static/src/css/ai_assistant.css",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
