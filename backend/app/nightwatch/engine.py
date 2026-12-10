"""Evaluate compiled rules (Rule Language §1.2-1.4) with strict operator semantics."""
import unicodedata
from typing import Any

from app.nightwatch.facts import FactContext

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def _is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _jtype(x: Any) -> str:
    if isinstance(x, bool):
        return "bool"
    if _is_num(x):
        return "num"
    if isinstance(x, str):
        return "str"
    if isinstance(x, list):
        return "list"
    if isinstance(x, dict):
        return "obj"
    return "null"


def _same(a: Any, b: Any) -> bool:
    return _jtype(a) == _jtype(b) and a == b


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def compare(fact: Any, op: str, value: Any) -> bool:
    if op == "is_missing":
        return fact is None
    if fact is None:
        return False  # every other operator is false on a missing fact (including neq / not_in)
    if op == "eq":
        return _same(fact, value)
    if op == "neq":
        return _jtype(fact) == _jtype(value) and fact != value
    if op in ("gt", "gte", "lt", "lte"):
        if not (_is_num(fact) and _is_num(value)):
            return False
        return {"gt": fact > value, "gte": fact >= value, "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        hit = any(_same(fact, v) for v in value)
        return hit if op == "in" else not hit
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        f = _norm(fact)
        return any(isinstance(v, str) and _norm(v) in f for v in value)
    return False  # unknown operator


def evaluate(cond: Any, ctx: FactContext) -> bool:
    if not isinstance(cond, dict):
        return False
    if "all" in cond:
        return all(evaluate(c, ctx) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, ctx) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], ctx)
    if "fact" in cond:
        return compare(ctx.get(cond["fact"]), cond.get("op"), cond.get("value"))
    return False


def facts_read(cond: Any, out: list[str]) -> None:
    """Collect fact names in reading order (deduplicated)."""
    if not isinstance(cond, dict):
        return
    for k in ("all", "any"):
        if k in cond:
            for c in cond[k]:
                facts_read(c, out)
            return
    if "not" in cond:
        facts_read(cond["not"], out)
        return
    name = cond.get("fact")
    if isinstance(name, str) and name not in out:
        out.append(name)


def ordered_rules(compiled: list[dict]) -> list[dict]:
    """Enabled rules, lower priority first, ties by id in code-point order."""
    return sorted((r for r in compiled if r.get("enabled", True)), key=lambda r: (r["priority"], r["id"]))


def run_rules(compiled: list[dict], default: dict, ctx: FactContext) -> dict:
    """Returns decision, reasons, matched ids, freeze flag and the facts dict."""
    rules = ordered_rules(compiled)
    names: list[str] = []
    for r in rules:
        facts_read(r["when"], names)
    facts = {n: ctx.get(n) for n in names if not n.startswith("event.")}

    matched = []
    for r in rules:
        if evaluate(r["when"], ctx):
            matched.append(r)
            if r["stop"]:
                break

    if not matched:
        return {"decision": default["decision"], "reasons": [default["reason"]], "matched": [],
                "freeze": False, "facts": facts}

    decision = max((r["then"]["decision"] for r in matched), key=SEVERITY.__getitem__)
    reasons: list[str] = []
    # Organizer clarification: reasons come only from matched rules whose decision is the winning one
    for r in (m for m in matched if m["then"]["decision"] == decision):
        code = r["then"]["reason"]
        if code not in reasons:
            reasons.append(code)
    if len(reasons) > 1 and "NONE" in reasons:
        reasons.remove("NONE")
    freeze = decision == "DECLINE" and any(
        r["then"]["decision"] == "DECLINE" and r["then"].get("freeze") for r in matched)
    return {"decision": decision, "reasons": reasons, "matched": [r["id"] for r in matched],
            "freeze": freeze, "facts": facts}
