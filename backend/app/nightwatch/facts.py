"""Compute any fact keyword for the current event: event.<path>, built-ins, f.* features.

Missing is represented by None (the spec treats missing and null the same).
"""
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.nightwatch.keywords import BUILTINS, EVENT_FIELDS, FEATURES, OUT_TYPES, Feature, field_applies

DHAKA = timezone(timedelta(hours=6))


def get_path(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def field(ev: dict, path: str) -> Any:
    """Read an event field the way the spec defines it: only fields of the event's own type (§7.3) exist;
    anything else that happens to be in the JSON is ignored (§7.2) and reads as missing."""
    if not field_applies(ev.get("type"), path):
        return None
    return get_path(ev, path)


def parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _is_int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _typed(v: Any) -> tuple:
    """Distinct-value key: values of different JSON types differ (True != 1)."""
    return (type(v).__name__, v)


class FactContext:
    """Everything a fact may read for one event. history = processed earlier events, in seq order,
    as (event, epoch_seconds) tuples."""

    def __init__(self, event: dict, ts: float, history: list[tuple[dict, float]],
                 balance_before: int | None, fraud_payees: set[str]):
        self.event = event
        self.ts = ts
        self.history = history
        self.balance_before = balance_before
        self.fraud_payees = fraud_payees
        self._cache: dict[str, Any] = {}

    def get(self, name: str) -> Any:
        if name not in self._cache:
            self._cache[name] = self._compute(name)
        return self._cache[name]

    def _compute(self, name: str) -> Any:
        if name.startswith("event."):
            # only keywords of the table (§2) on an event type that carries them; anything else is missing
            return field(self.event, name[6:]) if name in EVENT_FIELDS else None
        if name in FEATURES:
            return self._feature(FEATURES[name])
        if name in BUILTINS:
            return self._builtin(name)
        return None  # not in the keyword table -> missing

    # ---------------- built-ins ----------------
    def _builtin(self, name: str) -> Any:
        e = self.event
        etype = e.get("type")
        out = etype in OUT_TYPES
        if name == "account.balance":
            return self.balance_before if out else None
        if name == "txn.hour":
            return datetime.fromtimestamp(self.ts, DHAKA).hour if out else None
        if name == "txn.geo_is_home":
            geo = field(e, "geo")
            if not out or geo is None:
                return None
            home = field(e, "customer.home_geo")
            return geo == home
        if name == "txn.amount_pct_of_monthly_avg":
            amt, avg = field(e, "amount"), field(e, "customer.avg_monthly_out")
            if not out or not _is_int(amt):
                return None
            avg = avg if _is_int(avg) else 0
            return (amt * 100) // max(1, avg)
        # counterparty.* : transfers only
        if etype != "TRANSFER" or not isinstance(e.get("counterparty"), dict):
            return None
        cp = e["counterparty"]
        if name == "counterparty.is_new":
            return cp.get("first_seen") is None
        if name == "counterparty.first_seen_days":
            fs = cp.get("first_seen")
            if fs is None:
                return None
            today = datetime.fromtimestamp(self.ts, DHAKA).date()
            return (today - date.fromisoformat(fs)).days
        if name == "counterparty.confirmed_fraud":
            return cp.get("account_id") in self.fraud_payees
        if name == "counterparty.mins_since_beneficiary_add":
            cust, acct = field(e, "customer.id"), cp.get("account_id")
            if cust is None or acct is None:
                return None
            for past, pts in reversed(self.history):
                if (past.get("type") == "BENEFICIARY_ADD" and field(past, "customer.id") == cust
                        and field(past, "beneficiary.account_id") == acct):
                    return int((self.ts - pts) // 60)
            return None
        return None

    # ---------------- features ----------------
    def _qualifies(self, f: Feature, ev: dict, key_value: Any) -> bool:
        if ev.get("type") not in f.types:
            return False
        kv = field(ev, f.key)
        if kv is None or not (type(kv) is type(key_value) and kv == key_value):
            return False
        return f.where(ev) if f.where else True

    def _feature(self, f: Feature) -> Any:
        key_value = field(self.event, f.key)
        if key_value is None:
            return None  # current event has no value at the key -> missing

        matches: list[tuple[dict, float]] = []
        for past, pts in self.history:
            if f.window is not None and not (self.ts - f.window * 60 <= pts <= self.ts):
                continue
            if self._qualifies(f, past, key_value):
                matches.append((past, pts))
        if f.include_current and self._qualifies(f, self.event, key_value):
            matches.append((self.event, self.ts))

        if f.kind == "count":
            return len(matches)
        if f.kind == "distinct":
            vals = {_typed(v) for ev, _ in matches if (v := field(ev, f.value)) is not None}
            return len(vals)
        if f.kind == "sum":
            return sum(v for ev, _ in matches if _is_int(v := field(ev, f.value)))
        if f.kind == "max":
            vals = [v for ev, _ in matches if _is_int(v := field(ev, f.value))]
            return max(vals) if vals else None
        if f.kind == "latest":
            if not matches:
                return None
            return field(matches[-1][0], f.value)
        if f.kind == "mins_since":
            if not matches:
                return None
            return int((self.ts - matches[-1][1]) // 60)
        raise ValueError(f.kind)
