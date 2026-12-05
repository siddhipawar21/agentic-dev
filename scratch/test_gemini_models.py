import json
import sys
import pathlib

REPO_ROOT = pathlib.Path(r"c:\Users\Siddhi\Desktop\agentic-dev-platform-new")
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import get_settings
from google import genai
from google.genai import types

s = get_settings()
key = s.gemini_api_key.strip()
client = genai.Client(api_key=key)

candidates = [
    'gemini-3-flash-preview',
    'gemini-flash-latest',
    'gemini-flash-lite-latest',
    'gemini-2.5-flash-lite',
    'gemini-3.8-flash',
    'gemini-3.1-flash-lite-preview',
    'gemini-2.5-pro',
    'gemini-pro-latest',
    'gemma-4-26b-a4b-it',
    'gemma-4-31b-it',
]

for m in candidates:
    try:
        r = client.models.generate_content(
            model=m,
            contents='Return a JSON object with {"status": "ok", "tested_model": "' + m + '"}',
            config=types.GenerateContentConfig(response_mime_type='application/json', max_output_tokens=100)
        )
        print(f"SUCCESS: {m} -> {r.text.strip().replace(chr(10), ' ')}")
    except Exception as e:
        print(f"FAILED: {m} -> {type(e).__name__}: {str(e)[:160]}")
