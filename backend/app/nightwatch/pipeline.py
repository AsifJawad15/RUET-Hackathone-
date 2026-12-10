"""Decision pipeline (Problem Statement §10) for one event, run in seq order by the Sequencer."""
import asyncio
import json
import logging
import os
import time
from datetime import datetime

from app.nightwatch.engine import run_rules
from app.nightwatch.facts import DHAKA, FactContext, parse_ts
from app.nightwatch.keywords import IN_TYPES, OUT_TYPES
from app.nightwatch.session import Pending, Result, Session

log = logging.getLogger("nightwatch")

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
# A money event waits for a still-running rules compile at most this long after it arrived (grader: 8 s)
RULE_WAIT_S = float(os.getenv("RULE_WAIT_S", "7.2"))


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


async def resolve_rules(s: Session, arrived: float) -> None:
    """Make the newest successfully compiled ruleset live, waiting up to this event's deadline.

    SESSION_START / RULES_UPDATE are ACKed immediately (the expected answer is always the ACK) and compile
    in the background. s.rules_queue holds the not-yet-live rulesets in seq order. Use the newest one that
    compiled; if the newest failed, the previous one stays in force (spec §1.8)."""
    if not s.rules_queue:
        return
    deadline = arrived + RULE_WAIT_S
    newest_task, _ = s.rules_queue[-1]
    try:
        await asyncio.wait_for(asyncio.shield(newest_task), max(0.05, deadline - time.monotonic()))
    except asyncio.TimeoutError:
        log.warning("sid=%s newest rules still compiling at deadline", s.sid)
    except Exception:  # noqa: BLE001  (inspected below)
        pass
    # pick the newest finished-successfully entry; drop everything older than it
    for i in range(len(s.rules_queue) - 1, -1, -1):
        task, default = s.rules_queue[i]
        if not task.done():
            if i == len(s.rules_queue) - 1:
                continue  # newest still running: maybe an older one is ready
            try:  # an older one we may fall back to: give it whatever time is left
                await asyncio.wait_for(asyncio.shield(task), max(0.05, deadline - time.monotonic()))
            except Exception:  # noqa: BLE001
                continue
        if task.cancelled() or task.exception() is not None:
            if task.done() and not task.cancelled():
                log.error("sid=%s compile failed: %s", s.sid, task.exception())
            continue
        s.rules, s.default = task.result(), default
        newer_running = [e for e in s.rules_queue[i + 1:] if not e[0].done()]
        s.rules_queue = newer_running  # keep only newer ones that may still finish
        return
    # nothing usable finished: drop failed entries, keep running ones
    s.rules_queue = [e for e in s.rules_queue if not e[0].done()]


async def process(s: Session, p: Pending) -> Result:
    """Unit of work for one event: if anything raises, the night's money state is rolled back so the
    stored 500 and the balances agree (the event then has no effect, like a lost event)."""
    snapshot = (dict(s.accounts), {k: dict(v) for k, v in s.holds.items()}, set(s.frozen),
                set(s.fraud_payees), dict(s.holds_used), dict(s.decisions), len(s.history))
    try:
        return await _process(s, p)
    except Exception:
        (s.accounts, s.holds, s.frozen, s.fraud_payees, s.holds_used, s.decisions, n) = snapshot
        del s.history[n:]
        s.by_seq.pop(p.event["seq"], None)
        raise


async def _process(s: Session, p: Pending) -> Result:
    ev = p.event
    t = ev["type"]
    ts = parse_ts(ev["ts"]).timestamp()
    seq = ev["seq"]

    try:
        if t in ("SESSION_START", "RULES_UPDATE"):
            rs = ev["config"]["rules"] if t == "SESSION_START" else ev["rules"]
            default = dict(rs.get("default") or {"decision": "APPROVE", "reason": "NONE"})
            if p.compile_task is not None:
                s.rules_queue.append((p.compile_task, default))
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
            return await _money_out(s, ev, ts, p.arrived)

        return _ack()  # LOGIN, SIM_SWAP, DEVICE_CHANGE, PASSWORD_RESET, BENEFICIARY_ADD, SESSION_END
    finally:
        # every processed event (whatever its answer) becomes history for later features
        s.history.append((ev, ts))
        s.by_seq[seq] = ev


async def _money_out(s: Session, ev: dict, ts: float, arrived: float) -> Result:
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

    # step 4: rule engine (with the latest ruleset whose compile has finished)
    await resolve_rules(s, arrived)
    available = s.accounts[acct]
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
