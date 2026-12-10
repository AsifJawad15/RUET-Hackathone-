"""List xAI models the key can use (never prints the key)."""
import os, httpx
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "backend", ".env"))
k = (os.getenv("XAI_API_KEY") or "").split(",")[0].strip()
r = httpx.get("https://api.x.ai/v1/models", headers={"Authorization": f"Bearer {k}"}, timeout=20)
print(r.status_code, [m["id"] for m in r.json().get("data", [])] if r.status_code == 200 else r.text[:300])
