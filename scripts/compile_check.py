"""Benchmark the Gemini rule compiler on the corpus: accuracy + latency per model.

usage: python scripts/compile_check.py [model ...]   (runs from backend venv)
"""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "backend", ".env"))
os.environ["COMPILE_BUDGET_S"] = os.getenv("COMPILE_BUDGET_S", "12")

from app.nightwatch import compiler  # noqa: E402
from tests.compile_corpus import CORPUS, canon  # noqa: E402

BATCH = 4  # rules per ruleset, like a real night


async def run(spec: str) -> None:
    """spec: router mode 'hybrid' | 'groq' | 'gemini', or a Gemini model list (optionally @thinking)."""
    if spec in ("hybrid", "groq", "gemini"):
        os.environ["ROUTER"] = spec
        spec_model = os.getenv("GEMINI_MODEL", compiler.DEFAULT_MODELS)
    else:
        os.environ["ROUTER"] = "gemini"
        spec_model = spec
    model, _, thinking = spec_model.partition("@")
    os.environ["GEMINI_MODEL"] = model
    if thinking:
        os.environ["GEMINI_THINKING"] = thinking
    else:
        os.environ.pop("GEMINI_THINKING", None)
    compiler._cache.clear()
    ok, times, wrong = 0, [], []
    for i in range(0, len(CORPUS), BATCH):
        chunk = CORPUS[i:i + BATCH]
        rs = {"version": "bench", "default": {"decision": "APPROVE", "reason": "NONE"},
              "rules": [{"id": f"R{i + j}", "priority": j, "enabled": True, "text": t} for j, (t, _) in enumerate(chunk)]}
        t0 = time.monotonic()
        try:
            got = await compiler.compile_ruleset(rs)
        except Exception as e:  # noqa: BLE001
            wrong.append(f"chunk {i}: {e}")
            times.append(time.monotonic() - t0)
            continue
        times.append(time.monotonic() - t0)
        for (text, exp), g in zip(chunk, got):
            if canon(g) == canon(exp):
                ok += 1
            else:
                wrong.append(f"{text[:70]}...\n    got {canon(g)}\n    exp {canon(exp)}")
    print(f"\n== {model}: {ok}/{len(CORPUS)} correct, batch latency avg {sum(times)/len(times):.2f}s max {max(times):.2f}s")
    for w in wrong:
        print("  x", w)


async def main():
    models = sys.argv[1:] or ["gemini-2.5-flash"]
    for m in models:
        await run(m)


asyncio.run(main())
