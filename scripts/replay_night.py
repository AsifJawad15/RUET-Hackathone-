"""Replay a night file against a running service and print every mismatch.

usage (from backend/):  .venv/Scripts/python ../scripts/replay_night.py <night.json> [--url https://...]
A fresh session_id suffix is added so the same file can be replayed many times.
"""
import argparse
import asyncio
import os
import sys
import time
import uuid

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from tests.replay import load, replay  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("night")
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--copies", type=int, default=1, help="run N copies of the night concurrently")
    args = ap.parse_args()

    async with httpx.AsyncClient(base_url=args.url.rstrip("/"), timeout=10) as c:
        r = await c.get("/health")
        print("health:", r.status_code, r.text)

        async def post(ev):
            t0 = time.monotonic()
            r = await c.post("/decide", json=ev)
            dt = time.monotonic() - t0
            if dt > 4:
                print(f"  slow: seq {ev.get('seq')} {ev.get('type')} took {dt:.2f}s")
            try:
                return r.status_code, r.json()
            except ValueError:
                return r.status_code, r.text

        async def one(i):
            night = load(args.night)
            suffix = f"-{uuid.uuid4().hex[:6]}"
            for d in night["deliveries"]:
                d["event"]["session_id"] += suffix
            return await replay(night, post)

        t0 = time.monotonic()
        results = await asyncio.gather(*(one(i) for i in range(args.copies)))
        bad = [p for r in results for p in r]
        print(f"{args.copies} night(s) in {time.monotonic() - t0:.1f}s: {len(bad)} mismatch(es)")
        for p in bad[:40]:
            print("  x", p)


asyncio.run(main())
