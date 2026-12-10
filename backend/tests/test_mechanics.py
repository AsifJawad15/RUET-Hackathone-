"""Synthetic nights for bank mechanics, ordering, idempotency, validation and operators."""
import asyncio

from app.nightwatch import compiler
from app.nightwatch.engine import compare

CUST = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000,
        "home_geo": "Rajshahi", "account_age_days": 1000, "last_active_days": 1}
CUST2 = dict(CUST, id="C-2")


def ts(m: int, s: int = 0) -> str:
    from datetime import datetime, timedelta
    return (datetime.fromisoformat("2026-12-10T22:00:00+06:00") + timedelta(minutes=m, seconds=s)).isoformat()


def ev(seq, type_, minute, sid="N1", **kw):
    e = {"session_id": sid, "seq": seq, "type": type_, "ts": ts(minute), "received_at": ts(minute, 1)}
    e.update(kw)
    return e


def rule(rid, prio, text, when, decision, reason, stop, freeze=False, enabled=True):
    compiler._cache[compiler._h(text)] = compiler.check_rule(
        {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze}, "stop": stop})
    return {"id": rid, "priority": prio, "enabled": enabled, "text": text}


def start(sid="N1", rules=(), cap=2, gap=300, accounts=None, default=("APPROVE", "NONE")):
    accounts = accounts or [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
                            {"account_id": "A-2", "customer_id": "C-2", "balance": 5000}]
    return ev(1, "SESSION_START", 0, sid=sid, config={
        "night_start": ts(0), "night_end": ts(300), "hold_capacity_per_hour": cap, "gap_timeout_ms": gap,
        "accounts": accounts,
        "rules": {"version": "T", "default": {"decision": default[0], "reason": default[1]}, "rules": list(rules)}})


def transfer(seq, minute, amount, sid="N1", acct="A-1", cust=CUST, cp="X-9", rail="NPSB", first_seen=None, **kw):
    return ev(seq, "TRANSFER", minute, sid=sid, customer=cust, account_id=acct, amount=amount, rail=rail,
              device_id="D-1", geo="Dhaka", counterparty={"account_id": cp, "bank": "B", "name": "N",
                                                          "first_seen": first_seen}, **kw)


BIG = {"fact": "event.amount", "op": "gte", "value": 10000}


# ---------------------------------------------------------------- operators
def test_operator_semantics():
    assert compare(True, "eq", True) and not compare(True, "eq", 1) and not compare(1, "eq", True)
    assert not compare(None, "neq", 5) and not compare(None, "not_in", [1])
    assert not compare("5", "neq", 5)  # type mismatch is false, even for neq
    assert compare(5, "gte", 5) and not compare(True, "gt", 0)
    assert compare("x", "not_in", []) and not compare("x", "in", [])
    assert not compare(1, "in", [True]) and compare(1, "in", [1])
    assert compare("Send the GIFT now", "contains_any", ["gift"]) and not compare("abc", "contains_any", [])
    assert compare("anything", "contains_any", [""]) and not compare(5, "contains_any", ["5"])
    assert compare(None, "is_missing", None) and not compare(0, "is_missing", None)


# ---------------------------------------------------------------- pipeline + ledger
async def test_hold_capacity_freeze_verdicts_internal(post):
    rules = [
        rule("R-FRZ", 5, "t-freeze", {"fact": "event.amount", "op": "gte", "value": 50000},
             "DECLINE", "ACCOUNT_TAKEOVER", True, freeze=True),
        rule("R-HOLD", 10, "t-hold", BIG, "HOLD", "MULE_ACTIVITY", False),
    ]
    assert (await post(start(rules=rules, cap=2)))[0] == 200
    s, b = await post(transfer(2, 1, 10000))
    assert (b["decision"], b["balance_after"], b["reason_codes"]) == ("HOLD", 90000, ["MULE_ACTIVITY"])
    s, b = await post(transfer(3, 2, 10000))
    assert b["decision"] == "HOLD" and b["balance_after"] == 80000
    s, b = await post(transfer(4, 3, 10000))  # 3rd hold in the same hour: capacity 2 used up
    assert (b["decision"], b["reason_codes"], b["matched_rules"]) == ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["R-HOLD"])
    assert b["balance_after"] == 70000
    # verdicts: FRAUD releases seq 2, LEGIT captures seq 3, verdict on a non-hold does nothing
    assert (await post(ev(5, "ANALYST_VERDICT", 4, ref_seq=2, verdict="FRAUD")))[1]["decision"] == "ACK"
    await post(ev(6, "ANALYST_VERDICT", 5, ref_seq=3, verdict="LEGIT"))
    await post(ev(7, "ANALYST_VERDICT", 6, ref_seq=4, verdict="LEGIT"))
    s, b = await post(transfer(8, 7, 100))
    assert b["decision"] == "APPROVE" and b["balance_after"] == 80000 - 100
    assert b["facts"] == {}  # rules read only event.* fields
    # payee X-9 confirmed fraud through the FRAUD verdict on seq 2
    # freeze: decline + freeze, later money-out declined ACCOUNT_FROZEN, money-in still credited
    s, b = await post(transfer(9, 8, 60000, cp="X-1"))
    assert b["decision"] == "DECLINE" and b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert b["matched_rules"] == ["R-FRZ"] and b["balance_after"] == 79900
    s, b = await post(transfer(10, 9, 5))
    assert (b["decision"], b["reason_codes"], b["matched_rules"]) == ("DECLINE", ["ACCOUNT_FROZEN"], [])
    s, b = await post(ev(11, "SALARY_CREDIT", 10, customer=CUST, account_id="A-1", amount=1000, source="ACME"))
    assert (b["decision"], b["balance_after"]) == ("APPROVE", 80900)
    # INTERNAL approved transfer credits the receiving account
    s, b = await post(transfer(12, 11, 1000, acct="A-2", cust=CUST2, cp="A-1", rail="INTERNAL", first_seen="2026-01-01"))
    assert b["decision"] == "APPROVE" and b["balance_after"] == 4000
    s, b = await post(transfer(13, 12, 999999, acct="A-2", cust=CUST2))
    assert (b["decision"], b["reason_codes"], b["balance_after"]) == ("DECLINE", ["INSUFFICIENT_FUNDS"], 4000)


async def test_facts_features_and_confirmed_fraud(post):
    rules = [rule("R-F", 1, "t-facts", {"all": [
        {"fact": "f.out_count_10m", "op": "gte", "value": 0},
        {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": False},
        {"fact": "f.card_30m", "op": "gte", "value": 0},
        {"fact": "account.balance", "op": "gte", "value": 0},
        {"fact": "f.failed_logins_50m", "op": "gte", "value": 0},
        {"fact": "txn.amount_pct_of_monthly_avg", "op": "gte", "value": 0},
        {"fact": "f.mins_since_login", "op": "gte", "value": 0},
        {"fact": "counterparty.mins_since_beneficiary_add", "op": "gte", "value": 0},
        {"fact": "f.senders_15m", "op": "gte", "value": 0},
    ]}, "HOLD", "MULE_ACTIVITY", False)]
    await post(start(rules=rules, cap=10))
    await post(ev(2, "LOGIN", 1, customer=CUST, device_id="D-1", geo="Dhaka", success=True))
    await post(ev(3, "BENEFICIARY_ADD", 2, customer=CUST, beneficiary={"account_id": "X-9", "bank": "B", "name": "N"}))
    s, b = await post(transfer(4, 5, 3000))
    assert b["facts"] == {"f.out_count_10m": 0, "counterparty.confirmed_fraud": False, "f.card_30m": None,
                          "account.balance": 100000, "f.failed_logins_50m": None,
                          "txn.amount_pct_of_monthly_avg": 10, "f.mins_since_login": 4,
                          "counterparty.mins_since_beneficiary_add": 3, "f.senders_15m": 1}
    # card_30m is missing (null) on a transfer, so the all[] cannot match: default APPROVE
    assert b["decision"] == "APPROVE" and b["matched_rules"] == []
    await post(ev(5, "ANALYST_VERDICT", 6, ref_seq=4, verdict="FRAUD"))
    s, b = await post(transfer(6, 7, 3000))
    assert b["facts"]["counterparty.confirmed_fraud"] is True and b["facts"]["f.out_count_10m"] == 1


async def test_window_edges_and_disabled_rules(post):
    rules = [rule("R-W", 1, "t-window", {"fact": "f.out_count_10m", "op": "gte", "value": 1}, "HOLD", "MULE_ACTIVITY", False),
             rule("R-OFF", 0, "t-off", {"fact": "f.tr_max_60m", "op": "gte", "value": 0}, "DECLINE", "MULE_ACTIVITY", True,
                  enabled=False)]
    await post(start(rules=rules, cap=10))
    await post(transfer(2, 0, 100))
    s, b = await post(transfer(3, 10, 100))  # exactly 10 minutes later: both ends included
    assert b["decision"] == "HOLD" and b["facts"] == {"f.out_count_10m": 1}  # disabled rule's facts not echoed
    s, b = await post(transfer(4, 21, 100))  # seq 3 at minute 10 -> 11 minutes ago, outside
    assert b["decision"] == "APPROVE" and b["facts"] == {"f.out_count_10m": 0}


async def test_rules_update_sees_earlier_history_and_stop(post):
    await post(start(rules=[], cap=10))
    for i, m in ((2, 1), (3, 2)):
        await post(ev(i, "LOGIN", m, customer=CUST, device_id="D-1", geo="Dhaka", success=False))
    upd = {"version": "R-2", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [
        rule("R-B", 2, "t-b", {"fact": "f.failed_logins_30m", "op": "gte", "value": 2}, "DECLINE", "ACCOUNT_TAKEOVER", False),
        rule("R-A", 2, "t-a", {"fact": "f.failed_logins_30m", "op": "gte", "value": 2}, "HOLD", "MULE_ACTIVITY", True),
    ]}
    assert (await post(ev(4, "RULES_UPDATE", 3, rules=upd)))[1]["decision"] == "ACK"
    s, b = await post(transfer(5, 4, 100))
    # same priority -> id order: R-A first, it stops
    assert (b["decision"], b["matched_rules"], b["reason_codes"]) == ("HOLD", ["R-A"], ["MULE_ACTIVITY"])


async def test_multiple_matches_strictest_wins(post):
    rules = [rule("R1", 1, "t-m1", BIG, "HOLD", "MULE_ACTIVITY", False),
             rule("R2", 2, "t-m2", BIG, "DECLINE", "ACCOUNT_TAKEOVER", False),
             rule("R3", 3, "t-m3", BIG, "APPROVE", "NONE", False)]
    await post(start(rules=rules))
    s, b = await post(transfer(2, 1, 20000))
    assert b["decision"] == "DECLINE" and b["matched_rules"] == ["R1", "R2", "R3"]
    # organizer clarification: only reasons of rules whose decision won (R2 DECLINE), not R1's HOLD reason
    assert b["reason_codes"] == ["ACCOUNT_TAKEOVER"] and b["actions"] == []


# ---------------------------------------------------------------- ordering + idempotency
async def test_out_of_order_gap_timeout_and_stale(post):
    await post(start(gap=300))
    t0 = asyncio.get_running_loop().time()
    # seq 2 is lost: seq 3 waits gap_timeout (300 ms) and then is processed
    s, b = await post(ev(3, "SIM_SWAP", 2, customer=CUST))
    assert s == 200 and b["decision"] == "ACK"
    assert asyncio.get_running_loop().time() - t0 >= 0.25
    s, b = await post(ev(2, "SIM_SWAP", 1, customer=CUST))  # late copy of a given-up seq
    assert (s, b) == (409, {"error": "STALE_SEQ"})
    # out of order wave: 5 then 4 -> both answered, processed in seq order
    r5, r4 = await asyncio.gather(post(transfer(5, 6, 100)), post_later(post, transfer(4, 5, 200)))
    assert r4[1]["balance_after"] == 99800 and r5[1]["balance_after"] == 99700
    # duplicate (even with a different received_at) -> identical answer; changed payload -> 409
    dup = transfer(5, 6, 100)
    dup["received_at"] = ts(9)
    assert await post(dup) == r5
    assert await post(transfer(5, 6, 101)) == (409, {"error": "PAYLOAD_MISMATCH"})


async def post_later(post, e, delay=0.05):
    await asyncio.sleep(delay)
    return await post(e)


async def test_burst_same_account_never_overdraws(post):
    await post(start(accounts=[{"account_id": "A-1", "customer_id": "C-1", "balance": 1000}]))
    events = [transfer(i, i, 300) for i in range(2, 32)]
    results = await asyncio.gather(*(post(e) for e in reversed(events)))
    approved = sum(1 for _, b in results if b["decision"] == "APPROVE")
    assert approved == 3
    by_seq = {e["seq"]: r for e, r in zip(reversed(events), results)}
    assert by_seq[2][1]["balance_after"] == 700 and by_seq[5][1]["reason_codes"] == ["INSUFFICIENT_FUNDS"]


# ---------------------------------------------------------------- validation
async def test_validation_codes(client, post):
    r = await client.post("/decide", content=b"{not json")
    assert (r.status_code, r.json()) == (400, {"error": "MALFORMED_JSON"})
    r = await client.post("/decide", content=b"[1,2]")
    assert r.json() == {"error": "MALFORMED_JSON"}
    await post(start())
    good = transfer(2, 1, 100)
    cases = [
        ({k: v for k, v in good.items() if k != "amount"}, "MISSING_FIELD"),
        (dict(good, amount=None), "MISSING_FIELD"),
        (dict(good, amount=-5), "INVALID_FIELD"),
        (dict(good, amount=10.5), "INVALID_FIELD"),
        (dict(good, amount=True), "INVALID_FIELD"),
        (dict(good, rail="SWIFT"), "INVALID_FIELD"),
        (dict(good, ts="yesterday"), "INVALID_FIELD"),
        (dict(good, type="TELEPORT"), "UNKNOWN_TYPE"),
        (dict(good, session_id="NOPE"), "UNKNOWN_SESSION"),
        (dict(good, account_id="A-404"), "UNKNOWN_ACCOUNT"),
        (transfer(2, 1, 100, rail="INTERNAL", cp="A-404"), "UNKNOWN_ACCOUNT"),
        (dict(good, customer={k: v for k, v in CUST.items() if k != "segment"}), "MISSING_FIELD"),
    ]
    for bad, code in cases:
        s, b = await post(bad)
        assert (s, b) == (400, {"error": code}), (bad, b)
    # an invalid event does not take the seq's turn
    s, b = await post(good)
    assert s == 200 and b["decision"] == "APPROVE"


async def test_failed_compile_acks_and_keeps_previous_rules(post, monkeypatch):
    rules = [rule("R-H", 1, "t-keep", BIG, "HOLD", "MULE_ACTIVITY", False)]
    await post(start(rules=rules, cap=10))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    upd = {"version": "R-X", "default": {"decision": "DECLINE", "reason": "NONE"},
           "rules": [{"id": "R-NEW", "priority": 1, "enabled": True, "text": "uncompilable text never seen"}]}
    e = ev(2, "RULES_UPDATE", 1, rules=upd)
    ack = (200, {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []})
    assert await post(e) == ack  # the expected answer is always the ACK; compile runs in the background
    assert await post(e) == ack  # duplicate -> same answer
    s, b = await post(transfer(3, 2, 20000))
    assert b["decision"] == "HOLD" and b["matched_rules"] == ["R-H"]


async def test_slow_compile_does_not_block_ack(post, monkeypatch):
    """SESSION_START is ACKed at once; the first money event waits for the background compile."""
    import time as _t
    slow_text = "slow rule text"

    async def slow_compile(ruleset, budget=None):
        await asyncio.sleep(0.6)
        return [{"id": "R-S", "priority": 1, "enabled": True,
                 **compiler.check_rule({"when": BIG, "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY"},
                                        "stop": False})}]
    monkeypatch.setattr(compiler, "compile_ruleset", slow_compile)
    t0 = _t.monotonic()
    s, b = await post(start(rules=[{"id": "R-S", "priority": 1, "enabled": True, "text": slow_text}], cap=10))
    assert b["decision"] == "ACK" and _t.monotonic() - t0 < 0.3
    s, b = await post(transfer(2, 1, 20000))
    assert b["decision"] == "HOLD" and b["matched_rules"] == ["R-S"]


async def test_hostile_bodies_get_400_not_500(client):
    deep = b"[" * 100000 + b"]" * 100000
    r = await client.post("/decide", content=deep)
    assert (r.status_code, r.json()) == (400, {"error": "MALFORMED_JSON"})
    r = await client.post("/decide", content=b'{"a": "' + b"x" * 2_000_000 + b'"}')
    assert (r.status_code, r.json()) == (400, {"error": "MALFORMED_JSON"})
    r = await client.post("/decide", content=b'{"session_id": "x", "seq": NaN}')
    assert r.status_code == 400


# ---------------------------------------------------------------- audit regressions (NW-03..NW-07)
async def test_nw04_unlisted_and_inapplicable_fields_are_missing(post):
    rules = [rule("R-M", 1, "t-merchant-bd", {"fact": "event.merchant.country", "op": "eq", "value": "BD"},
                  "DECLINE", "CARD_TESTING", True),
             rule("R-X", 2, "t-extra-field", {"fact": "event.risk_score", "op": "gte", "value": 1},
                  "DECLINE", "MULE_ACTIVITY", True)]
    await post(start(rules=rules))
    bill = ev(2, "BILL_PAY", 1, customer=CUST, account_id="A-1", amount=100, biller_category="GAS",
              merchant={"id": "M", "category": "X", "country": "BD"}, risk_score=99)  # fields BILL_PAY doesn't have
    s, b = await post(bill)
    assert (b["decision"], b["matched_rules"]) == ("APPROVE", [])


async def test_nw05_nw06_timestamp_offset_and_account_owner(post):
    await post(start())
    bad_ts = dict(transfer(2, 1, 10), received_at="2026-12-10T21:01:01+05:00")
    assert await post(bad_ts) == (400, {"error": "INVALID_FIELD"})
    wrong_owner = transfer(2, 1, 10, acct="A-1", cust=CUST2)
    assert await post(wrong_owner) == (400, {"error": "INVALID_FIELD"})
    s, b = await post(transfer(2, 1, 10))  # the corrected event still gets its seq's turn
    assert s == 200 and b["balance_after"] == 99990


async def test_nw07_exception_rolls_back_money(post, monkeypatch):
    from app.nightwatch import pipeline
    await post(start())
    real = pipeline._explain
    monkeypatch.setattr(pipeline, "_explain", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    s, b = await post(transfer(2, 1, 35, acct="A-2", cust=CUST2, cp="A-1", rail="INTERNAL", first_seen="2026-01-01"))
    assert s == 500
    monkeypatch.setattr(pipeline, "_explain", real)
    s, b = await post(transfer(3, 2, 1, acct="A-2", cust=CUST2, cp="A-1", rail="INTERNAL", first_seen="2026-01-01"))
    assert b["balance_after"] == 4999  # the failed event moved no money


async def test_nw03_unverified_translation_is_not_cached(monkeypatch):
    from app.nightwatch import compiler as c
    text = "If the amount is 7 Taka or more, hold it for the analysts as mule activity and keep checking the rest."
    calls = []

    async def wrong(provider, model, key, user, deadline):
        calls.append(1)
        return {"when": {"fact": "event.amount", "op": "gte", "value": 77},
                "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False}, "stop": False}
    monkeypatch.setattr(c, "_request", wrong)
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(c, "HEDGE_S", 0.05)
    rs = {"version": "T", "default": {"decision": "APPROVE", "reason": "NONE"},
          "rules": [{"id": "R7", "priority": 1, "enabled": True, "text": text}]}
    out = await c.compile_ruleset(rs, budget=0.8)
    assert out[0]["when"]["value"] == 77          # best effort for this night only...
    assert c._h(text) not in c._cache             # ...never cached for other nights


async def test_reason_codes_only_from_winning_decision(post):
    rules = [rule("W1", 1, "t-w1", BIG, "DECLINE", "MULE_ACTIVITY", False),
             rule("W2", 2, "t-w2", BIG, "HOLD", "CARD_TESTING", False),
             rule("W3", 3, "t-w3", BIG, "DECLINE", "ACCOUNT_TAKEOVER", False),
             rule("W4", 4, "t-w4", BIG, "DECLINE", "MULE_ACTIVITY", False)]
    await post(start(rules=rules))
    s, b = await post(transfer(2, 1, 20000))
    assert b["decision"] == "DECLINE" and b["matched_rules"] == ["W1", "W2", "W3", "W4"]
    assert b["reason_codes"] == ["MULE_ACTIVITY", "ACCOUNT_TAKEOVER"]  # W2's HOLD reason excluded, deduped
