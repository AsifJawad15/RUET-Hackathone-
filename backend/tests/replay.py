"""Replay a night file (the Night 0 format) against a client and diff every graded field."""
import asyncio
import json
from typing import Any

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "error")


def diff(expected_status: int, expected: dict, status: int, got: Any) -> list[str]:
    out = []
    if status != expected_status:
        out.append(f"status {status} != {expected_status}")
    if not isinstance(got, dict):
        return out + [f"body not an object: {got!r}"]
    for k in GRADED:
        if k in expected and expected[k] != got.get(k):
            out.append(f"{k}: got {got.get(k)!r} expected {expected[k]!r}")
    for k, v in (expected.get("facts") or {}).items():
        gv = (got.get("facts") or {}).get(k)
        if gv != v or type(gv) is not type(v):
            out.append(f"facts[{k}]: got {gv!r} expected {v!r}")
    return out


async def replay(night: dict, post, stagger: float = 0.05) -> list[str]:
    """post(event) -> (status, body). Sends seq deliveries one at a time and each ooo block concurrently
    in its wave order. Returns a list of human-readable mismatches (empty = perfect)."""
    deliveries = night["deliveries"]
    problems: list[str] = []

    async def one(d: dict, delay: float = 0.0):
        if delay:
            await asyncio.sleep(delay)
        status, body = await post(d["event"])
        for p in diff(d["status"], d["body"], status, body):
            problems.append(f"seq {d['event'].get('seq')} ({d['event'].get('type')}): {p}")

    i = 0
    while i < len(deliveries):
        d = deliveries[i]
        if d.get("wave") == "ooo":
            block = d.get("block")
            group = []
            while i < len(deliveries) and deliveries[i].get("wave") == "ooo" and deliveries[i].get("block") == block:
                group.append(deliveries[i])
                i += 1
            order = night["waves"][block]["order"] if block is not None else [g["event"]["seq"] for g in group]
            by_seq = {g["event"]["seq"]: g for g in group}
            ordered = [by_seq[s] for s in order if s in by_seq] + [g for g in group if g["event"]["seq"] not in order]
            await asyncio.gather(*(one(g, n * stagger) for n, g in enumerate(ordered)))
        else:
            await one(d)
            i += 1
    return problems


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)
