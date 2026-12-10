"""The keyword table (Rule Language §2) as data.

Shared by: facts.py (computing values), compiler.py (the LLM prompt) and the compiled-rule validator.
"""
from dataclasses import dataclass, field
from typing import Callable

OUT_TYPES = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")  # money-out events
IN_TYPES = ("SALARY_CREDIT", "REMITTANCE_IN")                     # money-in events
MONEY_TYPES = OUT_TYPES + IN_TYPES
EVENT_TYPES = (
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN", "MFS_CASHOUT",
    "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT", "SESSION_END", "SESSION_START",
    "SIM_SWAP", "TRANSFER",
)
DECISIONS = ("APPROVE", "HOLD", "DECLINE")
FRAUD_REASONS = ("ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
                 "DORMANT_REACTIVATION", "NONE")
OPERATORS = ("eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing")


@dataclass(frozen=True)
class Feature:
    """One f.* keyword. kind: count | distinct | sum | max | latest | mins_since."""
    kind: str
    types: tuple[str, ...]
    key: str                      # dotted path shared with the current event (account_id, customer.id, ...)
    window: int | None = None     # minutes; None = whole night so far
    include_current: bool = False
    value: str | None = None      # field read for distinct/sum/max/latest
    where: Callable[[dict], bool] | None = field(default=None, compare=False)
    doc: str = ""


def _failed(e: dict) -> bool:
    return e.get("success") is False


def _succeeded(e: dict) -> bool:
    return e.get("success") is True


def _big(e: dict) -> bool:
    a = e.get("amount")
    return isinstance(a, int) and not isinstance(a, bool) and a >= 10000


def _small(e: dict) -> bool:
    a = e.get("amount")
    return isinstance(a, int) and not isinstance(a, bool) and a <= 100


def _new_payee(e: dict) -> bool:
    cp = e.get("counterparty")
    return not isinstance(cp, dict) or cp.get("first_seen") is None


OUT4 = "transfers, MFS cash-outs, card payments or bill payments"

FEATURES: dict[str, Feature] = {
    "f.agents_90m": Feature("distinct", ("MFS_CASHOUT",), "account_id", 90, True, "agent_id",
                            doc="number of different MFS agents among MFS cash-outs of the same account in the 90 minutes before this event; current counts if it qualifies; 0 if none"),
    "f.bills_20m": Feature("count", ("BILL_PAY",), "account_id", 20,
                           doc="number of earlier bill payments of the same account in the 20 minutes before; 0 if none"),
    "f.card_30m": Feature("count", ("CARD_TXN",), "card_id", 30,
                          doc="number of earlier card payments of the same card in the 30 minutes before; 0 if none"),
    "f.card_cnt_5m": Feature("count", ("CARD_TXN",), "card_id", 5,
                             doc="number of earlier card payments of the same card in the 5 minutes before; 0 if none"),
    "f.card_count_10m": Feature("count", ("CARD_TXN",), "card_id", 10,
                                doc="number of earlier card payments of the same card in the 10 minutes before; 0 if none"),
    "f.card_max_120m": Feature("max", ("CARD_TXN",), "card_id", 120, True, "amount",
                               doc="largest amount among card payments of the same card in the 120 minutes before; current counts if it qualifies; missing if none"),
    "f.card_max_30m": Feature("max", ("CARD_TXN",), "card_id", 30, False, "amount",
                              doc="largest amount among earlier card payments of the same card in the 30 minutes before; current does not count; missing if none"),
    "f.card_txn_15m": Feature("count", ("CARD_TXN",), "card_id", 15,
                              doc="number of earlier card payments of the same card in the 15 minutes before; 0 if none"),
    "f.cash_count_60m": Feature("count", ("MFS_CASHOUT",), "customer.id", 60,
                                doc="number of earlier MFS cash-outs of the same customer in the 60 minutes before; 0 if none"),
    "f.cash_max_45m": Feature("max", ("MFS_CASHOUT",), "account_id", 45, False, "amount",
                              doc="largest amount among earlier MFS cash-outs of the same account in the 45 minutes before; missing if none"),
    "f.cashouts_10m": Feature("count", ("MFS_CASHOUT",), "account_id", 10,
                              doc="number of earlier MFS cash-outs of the same account in the 10 minutes before; 0 if none"),
    "f.cp_senders_30m": Feature("distinct", ("TRANSFER",), "counterparty.account_id", 30, True, "account_id",
                                doc="number of different sending accounts among transfers to the same payee account in the 30 minutes before; current counts if it qualifies; 0 if none"),
    "f.cust_amt_60m": Feature("sum", ("TRANSFER", "LOGIN"), "customer.id", 60, False, "amount",
                              doc="sum of amount over earlier transfers or logins of the same customer in the 60 minutes before; 0 if none"),
    "f.dev_big_60m": Feature("count", ("TRANSFER", "MFS_CASHOUT"), "device_id", 60, where=_big,
                             doc="number of earlier transfers or MFS cash-outs from the same device with amount at least 10000 in the 60 minutes before; 0 if none"),
    "f.dev_fail_30m": Feature("count", ("LOGIN",), "device_id", 30, where=_failed,
                              doc="number of earlier failed logins on the same device in the 30 minutes before; 0 if none"),
    "f.dev_people_60m": Feature("distinct", ("LOGIN", "TRANSFER"), "device_id", 60, False, "customer.id",
                                doc="number of different customers among earlier logins or transfers on the same device in the 60 minutes before; 0 if none"),
    "f.devices_60m": Feature("distinct", ("LOGIN",), "customer.id", 60, False, "device_id",
                             doc="number of different devices among earlier logins of the same customer in the 60 minutes before; 0 if none"),
    "f.failed_25m": Feature("count", ("LOGIN",), "customer.id", 25, where=_failed,
                            doc="number of earlier failed logins of the same customer in the 25 minutes before; 0 if none"),
    "f.last_memo": Feature("latest", ("TRANSFER",), "account_id", value="memo",
                           doc="memo of the latest earlier transfer of the same account; missing if none or it has no memo"),
    "f.last_out_memo": Feature("latest", ("TRANSFER", "MFS_CASHOUT"), "account_id", value="memo",
                               doc="memo of the latest earlier transfer or MFS cash-out of the same account; missing if none or no memo"),
    "f.last_reset_method": Feature("latest", ("PASSWORD_RESET",), "customer.id", value="method",
                                   doc="method of the latest earlier password reset of the same customer; missing if none"),
    "f.mins_since_device_change": Feature("mins_since", ("DEVICE_CHANGE",), "customer.id",
                                          doc="whole minutes since the latest earlier device change of the same customer; missing if none"),
    "f.mins_since_fail": Feature("mins_since", ("LOGIN",), "customer.id", where=_failed,
                                 doc="whole minutes since the latest earlier failed login of the same customer; missing if none"),
    "f.mins_since_login": Feature("mins_since", ("LOGIN",), "customer.id", where=_succeeded,
                                  doc="whole minutes since the latest earlier successful login of the same customer; missing if none"),
    "f.mins_since_out": Feature("mins_since", OUT_TYPES, "account_id",
                                doc=f"whole minutes since the latest earlier outgoing payment ({OUT4}) of the same account; missing if none"),
    "f.mins_since_reset": Feature("mins_since", ("PASSWORD_RESET",), "customer.id",
                                  doc="whole minutes since the latest earlier password reset of the same customer; missing if none"),
    "f.mins_since_sim_swap": Feature("mins_since", ("SIM_SWAP",), "customer.id",
                                     doc="whole minutes since the latest earlier SIM swap of the same customer; missing if none"),
    "f.new_device": Feature("latest", ("DEVICE_CHANGE",), "customer.id", value="new_device_id",
                            doc="new_device_id of the latest earlier device change of the same customer; missing if none"),
    "f.out_cnt_60m": Feature("count", OUT_TYPES, "account_id", 60,
                             doc=f"number of earlier outgoing payments ({OUT4}) of the same account in the 60 minutes before; 0 if none"),
    "f.out_new_sum_90m": Feature("sum", ("TRANSFER",), "account_id", 90, False, "amount", where=_new_payee,
                                 doc="sum of amount over earlier transfers of the same account to never-before-paid payees (first_seen missing or null) in the 90 minutes before; 0 if none"),
    "f.out_sum_30m_inc": Feature("sum", OUT_TYPES, "account_id", 30, True, "amount",
                                 doc=f"sum of amount over outgoing payments ({OUT4}) of the same account in the 30 minutes before, INCLUDING the current event; 0 if none"),
    "f.payers_60m": Feature("distinct", ("TRANSFER",), "counterparty.account_id", 60, False, "account_id",
                            doc="number of different sending accounts among earlier transfers to the same payee account in the 60 minutes before; current does not count; 0 if none"),
    "f.senders_15m": Feature("distinct", ("TRANSFER",), "counterparty.account_id", 15, True, "account_id",
                             doc="number of different sending accounts among transfers to the same payee account in the 15 minutes before; current counts if it qualifies; 0 if none"),
    "f.senders_to_cp_60m": Feature("distinct", ("TRANSFER",), "counterparty.account_id", 60, True, "account_id",
                                   doc="number of different sending accounts among transfers to the same payee account in the 60 minutes before; current counts if it qualifies; 0 if none"),
    "f.small_card_10m": Feature("count", ("CARD_TXN",), "card_id", 10, where=_small,
                                doc="number of earlier card payments of the same card with amount at most 100 in the 10 minutes before; 0 if none"),
    "f.tr_max_60m": Feature("max", ("TRANSFER",), "account_id", 60, False, "amount",
                            doc="largest amount among earlier transfers of the same account in the 60 minutes before; missing if none"),
}

# Families with a window parameter {N}: only the listed windows exist
for n in (20, 30, 45, 60):
    FEATURES[f"f.failed_logins_{n}m"] = Feature(
        "count", ("LOGIN",), "customer.id", n, where=_failed,
        doc=f"number of earlier failed logins of the same customer in the {n} minutes before; 0 if none")
for n in (10, 15, 20, 25, 30):
    FEATURES[f"f.out_count_{n}m"] = Feature(
        "count", OUT_TYPES, "account_id", n,
        doc=f"number of earlier outgoing payments ({OUT4}) of the same account in the {n} minutes before; 0 if none")
for n in (15, 30, 60, 90):
    FEATURES[f"f.out_sum_{n}m"] = Feature(
        "sum", OUT_TYPES, "account_id", n, False, "amount",
        doc=f"sum of amount over earlier outgoing payments ({OUT4}) of the same account in the {n} minutes before; current does not count; 0 if none")

BUILTINS: dict[str, str] = {
    "account.balance": "what the customer could still spend from the account just before this event (available balance)",
    "txn.hour": "hour (0-23) on a Dhaka clock when the event happened",
    "txn.geo_is_home": "whether the event's geo is exactly the customer's home_geo (boolean)",
    "txn.amount_pct_of_monthly_avg": "floor(amount * 100 / max(1, avg_monthly_out)): the amount as a percentage of the customer's average monthly outgoing",
    "counterparty.is_new": "whether this is a transfer to a payee this customer has never paid before (first_seen is null)",
    "counterparty.first_seen_days": "how many days ago (Dhaka calendar) the customer first paid this payee; missing if never",
    "counterparty.confirmed_fraud": "whether the bank's analysts have confirmed this payee as a fraudster (FRAUD verdict on an earlier transfer to it)",
    "counterparty.mins_since_beneficiary_add": "whole minutes since this customer last added this payee as a beneficiary; missing if never",
}

EVENT_FIELDS: dict[str, str] = {
    "event.type": "the event type", "event.amount": "amount in whole Taka",
    "event.account_id": "the customer's own account", "event.customer.id": "the customer",
    "event.customer.segment": "STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY or GENERAL",
    "event.customer.age_band": "18-25, 26-35, 36-45, 46-59 or 60+",
    "event.customer.account_age_days": "days since the account was opened",
    "event.customer.last_active_days": "days since the customer was last active before tonight",
    "event.customer.avg_monthly_out": "the customer's average monthly outgoing amount",
    "event.customer.home_geo": "the customer's usual city or district",
    "event.geo": "where this event was made", "event.device_id": "the device used",
    "event.rail": "NPSB, BEFTN, RTGS or INTERNAL", "event.memo": "free text the customer wrote",
    "event.counterparty.account_id": "the payee's account", "event.counterparty.bank": "the payee's bank",
    "event.counterparty.name": "the payee's name",
    "event.counterparty.first_seen": "date this customer first paid this payee, or null if never",
    "event.agent_id": "the MFS agent", "event.card_id": "the card used", "event.merchant.id": "the merchant",
    "event.merchant.category": "what the merchant sells, e.g. GROCERY",
    "event.merchant.country": "the merchant's country, e.g. BD", "event.entry_mode": "ONLINE or POS",
    "event.biller_category": "kind of bill, e.g. ELECTRICITY", "event.source": "who paid the salary",
    "event.source_country": "where the remittance came from", "event.success": "whether the login worked",
    "event.old_device_id": "device before the change", "event.new_device_id": "device after the change",
    "event.method": "how the password was reset, e.g. SMS_OTP or CALL_CENTER",
    "event.beneficiary.account_id": "the account saved as payee", "event.beneficiary.bank": "saved payee's bank",
    "event.beneficiary.name": "saved payee's name", "event.ref_seq": "seq the verdict is about",
    "event.verdict": "FRAUD or LEGIT",
}


# Problem Statement §7.3: the fields each event type carries besides the envelope. Anything else that appears
# on an event is ignored (§7.2), so rules and features must read it as missing.
TYPE_FIELDS: dict[str, frozenset[str]] = {k: frozenset(v) for k, v in {
    "ANALYST_VERDICT": ("ref_seq", "verdict"),
    "BENEFICIARY_ADD": ("customer", "beneficiary"),
    "BILL_PAY": ("customer", "account_id", "amount", "biller_category"),
    "CARD_TXN": ("customer", "account_id", "amount", "card_id", "merchant", "entry_mode"),
    "DEVICE_CHANGE": ("customer", "old_device_id", "new_device_id"),
    "LOGIN": ("customer", "device_id", "geo", "success"),
    "MFS_CASHOUT": ("customer", "account_id", "amount", "agent_id", "geo", "memo"),
    "PASSWORD_RESET": ("customer", "device_id", "method"),
    "REMITTANCE_IN": ("customer", "account_id", "amount", "source_country"),
    "RULES_UPDATE": ("rules",),
    "SALARY_CREDIT": ("customer", "account_id", "amount", "source"),
    "SESSION_END": (),
    "SESSION_START": ("config",),
    "SIM_SWAP": ("customer",),
    "TRANSFER": ("customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty", "memo"),
}.items()}
ENVELOPE = frozenset({"session_id", "seq", "type", "ts", "received_at"})


def field_applies(event_type: str | None, path: str) -> bool:
    """Whether a dotted field path (without 'event.') is part of this event type's schema."""
    top = path.split(".", 1)[0]
    return top in ENVELOPE or top in TYPE_FIELDS.get(event_type or "", ())


def is_known_fact(name: str) -> bool:
    return name in FEATURES or name in BUILTINS or name.startswith("event.")
