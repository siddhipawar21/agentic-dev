"""Sanitized provider configuration check.

Live mode makes one short credential request. It never returns the API key,
request headers, or response body.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.agents.llm import get_all_stage_routes, get_stage_llm_usage_stats
from app.config import get_settings
from app.services.serpapi_service import serpapi_service


def provider_diagnostics(*, live: bool = False) -> dict[str, Any]:
    settings = get_settings()
    provider = settings.llm_provider.strip().lower() or "unconfigured"
    report: dict[str, Any] = {
        "provider": provider,
        "model": settings.model_name,
        "configured": bool(settings.llm_configured),
        "live_checked": False,
        "ok": bool(settings.llm_configured),
        "category": "configured" if settings.llm_configured else "authentication",
        "message": (
            "Provider credentials are present. Live connectivity was not checked."
            if settings.llm_configured
            else "The model provider is not configured."
        ),
        "available_providers": {
            "openrouter": bool(settings.openrouter_api_key.strip()),
            "gemini": bool(settings.gemini_api_key.strip()),
            "openai": bool(settings.openai_api_key.strip()),
            "groq": bool(settings.groq_api_key.strip()),
            "cloudflare": bool(settings.cloudflare_api_token.strip() and settings.cloudflare_account_id.strip()),
        },
        "stage_routing": get_all_stage_routes(settings),
        "stage_usage": get_stage_llm_usage_stats(),
        "serpapi": serpapi_service.diagnostics(),
    }
    if not live:
        return report
    if provider == "groq":
        if not settings.groq_api_key.strip():
            report["ok"] = False
            report["category"] = "authentication"
            report["message"] = "Groq API key is not configured."
            return report
        report["live_checked"] = True
        try:
            with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
                response = client.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {settings.groq_api_key.strip()}"},
                )
        except httpx.TimeoutException:
            report["ok"] = False
            report["category"] = "timeout"
            report["message"] = "Groq did not respond before the diagnostic timeout."
            return report
        except httpx.HTTPError:
            report["ok"] = False
            report["category"] = "network"
            report["message"] = "The diagnostic could not reach Groq."
            return report
        report["http_status"] = response.status_code
        if response.status_code == 200:
            report["ok"] = True
            report["category"] = "live_verified"
            report["message"] = "Groq credentials verified."
        elif response.status_code in {401, 403}:
            report["ok"] = False
            report["category"] = "authentication"
            report["message"] = "Groq rejected the API key."
        elif response.status_code == 429:
            report["ok"] = False
            report["category"] = "quota"
            report["message"] = "Groq rate limit or quota exceeded."
        else:
            report["ok"] = False
            report["category"] = "provider"
            report["message"] = f"Groq returned HTTP {response.status_code}."
        return report
    if provider in {"cloudflare", "workers_ai", "workers-ai"}:
        account_id = settings.cloudflare_account_id.strip()
        api_token = settings.cloudflare_api_token.strip()
        if not account_id or not api_token:
            report["ok"] = False
            report["category"] = "authentication"
            report["message"] = "Cloudflare API token or Account ID is not configured."
            return report
        report["live_checked"] = True
        try:
            with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
                response = client.get(
                    f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/models/search",
                    headers={"Authorization": f"Bearer {api_token}"},
                )
        except httpx.TimeoutException:
            report["ok"] = False
            report["category"] = "timeout"
            report["message"] = "Cloudflare did not respond before the diagnostic timeout."
            return report
        except httpx.HTTPError:
            report["ok"] = False
            report["category"] = "network"
            report["message"] = "The diagnostic could not reach Cloudflare."
            return report
        report["http_status"] = response.status_code
        if response.status_code == 200:
            report["ok"] = True
            report["category"] = "live_verified"
            report["message"] = "Cloudflare Workers AI credentials verified."
        elif response.status_code in {401, 403}:
            report["ok"] = False
            report["category"] = "authentication"
            report["message"] = "Cloudflare rejected the API token or Account ID."
        elif response.status_code == 429:
            report["ok"] = False
            report["category"] = "quota"
            report["message"] = "Cloudflare rate limit or quota exceeded."
        else:
            report["ok"] = False
            report["category"] = "provider"
            report["message"] = f"Cloudflare returned HTTP {response.status_code}."
        return report
    if provider != "openrouter":
        report["message"] = "Live diagnostics currently check OpenRouter, Groq, and Cloudflare only."
        report["category"] = "unsupported"
        return report
    if not settings.openrouter_api_key.strip():
        report["ok"] = False
        report["category"] = "authentication"
        report["message"] = "OpenRouter API key is not configured."
        return report
    report["live_checked"] = True
    try:
        with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            response = client.get(
                "https://openrouter.ai/api/v1/key",
                headers={"Authorization": f"Bearer {settings.openrouter_api_key.strip()}"},
            )
    except httpx.TimeoutException:
        report["ok"] = False
        report["category"] = "timeout"
        report["message"] = "OpenRouter did not respond before the diagnostic timeout."
        return report
    except httpx.HTTPError:
        report["ok"] = False
        report["category"] = "network"
        report["message"] = "The diagnostic could not reach OpenRouter."
        return report
    report["http_status"] = response.status_code
    if response.status_code in {401, 403}:
        report["ok"] = False
        report["category"] = "authentication"
        report["message"] = "OpenRouter rejected the API key."
    elif response.status_code == 429:
        report["ok"] = False
        report["category"] = "rate_limit"
        report["message"] = "OpenRouter rate-limited the diagnostic request."
    elif response.status_code >= 500:
        report["ok"] = False
        report["category"] = "provider"
        report["message"] = f"OpenRouter returned HTTP {response.status_code}."
    elif response.status_code >= 400:
        report["ok"] = False
        report["category"] = "provider"
        report["message"] = f"OpenRouter returned HTTP {response.status_code}."
    else:
        report["ok"] = True
        report["category"] = "ok"
        report["message"] = "OpenRouter accepted the API key. This check does not generate a completion."
    return report
