# -*- coding: utf-8 -*-
"""Safe configuration loading for SmartProcure AI.

Reads GEMINI_API_KEY and related options from environment variables or a
module-local .env file without ever logging or exposing secret values.
"""

from dataclasses import dataclass
import logging
import os
from pathlib import Path

_logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_TIMEOUT = 60
DEFAULT_TEMPERATURE = 0.0
_PLACEHOLDER_KEYS = {
    "",
    "your_gemini_api_key_here",
    "your-api-key-here",
    "changeme",
    "replace_me",
}


class AIConfigurationError(RuntimeError):
    """Raised when required AI configuration is missing or invalid."""


@dataclass(frozen=True)
class AIConfig:
    api_key: str
    model: str
    timeout: int
    temperature: float


def _module_env_path() -> Path:
    return Path(__file__).resolve().parent.parent / ".env"


def _load_dotenv_safe() -> None:
    """Load module-local .env if python-dotenv is installed; never override existing env vars."""
    env_path = _module_env_path()
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(dotenv_path=env_path, override=False)
    except ImportError:
        _logger.debug("python-dotenv not installed; relying on process environment variables.")
    except OSError as exc:
        _logger.warning("Could not read module .env file: %s", type(exc).__name__)


def get_public_config_status() -> dict:
    """Return non-sensitive configuration status suitable for displaying in Odoo UI."""
    _load_dotenv_safe()
    raw_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    model = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL

    has_valid_key = raw_key.lower() not in _PLACEHOLDER_KEYS and len(raw_key) >= 10
    deps_ok = _check_ai_dependencies()

    if not deps_ok:
        return {
            "configured": False,
            "model": model,
            "message": "AI Python packages missing (install requirements-ai.txt).",
        }
    if not has_valid_key:
        return {
            "configured": False,
            "model": model,
            "message": "GEMINI_API_KEY is not configured. Copy .env.example to .env and add your key.",
        }
    return {
        "configured": True,
        "model": model,
        "message": f"Ready ({model})",
    }


def _check_ai_dependencies() -> bool:
    try:
        import langchain_core  # noqa: F401
        import langchain_google_genai  # noqa: F401
        import langgraph  # noqa: F401
        import pydantic  # noqa: F401

        return True
    except ImportError:
        return False


def load_ai_config() -> AIConfig:
    """Load and validate full AI configuration. Never include the API key in error text."""
    _load_dotenv_safe()

    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if api_key.lower() in _PLACEHOLDER_KEYS or len(api_key) < 10:
        raise AIConfigurationError(
            "GEMINI_API_KEY is missing or still set to a placeholder. "
            "Configure GEMINI_API_KEY in smartprocure_ai/.env or the server environment."
        )

    model = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL

    try:
        timeout = int(os.getenv("GEMINI_REQUEST_TIMEOUT") or DEFAULT_TIMEOUT)
        timeout = max(10, min(timeout, 180))
    except ValueError:
        timeout = DEFAULT_TIMEOUT

    try:
        temperature = float(os.getenv("GEMINI_TEMPERATURE") or DEFAULT_TEMPERATURE)
        temperature = max(0.0, min(temperature, 1.0))
    except ValueError:
        temperature = DEFAULT_TEMPERATURE

    return AIConfig(
        api_key=api_key,
        model=model,
        timeout=timeout,
        temperature=temperature,
    )


def build_gemini_llm(config: AIConfig):
    """Instantiate ChatGoogleGenerativeAI using the validated AIConfig."""
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=config.model,
        google_api_key=config.api_key,
        temperature=config.temperature,
        timeout=config.timeout,
        max_retries=2,
    )


def sanitize_error_text(text: str) -> str:
    """Strip any accidental API key echo from error messages before returning/logging."""
    if not text:
        return ""
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if api_key and api_key in text:
        return text.replace(api_key, "[REDACTED]")
    return text
