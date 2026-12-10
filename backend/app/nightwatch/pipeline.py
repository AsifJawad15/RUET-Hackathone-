"""Decision pipeline (Problem Statement §10) for one event, run in seq order by the Sequencer."""
import json
import logging
from datetime import datetime

from app.nightwatch.engine import run_rules
from app.nightwatch.facts import DHAKA, FactContext, parse_ts
from app.nightwatch.keywords import IN_TYPES, OUT_TYPES
from app.nightwatch.session import Pending, Result, Session

log = logging.getLogger("nightwatch")

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
COMPILATION_FAILED: Result = (422, {"error": "COMPILATION_FAILED"})


def _ack() -> Result:
    return 200, dict(ACK, reason_codes=["NONE"], matched_rules=[], actions=[])


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def _explain(decision: str, reasons: list[str], matched: list[str], facts: dict, note: str = "") -> str:
    who = ", ".join(matched) if matched else "default"
    text = f"{decision} by {who} ({', '.join(reasons)})"
    if note:
        text += f"; {note}"
    if facts:
        text += "; facts: " + ", ".join(f"{k}={_j(v)}" for k, v in facts.items())
    return text + "."


async def _compiled(p: Pending):
    """Await the speculative compile. Returns compiled rules or None on failure."""
    try:
        return await p.compile_task
    except Exception as e:  # noqa: BLE001
        log.warning("compile failed: %s", e)
        return None


async def process(s: Session, p: Pending) -> Result:
    ev = p.event
    t = ev["type"]
    ts = parse_ts(ev["ts"]).timestamp()
    seq = ev["seq"]

    try:
        if t == "SESSION_START":
            compiled = await _compiled(p)
            if compiled is None:
                s.rules = []  # night exists with config and accounts but no rules: default only
                return COMPILATION_FAILED
            s.rules = compiled
            return _ack()

        if t == "RULES_UPDATE":
            compiled = await _compiled(p)
            if compiled is None:
                return COMPILATION_FAILED  # previous ruleset stays in force
            s.rules = compiled
            s.default = dict(ev["rules"]["default"])
            return _ack()

        if t == "ANALYST_VERDICT":
            _verdict(s, ev)
            return _ack()

        if t in IN_TYPES:
            acct = ev["account_id"]
            s.accounts[acct] += ev["amount"]  # always credited, even into a frozen account
            s.decisions[seq] = "APPROVE"
            return 200, {"decision": "APPROVE", "reason_codes": ["NONE"], "matched_rules": [], "actions": [],
                         "balance_after": s.accounts[acct], "facts": {},
                         "explanation": f"APPROVE: incoming {t} of {ev['amount']} credited."}

        if t in OUT_TYPES:
            return _money_out(s, ev, ts)

        return _ack()  # LOGIN, SIM_SWAP, DEVICE_CHANGE, PASSWORD_RESET, BENEFICIARY_ADD, SESSION_END
    finally:
        # every processed event (whatever its answer) becomes history for later features
        s.history.append((ev, ts))
        s.by_seq[seq] = ev


def _money_out(s: Session, ev: dict, ts: float) -> Result:
    acct, amount, seq = ev["account_id"], ev["amount"], ev["seq"]
    available = s.accounts[acct]

    def reply(decision, reasons, matched=(), actions=(), facts=None, note=""):
        s.decisions[seq] = decision
        f = facts or {}
        return 200, {"decision": decision, "reason_codes": list(reasons), "matched_rules": list(matched),
                     "actions": list(actions), "balance_after": s.accounts[acct], "facts": f,
                     "explanation": _explain(decision, list(reasons), list(matched), f, note)}

    # step 2: frozen account
    if acct in s.frozen:
        return reply("DECLINE", ["ACCOUNT_FROZEN"], note="source account is frozen")
    # step 3: funds
    if available < amount:
        return reply("DECLINE", ["INSUFFICIENT_FUNDS"], note=f"available {available} < amount {amount}")

    # step 4: rule engine
    ctx = FactContext(ev, ts, s.history, available, s.fraud_payees)
    out = run_rules(s.rules, s.default, ctx)
    decision, reasons, matched, facts = out["decision"], out["reasons"], out["matched"], out["facts"]
    note = ""

    # step 5: analyst hold capacity, per Dhaka clock hour of the event
    if decision == "HOLD":
        d = datetime.fromtimestamp(ts, DHAKA)
        hour = (d.date().isoformat(), d.hour)
        used = s.holds_used.get(hour, 0)
        if used >= s.hold_capacity:
            decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            note = f"analyst capacity {s.hold_capacity}/h used up"
        else:
            s.holds_used[hour] = used + 1

    # step 6: freeze
    actions = []
    if decision == "DECLINE" and out["freeze"]:
        actions = [{"type": "FREEZE", "account_id": acct}]
        s.frozen.add(acct)

    # step 7: apply money effect
    internal_to = None
    if ev.get("type") == "TRANSFER" and ev.get("rail") == "INTERNAL":
        internal_to = ev["counterparty"]["account_id"]
    if decision == "APPROVE":
        s.accounts[acct] -= amount
        if internal_to is not None:
            s.accounts[internal_to] += amount
    elif decision == "HOLD":
        s.accounts[acct] -= amount  # reserved
        s.holds[seq] = {"account": acct, "amount": amount, "to": internal_to}

    return reply(decision, reasons, matched, actions, facts, note)


def _verdict(s: Session, ev: dict) -> None:
    ref = ev["ref_seq"]
    if ref >= ev["seq"]:
        return  # still in the future: no effect
    hold = s.holds.pop(ref, None)
    if hold is not None:
        if ev["verdict"] == "FRAUD":
            s.accounts[hold["account"]] += hold["amount"]  # released
        else:  # LEGIT: reservation becomes the final debit (captured)
            if hold["to"] is not None:
                s.accounts[hold["to"]] += hold["amount"]
    target = s.by_seq.get(ref)
    if ev["verdict"] == "FRAUD" and target is not None and target.get("type") == "TRANSFER":
        s.fraud_payees.add(target["counterparty"]["account_id"])
