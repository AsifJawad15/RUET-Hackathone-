"""Show only the TYPE prefix of configured keys (first 4 chars), never the key."""
import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "backend", ".env"))
for name in ("XAI_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY"):
    raw = os.getenv(name) or ""
    for i, k in enumerate(x.strip() for x in raw.split(",") if x.strip()):
        print(f"{name}[{i}]: prefix={k[:4]!r} len={len(k)} quoted={k[:1] in chr(34) + chr(39)}")
