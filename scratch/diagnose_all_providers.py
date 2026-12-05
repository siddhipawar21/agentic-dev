"""Live lightweight diagnostic script for all configured LLM providers in Aegis Forge.

Inspects without printing/logging credentials:
- Gemini API (connectivity, model listing, live completion, JSON parsing, latency)
- Groq (connectivity, model listing, live completion, JSON parsing, rate limit headers, latency)
- Cloudflare Workers AI (connectivity, live completion, JSON parsing, latency)
- OpenRouter (connectivity, key auth/credits, free models, live completion, latency)
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time
from typing import Any

import httpx

REPO_ROOT = pathlib.Path(r"c:\Users\Siddhi\Desktop\agentic-dev-platform-new")
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings


def test_gemini(settings) -> dict[str, Any]:
    key = (settings.gemini_api_key or "").strip()
    if not key:
        return {"configured": False, "reason": "GEMINI_API_KEY is empty"}

    result: dict[str, Any] = {
        "configured": True,
        "key_length": len(key),
        "models_available": [],
        "tests": {},
    }

    # 1. Query models endpoint
    t0 = time.perf_counter()
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}"
        resp = httpx.get(url, timeout=12.0)
        list_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        result["list_models_status"] = resp.status_code
        result["list_models_latency_ms"] = list_latency_ms
        if resp.status_code == 200:
            models_data = resp.json().get("models", [])
            gen_models = [
                m.get("name", "").replace("models/", "")
                for m in models_data
                if "generateContent" in m.get("supportedGenerationMethods", [])
            ]
            result["models_available"] = gen_models[:15]
            result["total_models"] = len(gen_models)
        else:
            result["list_models_error"] = resp.text[:200]
    except Exception as exc:
        result["list_models_exception"] = f"{type(exc).__name__}: {exc}"

    # 2. Live completion test with candidate models
    candidates = ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro", "gemini-2.5-flash"]
    # Filter to what is actually available or fallback to top candidates
    available = set(result.get("models_available", []))
    to_test = [m for m in candidates if not available or m in available][:2]
    if not to_test:
        to_test = ["gemini-1.5-flash"]

    for model_id in to_test:
        test_info: dict[str, Any] = {}
        t_start = time.perf_counter()
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=25000))
            prompt_content = 'Return a JSON object with keys "status" (string "ok") and "model" (string with your model name).'
            resp = client.models.generate_content(
                model=model_id,
                contents=prompt_content,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                    max_output_tokens=256,
                ),
            )
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            raw_text = resp.text.strip()
            parsed = json.loads(raw_text)
            test_info = {
                "ok": True,
                "latency_ms": elapsed_ms,
                "parsed_json": parsed,
                "finish_reason": getattr(resp.candidates[0], "finish_reason", None) if resp.candidates else None,
                "prompt_tokens": getattr(resp.usage_metadata, "prompt_token_count", None),
                "completion_tokens": getattr(resp.usage_metadata, "candidates_token_count", None),
            }
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            test_info = {
                "ok": False,
                "latency_ms": elapsed_ms,
                "exception": f"{type(exc).__name__}: {exc}",
            }
        result["tests"][model_id] = test_info

    return result


def test_groq(settings) -> dict[str, Any]:
    key = (settings.groq_api_key or "").strip()
    if not key:
        return {"configured": False, "reason": "GROQ_API_KEY is empty"}

    result: dict[str, Any] = {
        "configured": True,
        "key_length": len(key),
        "models_available": [],
        "tests": {},
    }

    # 1. Query models endpoint
    t0 = time.perf_counter()
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        resp = httpx.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=12.0)
        list_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        result["list_models_status"] = resp.status_code
        result["list_models_latency_ms"] = list_latency_ms
        if resp.status_code == 200:
            models_data = resp.json().get("data", [])
            active_models = [m.get("id", "") for m in models_data if m.get("active", True)]
            result["models_available"] = active_models
        else:
            result["list_models_error"] = resp.text[:200]
    except Exception as exc:
        result["list_models_exception"] = f"{type(exc).__name__}: {exc}"

    # 2. Live completion tests
    candidates = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "openai/gpt-oss-120b"]
    available = set(result.get("models_available", []))
    to_test = [m for m in candidates if not available or m in available]

    for model_id in to_test:
        test_info: dict[str, Any] = {}
        t_start = time.perf_counter()
        try:
            payload = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": "You are a concise JSON helper. Output valid JSON only."},
                    {"role": "user", "content": 'Return a JSON object: {"status": "ok", "provider": "groq"}'},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "max_tokens": 150,
            }
            resp = httpx.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers=headers,
                json=payload,
                timeout=15.0,
            )
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            ratelimit_headers = {k: v for k, v in resp.headers.items() if k.lower().startswith("x-ratelimit-")}
            if resp.status_code == 200:
                body = resp.json()
                content = body["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                test_info = {
                    "ok": True,
                    "status_code": 200,
                    "latency_ms": elapsed_ms,
                    "parsed_json": parsed,
                    "ratelimit_headers": ratelimit_headers,
                    "usage": body.get("usage"),
                }
            else:
                test_info = {
                    "ok": False,
                    "status_code": resp.status_code,
                    "latency_ms": elapsed_ms,
                    "response_text": resp.text[:300],
                    "ratelimit_headers": ratelimit_headers,
                }
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            test_info = {
                "ok": False,
                "latency_ms": elapsed_ms,
                "exception": f"{type(exc).__name__}: {exc}",
            }
        result["tests"][model_id] = test_info

    return result


def test_cloudflare(settings) -> dict[str, Any]:
    account_id = (settings.cloudflare_account_id or "").strip()
    api_token = (settings.cloudflare_api_token or "").strip()
    if not account_id or not api_token:
        return {"configured": False, "reason": "CLOUDFLARE_ACCOUNT_ID or CLOUDFLARE_API_TOKEN is empty"}

    result: dict[str, Any] = {
        "configured": True,
        "account_id_length": len(account_id),
        "api_token_length": len(api_token),
        "tests": {},
    }

    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }
    base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions"

    # Test candidate models
    candidates = ["@cf/meta/llama-3.1-8b-instruct-fp8", "@cf/meta/llama-3-8b-instruct"]
    for model_id in candidates:
        test_info: dict[str, Any] = {}
        t_start = time.perf_counter()
        try:
            payload = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": "You are a concise JSON helper. Output valid JSON only."},
                    {"role": "user", "content": 'Return a JSON object: {"status": "ok", "provider": "cloudflare"}'},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "max_tokens": 128,
            }
            resp = httpx.post(base_url, headers=headers, json=payload, timeout=20.0)
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            if resp.status_code == 200:
                body = resp.json()
                content = body["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                test_info = {
                    "ok": True,
                    "status_code": 200,
                    "latency_ms": elapsed_ms,
                    "parsed_json": parsed,
                    "usage": body.get("usage"),
                }
            else:
                test_info = {
                    "ok": False,
                    "status_code": resp.status_code,
                    "latency_ms": elapsed_ms,
                    "response_text": resp.text[:300],
                }
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            test_info = {
                "ok": False,
                "latency_ms": elapsed_ms,
                "exception": f"{type(exc).__name__}: {exc}",
            }
        result["tests"][model_id] = test_info

    return result


def test_openrouter(settings) -> dict[str, Any]:
    key = (settings.openrouter_api_key or "").strip()
    if not key:
        return {"configured": False, "reason": "OPENROUTER_API_KEY is empty"}

    result: dict[str, Any] = {
        "configured": True,
        "key_length": len(key),
        "tests": {},
    }

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://aegisforge.dev",
        "X-Title": "Aegis Forge Platform Diagnostics",
    }

    # 1. Check auth / credits endpoint
    t0 = time.perf_counter()
    try:
        resp = httpx.get("https://openrouter.ai/api/v1/auth/key", headers=headers, timeout=12.0)
        auth_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        result["auth_status"] = resp.status_code
        result["auth_latency_ms"] = auth_latency_ms
        if resp.status_code == 200:
            auth_data = resp.json().get("data", {})
            result["key_label"] = auth_data.get("label")
            result["usage"] = auth_data.get("usage")
            result["limit"] = auth_data.get("limit")
            result["is_free_tier"] = auth_data.get("is_free_tier")
        else:
            result["auth_error"] = resp.text[:200]
    except Exception as exc:
        result["auth_exception"] = f"{type(exc).__name__}: {exc}"

    # 2. Query available free models
    try:
        m_resp = httpx.get("https://openrouter.ai/api/v1/models", headers=headers, timeout=12.0)
        if m_resp.status_code == 200:
            all_models = m_resp.json().get("data", [])
            free_models = [
                m.get("id")
                for m in all_models
                if ":free" in m.get("id", "")
                or (
                    float(m.get("pricing", {}).get("prompt", "0") or 0) == 0
                    and float(m.get("pricing", {}).get("completion", "0") or 0) == 0
                )
            ]
            result["free_models_count"] = len(free_models)
            result["sample_free_models"] = free_models[:10]
        else:
            result["models_error"] = m_resp.text[:200]
    except Exception as exc:
        result["models_exception"] = f"{type(exc).__name__}: {exc}"

    # 3. Live completion test with a free model
    candidates = ["meta-llama/llama-3.3-70b-instruct:free", "meta-llama/llama-3.1-8b-instruct:free"]
    sample_free = result.get("sample_free_models", [])
    to_test = [m for m in candidates if not sample_free or m in sample_free][:1]
    if not to_test and sample_free:
        to_test = [sample_free[0]]

    for model_id in to_test:
        test_info: dict[str, Any] = {}
        t_start = time.perf_counter()
        try:
            payload = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": "You are a concise JSON helper. Output valid JSON only."},
                    {"role": "user", "content": 'Return a JSON object: {"status": "ok", "provider": "openrouter"}'},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "max_tokens": 128,
            }
            resp = httpx.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers=headers,
                json=payload,
                timeout=18.0,
            )
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            if resp.status_code == 200:
                body = resp.json()
                content = body["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                test_info = {
                    "ok": True,
                    "status_code": 200,
                    "latency_ms": elapsed_ms,
                    "parsed_json": parsed,
                    "usage": body.get("usage"),
                }
            else:
                test_info = {
                    "ok": False,
                    "status_code": resp.status_code,
                    "latency_ms": elapsed_ms,
                    "response_text": resp.text[:300],
                }
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            test_info = {
                "ok": False,
                "latency_ms": elapsed_ms,
                "exception": f"{type(exc).__name__}: {exc}",
            }
        result["tests"][model_id] = test_info

    return result


def main():
    settings = get_settings()
    report: dict[str, Any] = {}

    print("=== 1. DIAGNOSING GEMINI API ===", flush=True)
    report["gemini"] = test_gemini(settings)
    print(json.dumps(report["gemini"], indent=2, default=str), flush=True)

    print("\n=== 2. DIAGNOSING GROQ ===", flush=True)
    report["groq"] = test_groq(settings)
    print(json.dumps(report["groq"], indent=2, default=str), flush=True)

    print("\n=== 3. DIAGNOSING CLOUDFLARE WORKERS AI ===", flush=True)
    report["cloudflare"] = test_cloudflare(settings)
    print(json.dumps(report["cloudflare"], indent=2, default=str), flush=True)

    print("\n=== 4. DIAGNOSING OPENROUTER ===", flush=True)
    report["openrouter"] = test_openrouter(settings)
    print(json.dumps(report["openrouter"], indent=2, default=str), flush=True)

    out_file = REPO_ROOT / "data" / "llm_diagnostics_report.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"\nDiagnostics report saved to {out_file}", flush=True)


if __name__ == "__main__":
    main()
