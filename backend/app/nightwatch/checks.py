"""Deterministic checks on an LLM translation, built on the desk's fixed conventions (Rule Language §1.7).

1. outcome_from_text: the outcome words never vary ("the form may vary, never the word"), so decision,
   reason, freeze and stop are read straight from the text and override the LLM when unambiguous.
2. number_problems: every number said must be used by the rule, and every numeric value must be said.
3. quote_problems: every "quoted" value is an exact open-text value and must appear verbatim in the rule.
"""
import re
from typing import Any

from app.nightwatch.keywords import FEATURES, is_known_fact

QUOTED = re.compile(r'"([^"]*)"|“([^”]*)”')

DECISION_WORDS = {
    "APPROVE": r"\bapprov(?:e|es|ed|ing|al)\b",
    "HOLD": r"\b(?:hold|holds|held|holding)\b",
    "DECLINE": r"\bdeclin(?:e|es|ed|ing)\b",
}
REASON_WORDS = {
    "ACCOUNT_TAKEOVER": r"\baccount[\s-]+takeovers?\b",
    "MULE_ACTIVITY": r"\bmule[\s-]+activit(?:y|ies)\b",
    "SOCIAL_ENGINEERING_SCAM": r"\bsocial[\s-]+engineering[\s-]+scams?\b",
    "CARD_TESTING": r"\bcard[\s-]+testing\b",
    "DORMANT_REACTIVATION": r"\bdormant[\s-]+reactivations?\b",
    "NONE": r"\bno[\s-]+fraud[\s-]+reasons?\b",
}
FREEZE_WORDS = r"\bfreez(?:e|es|ing)\b|\bfrozen\b"
STOP_WORDS = r"\bfurther\s+rules?\b"
CONTINUE_WORDS = r"\bkeep\s+checking\b|\bchecking\s+the\s+rest\b"

# numbers that are part of a feature's meaning, so the desk may say them without a rule value
IMPLIED_NUMBERS = {"f.dev_big_60m": {10000}, "f.small_card_10m": {100},
                   "txn.amount_pct_of_monthly_avg": {100, 1}, "txn.hour": {0, 23}}


def strip_quotes(text: str) -> str:
    return QUOTED.sub(" ", text)


def quoted_values(text: str) -> list[str]:
    return [m.group(1) if m.group(1) is not None else m.group(2) for m in QUOTED.finditer(text)]


def _found(patterns: dict[str, str], text: str) -> list[str]:
    return [k for k, p in patterns.items() if re.search(p, text, re.IGNORECASE)]


def outcome_from_text(text: str) -> dict:
    """Returns the outcome parts that the text states unambiguously (any subset of the keys)."""
    t = strip_quotes(text)
    out: dict[str, Any] = {}
    d = _found(DECISION_WORDS, t)
    if len(d) == 1:
        out["decision"] = d[0]
    r = _found(REASON_WORDS, t)
    if len(r) == 1:
        out["reason"] = r[0]
    out["freeze"] = re.search(FREEZE_WORDS, t, re.IGNORECASE) is not None
    stop = re.search(STOP_WORDS, t, re.IGNORECASE) is not None
    cont = re.search(CONTINUE_WORDS, t, re.IGNORECASE) is not None
    if stop != cont:
        out["stop"] = stop
    return out


def apply_outcome(text: str, rule: dict) -> list[str]:
    """Overrides the LLM's outcome with what the text states. Returns a list of the changes."""
    said = outcome_from_text(text)
    then, changes = rule["then"], []
    for k in ("decision", "reason"):
        if k in said and then[k] != said[k]:
            changes.append(f"{k} {then[k]}->{said[k]}")
            then[k] = said[k]
    freeze = said["freeze"] and then["decision"] == "DECLINE"
    if then["freeze"] != freeze:
        changes.append(f"freeze {then['freeze']}->{freeze}")
        then["freeze"] = freeze
    if "stop" in said and rule["stop"] != said["stop"]:
        changes.append(f"stop {rule['stop']}->{said['stop']}")
        rule["stop"] = said["stop"]
    return changes


def _leaves(c: Any):
    if not isinstance(c, dict):
        return
    for k in ("all", "any"):
        if k in c:
            for x in c[k]:
                yield from _leaves(x)
            return
    if "not" in c:
        yield from _leaves(c["not"])
    elif "fact" in c:
        yield c


NUM = re.compile(r"(?<![\w.])-?\d+")


def _nums_in(s: str) -> set[int]:
    return {int(x) for x in NUM.findall(s)}


def number_problems(text: str, rule: dict) -> str | None:
    said = _nums_in(strip_quotes(text))
    values: set[int] = set()   # numeric values the rule compares with
    covered: set[int] = set()  # numbers the rule accounts for (values, windows, enum strings, implied)
    for leaf in _leaves(rule["when"]):
        fact, v = leaf["fact"], leaf.get("value")
        covered |= IMPLIED_NUMBERS.get(fact, set())
        f = FEATURES.get(fact)
        if f is not None and f.window is not None:
            covered.add(f.window)
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, bool):
                continue
            if isinstance(x, int):
                values.add(x)
            elif isinstance(x, str):
                covered |= {abs(n) for n in _nums_in(x.replace("-", " "))}  # "46-59", "60+", "7000"
    covered |= values
    # an undefined concept may carry its own numbers ("in the 50 minutes"): can't attribute those
    has_undefined = any(not is_known_fact(leaf["fact"]) for leaf in _leaves(rule["when"]))
    missing = [] if has_undefined else sorted(n for n in said if n not in covered and abs(n) not in covered)
    unsaid = sorted(n for n in values if n not in said)
    if missing:
        return f"the text says the number(s) {missing} but the rule does not use them"
    if unsaid:
        return f"the rule compares with {unsaid} but the text never says that number"
    return None


def quote_problems(text: str, rule: dict) -> str | None:
    strings: set[str] = set()
    for leaf in _leaves(rule["when"]):
        v = leaf.get("value")
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, str):
                strings.add(x)
    missing = [q for q in quoted_values(text) if q not in strings]
    if missing:
        return f"the quoted value(s) {missing} must appear exactly (same case, spacing, script) as rule values"
    return None
