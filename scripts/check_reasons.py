"""Live check of the organizer's reason_codes clarification (new code: only the winning decision's reasons)."""
import random
import sys

import httpx

URL = sys.argv[1] if len(sys.argv) > 1 else "https://ruet-hackathone-production.up.railway.app"
sid = f"REASONS-{random.randint(0, 99999)}"
n = random.randint(100, 999)
cust = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000, "home_geo": "Rajshahi",
        "account_age_days": 1000, "last_active_days": 1}
start = {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": "2026-12-10T22:00:00+06:00",
         "received_at": "2026-12-10T22:00:00+06:00",
         "config": {"night_start": "2026-12-10T22:00:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
                    "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
                    "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000}],
                    "rules": {"version": "RC", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [
                        {"id": "R-A", "priority": 1, "enabled": True,
                         "text": f"If the amount is {n} Taka or more, decline it as mule activity, and keep checking the rest."},
                        {"id": "R-B", "priority": 2, "enabled": True,
                         "text": f"If the amount is {n} Taka or more, hold it for the analysts as card testing, and keep checking the rest."}]}}}
pay = {"session_id": sid, "seq": 2, "type": "TRANSFER", "ts": "2026-12-10T22:05:00+06:00",
       "received_at": "2026-12-10T22:05:00+06:00", "customer": cust, "account_id": "A-1", "amount": n + 1,
       "rail": "NPSB", "device_id": "D-1", "geo": "Dhaka",
       "counterparty": {"account_id": "X-1", "bank": "B", "name": "N", "first_seen": "2026-01-01"}}
with httpx.Client(timeout=15) as c:
    print("start:", c.post(f"{URL}/decide", json=start).json())
    b = c.post(f"{URL}/decide", json=pay).json()
    print("payment:", {k: b.get(k) for k in ("decision", "reason_codes", "matched_rules")})
    ok = b.get("reason_codes") == ["MULE_ACTIVITY"] and b.get("matched_rules") == ["R-A", "R-B"]
    print("NEW reason_codes rule LIVE" if ok else "old code (or rules not compiled yet)")
