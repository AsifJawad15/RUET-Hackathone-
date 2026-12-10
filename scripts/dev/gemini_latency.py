"""Raw latency of one real compile call per model/thinking setting (never prints keys)."""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "backend", ".env"))
os.environ["COMPILE_BUDGET_S"] = "25"
from app.nightwatch import compiler  # noqa: E402
from tests.compile_corpus import CORPUS  # noqa: E402


async def main():
    for spec in sys.argv[1:]:
        model, _, thinking = spec.partition("@")
        os.environ["GEMINI_MODEL"] = model
        os.environ.pop("GEMINI_THINKING", None)
        if thinking:
            os.environ["GEMINI_THINKING"] = thinking
        times = []
        for text, _ in CORPUS[:3]:
            t0 = time.monotonic()
            try:
                await compiler._call_gemini({"r0": text}, time.monotonic() + 25)
                times.append(f"{time.monotonic() - t0:.1f}s")
            except Exception as e:  # noqa: BLE001
                times.append(f"ERR({str(e)[:40]})")
        print(f"{spec:45s} {times}")


asyncio.run(main())
