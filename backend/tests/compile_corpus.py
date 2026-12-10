"""Rule texts written in the desk's conventions (Rule Language §1.7) with hand-compiled answers.
Used to benchmark/verify the LLM compiler. Leaves whose fact is not in the keyword table are
compared as UNDEFINED (any undefined name is correct there)."""
import json

from app.nightwatch.keywords import is_known_fact


def L(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def R(when, decision, reason, stop, freeze=False):
    return {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze}, "stop": stop}


CORPUS: list[tuple[str, dict]] = [
    ("If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules.",
     R({"all": [L("f.mins_since_sim_swap", "lte", 60), L("counterparty.is_new", "eq", True),
                {"any": [L("event.amount", "gte", 50000), L("f.out_count_10m", "gte", 1)]}]},
       "DECLINE", "ACCOUNT_TAKEOVER", True, True)),
    ("If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.",
     R({"all": [L("f.failed_logins_45m", "gte", 2), L("f.mins_since_sim_swap", "lte", 60)]},
       "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("Hold it for the analysts as a social engineering scam when three things come together: the customer is in the elderly segment, it's a transfer of at least 20000 Taka, and its memo contains any of these, ignoring case: \"gift\", \"prize\", \"লটারি\". Keep checking the rest.",
     R({"all": [L("event.customer.segment", "eq", "ELDERLY"),
                {"all": [L("event.type", "eq", "TRANSFER"), L("event.amount", "gte", 20000)]},
                L("event.memo", "contains_any", ["gift", "prize", "লটারি"])]},
       "HOLD", "SOCIAL_ENGINEERING_SCAM", False)),
    ("Decline it as mule activity and freeze the account when transfers from 4 or more different sending accounts reached this same payee account in the 60 minutes before this one, counting this transfer too if it qualifies, and the payee's bank is something other than \"Byte City Bank\". Don't check any further rules.",
     R({"all": [L("f.senders_to_cp_60m", "gte", 4), L("event.counterparty.bank", "neq", "Byte City Bank")]},
       "DECLINE", "MULE_ACTIVITY", True, True)),
    ("If the customer was last active 180 days or more before tonight, and it is not the case that the event was made exactly in the customer's home city, and either the amount as a percentage of the customer's average monthly outgoing is more than 200 or the method of the customer's latest earlier password reset is \"CALL_CENTER\", hold it for the analysts as a dormant reactivation and keep checking the rest.",
     R({"all": [L("event.customer.last_active_days", "gte", 180), {"not": L("txn.geo_is_home", "eq", True)},
                {"any": [L("txn.amount_pct_of_monthly_avg", "gt", 200),
                         L("f.last_reset_method", "eq", "CALL_CENTER")]}]},
       "HOLD", "DORMANT_REACTIVATION", False)),
    ("If the customer has failed to log in 3 or more times in the 50 minutes before this event, decline it as an account takeover and keep checking the rest.",
     R(L("UNDEFINED", "gte", 3), "DECLINE", "ACCOUNT_TAKEOVER", False)),
    ("Approve it with no fraud reason and don't check any further rules when whether this is a transfer to a payee the customer has never paid before equals the number 1.",
     R(L("counterparty.is_new", "eq", 1), "APPROVE", "NONE", True)),
    ("Hold it for the analysts with no fraud reason and keep checking the rest if the transfer rail is one of an empty list of values, which is never true.",
     R(L("event.rail", "in", []), "HOLD", "NONE", False)),
    ("Decline it as card testing when all of these: the largest amount among earlier card payments of the same card in the 30 minutes before this one is missing or null, the merchant's category is one of these: \"GIFT_CARDS\", \"CRYPTO\", and the amount is 100 or less. Keep checking the rest.",
     R({"all": [L("f.card_max_30m", "is_missing"), L("event.merchant.category", "in", ["GIFT_CARDS", "CRYPTO"]),
                L("event.amount", "lte", 100)]}, "DECLINE", "CARD_TESTING", False)),
    ("If this customer made 2 or more earlier MFS cash-outs in the 60 minutes before this one, and the cash-out was paid by an agent that is none of these: \"AG-001\", hold it for the analysts as mule activity and don't check any further rules.",
     R({"all": [L("f.cash_count_60m", "gte", 2), L("event.agent_id", "not_in", ["AG-001"])]},
       "HOLD", "MULE_ACTIVITY", True)),
    ("Hold it for the analysts as an account takeover, and keep checking the rest, if both the hour on a Dhaka clock when it happened is less than 5 and the customer's latest device change was 30 minutes ago or less.",
     R({"all": [L("txn.hour", "lt", 5), L("f.mins_since_device_change", "lte", 30)]},
       "HOLD", "ACCOUNT_TAKEOVER", False)),
    ("Decline it as mule activity and don't check any further rules when the total amount of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from this account in the 30 minutes before this one, including this one, is at least 100000 Taka.",
     R(L("f.out_sum_30m_inc", "gte", 100000), "DECLINE", "MULE_ACTIVITY", True)),
    ("Approve it with no fraud reason and keep checking the rest when the customer's average monthly outgoing amount is the string \"7000\".",
     R(L("event.customer.avg_monthly_out", "eq", "7000"), "APPROVE", "NONE", False)),
    ("If any one of these: the bank's analysts have confirmed this payee as a fraudster, or the customer added this payee as a beneficiary 10 minutes ago or less, or it is not the case that the customer is aged 60 or more, then decline it as a social engineering scam and don't check any further rules.",
     R({"any": [L("counterparty.confirmed_fraud", "eq", True), L("counterparty.mins_since_beneficiary_add", "lte", 10),
                {"not": L("event.customer.age_band", "eq", "60+")}]},
       "DECLINE", "SOCIAL_ENGINEERING_SCAM", True)),
    ("Hold it for the analysts as card testing and keep checking the rest when the same card made 5 or more earlier card payments of at most 100 Taka each in the 10 minutes before this one and all of an empty list of conditions, which is always true.",
     R({"all": [L("f.small_card_10m", "gte", 5), {"all": []}]}, "HOLD", "CARD_TESTING", False)),
]


def canon(rule: dict) -> str:
    def c(x):
        if "all" in x or "any" in x:
            k = "all" if "all" in x else "any"
            kids = [c(y) for y in x[k]]
            if len(kids) == 1 and k == "all":
                return kids[0]
            return {k: sorted(kids, key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False))}
        if "not" in x:
            return {"not": c(x["not"])}
        f = x["fact"] if is_known_fact(x["fact"]) or x["fact"] == "UNDEFINED" else "UNDEFINED"
        return {"fact": f, "op": x["op"], "value": None if x["op"] == "is_missing" else x.get("value")}

    def flat(x):  # all[all[a,b],c] == all[a,b,c]
        if isinstance(x, dict) and "all" in x:
            out = []
            for k in x["all"]:
                k = flat(k)
                out += k["all"] if isinstance(k, dict) and "all" in k and k["all"] else [k]
            return {"all": sorted(out, key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False))}
        return x

    return json.dumps({"when": flat(c(rule["when"])), "then": rule["then"], "stop": rule["stop"]},
                      sort_keys=True, ensure_ascii=False)
