"""List Gemini models the configured key can call (never prints the key)."""
import os

import httpx
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "backend", ".env"))
keys = [k.strip() for k in (os.getenv("GEMINI_API_KEYS") or os.getenv("GEMINI_API_KEY", "")).split(",") if k.strip()]
for i, k in enumerate(keys):
    r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models",
                  headers={"x-goog-api-key": k}, params={"pageSize": 200}, timeout=20)
    names = [m["name"] for m in r.json().get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    print(f"key #{i + 1}: HTTP {r.status_code}", [n for n in names if "flash" in n or "pro" in n][:30])
