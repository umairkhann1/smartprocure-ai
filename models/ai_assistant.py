# -*- coding: utf-8 -*-
import json
import logging
import re

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)


def _markdown_to_safe_html(text):
    """Convert basic markdown text to safe escaped HTML without raw HTML passthrough."""
    if not text:
        return Markup("")

    lines = text.splitlines()
    html_parts = []
    in_list = False

    def format_inline(line_str):
        escaped = str(escape(line_str))
        # **bold**
        escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
        # `code`
        escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
        return escaped

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            continue

        if stripped.startswith("### "):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<h5 class='sp-ai-h5'>{format_inline(stripped[4:])}</h5>")
        elif stripped.startswith("## "):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<h4 class='sp-ai-h4'>{format_inline(stripped[3:])}</h4>")
        elif stripped.startswith("# "):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<h3 class='sp-ai-h3'>{format_inline(stripped[2:])}</h3>")
        elif stripped.startswith(("- ", "* ")):
            if not in_list:
                html_parts.append("<ul class='sp-ai-list'>")
                in_list = True
            html_parts.append(f"<li>{format_inline(stripped[2:])}</li>")
        elif re.match(r"^\d+\.\s+", stripped):
            if not in_list:
                html_parts.append("<ul class='sp-ai-list sp-ai-list-num'>")
                in_list = True
            content = re.sub(r"^\d+\.\s+", "", stripped)
            html_parts.append(f"<li>{format_inline(content)}</li>")
        else:
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<p class='sp-ai-p'>{format_inline(stripped)}</p>")

    if in_list:
        html_parts.append("</ul>")

    return Markup("\n".join(html_parts))


class SmartProcureAIAssistant(models.TransientModel):
    _name = "smartprocure.ai.assistant"
    _description = "SmartProcure AI Procurement Assistant"

    question = fields.Text(
        string="Your Question",
        help="Ask a natural-language question about inventory, stock levels, warehouses, suppliers, or purchase orders.",
    )
    answer = fields.Text(
        string="AI Answer",
        readonly=True,
    )
    answer_html = fields.Html(
        string="Formatted Answer",
        compute="_compute_answer_html",
        sanitize=True,
    )
    agent_used = fields.Char(
        string="Agent(s) Used",
        readonly=True,
    )
    recommendations = fields.Text(
        string="Recommendations",
        readonly=True,
    )
    response_data = fields.Text(
        string="Retrieved Odoo Data (JSON)",
        readonly=True,
    )
    state = fields.Selection(
        selection=[
            ("draft", "Ready"),
            ("answered", "Answered"),
            ("error", "Error"),
        ],
        string="Status",
        default="draft",
        readonly=True,
    )
    error_message = fields.Text(
        string="Error Details",
        readonly=True,
    )
    active_model_name = fields.Char(
        string="Configured AI Model",
        compute="_compute_config_status",
    )
    is_ai_configured = fields.Boolean(
        string="AI Configured",
        compute="_compute_config_status",
    )
    config_status_message = fields.Char(
        string="Configuration Status",
        compute="_compute_config_status",
    )

    @api.depends("answer")
    def _compute_answer_html(self):
        for rec in self:
            rec.answer_html = _markdown_to_safe_html(rec.answer)

    def _compute_config_status(self):
        try:
            from ..services.ai_config import get_public_config_status

            status = get_public_config_status()
            configured = bool(status.get("configured"))
            model_name = status.get("model", "gemini-3.5-flash-lite")
            message = status.get("message", "")
        except Exception:
            configured = False
            model_name = "gemini-3.5-flash-lite"
            message = _("AI configuration module could not be loaded.")

        for rec in self:
            rec.is_ai_configured = configured
            rec.active_model_name = model_name
            rec.config_status_message = message

    def _check_assistant_access(self):
        if not self.env.user.has_group("smartprocure_ai.group_smartprocure_ai_user"):
            raise AccessError(
                _("You do not have permission to use SmartProcure AI. Contact your administrator.")
            )

    def action_ask_ai(self):
        self.ensure_one()
        self._check_assistant_access()

        question_text = (self.question or "").strip()
        if not question_text:
            raise UserError(_("Please enter a question before clicking Ask AI."))

        try:
            from ..services.ai_agent import run_procurement_assistant

            result = run_procurement_assistant(self.env, question_text)
        except ImportError as exc:
            _logger.warning("SmartProcure AI missing dependency: %s", exc)
            result = {
                "success": False,
                "answer": "",
                "agent_used": "System",
                "data": {},
                "recommendations": [],
                "error_message": _(
                    "Required AI Python packages are not installed in the Odoo virtual environment. "
                    "Install them using: pip install -r custom_addons/smartprocure_ai/requirements-ai.txt"
                ),
            }
        except AccessError as exc:
            result = {
                "success": False,
                "answer": "",
                "agent_used": "Security",
                "data": {},
                "recommendations": [],
                "error_message": str(exc),
            }
        except Exception as exc:
            _logger.exception("Unexpected SmartProcure AI execution error")
            result = {
                "success": False,
                "answer": "",
                "agent_used": "Supervisor",
                "data": {},
                "recommendations": [],
                "error_message": _("An unexpected error occurred while processing your request: %s")
                % type(exc).__name__,
            }

        recs = result.get("recommendations") or []
        recs_text = "\n".join(f"- {item}" for item in recs) if isinstance(recs, list) else str(recs)

        data_payload = result.get("data") or {}
        try:
            response_json = json.dumps(data_payload, indent=2, default=str, ensure_ascii=False)
        except (TypeError, ValueError):
            response_json = "{}"

        if result.get("success"):
            self.write({
                "answer": result.get("answer") or "",
                "agent_used": result.get("agent_used") or "Supervisor",
                "recommendations": recs_text,
                "response_data": response_json,
                "state": "answered",
                "error_message": False,
            })
        else:
            self.write({
                "answer": False,
                "agent_used": result.get("agent_used") or "System",
                "recommendations": False,
                "response_data": response_json if data_payload else False,
                "state": "error",
                "error_message": result.get("error_message") or _("Unable to answer the question."),
            })

        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_clear(self):
        self.ensure_one()
        self.write({
            "question": False,
            "answer": False,
            "agent_used": False,
            "recommendations": False,
            "response_data": False,
            "state": "draft",
            "error_message": False,
        })
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def _set_example_question(self, text):
        self.ensure_one()
        self.question = text
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_example_low_stock(self):
        return self._set_example_question("Which products are low in stock?")

    def action_example_replenishment(self):
        return self._set_example_question("Show products that need replenishment.")

    def action_example_suppliers(self):
        return self._set_example_question("Which suppliers provide laptops?")

    def action_example_pending_pos(self):
        return self._set_example_question("Show pending purchase orders.")

    def action_example_warehouses(self):
        return self._set_example_question("Compare inventory across warehouses.")
