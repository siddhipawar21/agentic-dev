import json
import time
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

for m in ['gemini-flash-lite-latest', 'gemini-3.1-flash-lite-preview']:
    t0 = time.perf_counter()
    try:
        r = client.models.generate_content(
            model=m,
            contents='Generate a JSON object with: "files": [{"path": "backend/main.py", "purpose": "entrypoint"}], "summary": "test project"',
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
                max_output_tokens=1000,
            )
        )
        latency = round((time.perf_counter() - t0) * 1000, 1)
        parsed = json.loads(r.text)
        print(f"MODEL {m}: SUCCESS ({latency}ms) -> {json.dumps(parsed)}")
    except Exception as e:
        print(f"MODEL {m}: FAILED ({round((time.perf_counter() - t0) * 1000, 1)}ms) -> {type(e).__name__}: {e}")
