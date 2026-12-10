"""Request validation: returns an error code for exactly the 400 cases of Problem Statement §8.4, or None."""
import re
from datetime import date, datetime
from typing import Any

from app.nightwatch.keywords import EVENT_TYPES, MONEY_TYPES

# §7.2: "Timestamps are always sent as YYYY-MM-DDTHH:MM:SS+06:00" (whole seconds, Bangladesh time)
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODES = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}


class Invalid(Exception):
    def __init__(self, code: str):
        self.code = code


def _int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def valid_ts(x: Any) -> bool:
    if not isinstance(x, str) or not TS_RE.match(x):
        return False
    try:
        datetime.fromisoformat(x.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _req(obj: dict, name: str) -> Any:
    if name not in obj or obj[name] is None:
        raise Invalid("MISSING_FIELD")
    return obj[name]


def _str(obj: dict, name: str, allowed: set[str] | None = None) -> str:
    v = _req(obj, name)
    if not isinstance(v, str) or (allowed is not None and v not in allowed):
        raise Invalid("INVALID_FIELD")
    return v


def _obj(obj: dict, name: str) -> dict:
    v = _req(obj, name)
    if not isinstance(v, dict):
        raise Invalid("INVALID_FIELD")
    return v


def _nonneg_int(obj: dict, name: str) -> int:
    v = _req(obj, name)
    if not _int(v) or v < 0:
        raise Invalid("INVALID_FIELD")
    return v


def _amount(ev: dict) -> None:
    v = _req(ev, "amount")
    if not _int(v) or v <= 0:
        raise Invalid("INVALID_FIELD")


def _customer(ev: dict) -> None:
    c = _obj(ev, "customer")
    _str(c, "id")
    _str(c, "segment", SEGMENTS)
    _str(c, "age_band", AGE_BANDS)
    _nonneg_int(c, "account_age_days")
    _nonneg_int(c, "last_active_days")
    _nonneg_int(c, "avg_monthly_out")
    _str(c, "home_geo")


def _memo(ev: dict) -> None:
    if ev.get("memo") is not None and not isinstance(ev["memo"], str):
        raise Invalid("INVALID_FIELD")


def _ruleset(rs: Any) -> None:
    if not isinstance(rs, dict):
        raise Invalid("INVALID_FIELD")
    if "rules" not in rs or "default" not in rs:
        raise Invalid("MISSING_FIELD")
    if not isinstance(rs["rules"], list) or not isinstance(rs["default"], dict):
        raise Invalid("INVALID_FIELD")


def _fields(ev: dict, t: str) -> None:
    if t in ("SESSION_END",):
        return
    if t == "SESSION_START":
        cfg = _obj(ev, "config")
        for k in ("night_start", "night_end"):
            if not valid_ts(_req(cfg, k)):
                raise Invalid("INVALID_FIELD")
        _nonneg_int(cfg, "hold_capacity_per_hour")
        _nonneg_int(cfg, "gap_timeout_ms")
        accounts = _req(cfg, "accounts")
        if not isinstance(accounts, list):
            raise Invalid("INVALID_FIELD")
        for a in accounts:
            if not isinstance(a, dict):
                raise Invalid("INVALID_FIELD")
            _str(a, "account_id")
            _str(a, "customer_id")
            if not _int(_req(a, "balance")):
                raise Invalid("INVALID_FIELD")
        _ruleset(_req(cfg, "rules"))
        return
    if t == "RULES_UPDATE":
        _ruleset(_req(ev, "rules"))
        return
    if t == "ANALYST_VERDICT":
        ref = _req(ev, "ref_seq")
        if not _int(ref) or ref < 1:
            raise Invalid("INVALID_FIELD")
        _str(ev, "verdict", VERDICTS)
        return

    _customer(ev)
    if t in MONEY_TYPES:
        _str(ev, "account_id")
        _amount(ev)
    if t == "BENEFICIARY_ADD":
        b = _obj(ev, "beneficiary")
        for k in ("account_id", "bank", "name"):
            _str(b, k)
    elif t == "BILL_PAY":
        _str(ev, "biller_category")
    elif t == "CARD_TXN":
        _str(ev, "card_id")
        m = _obj(ev, "merchant")
        for k in ("id", "category", "country"):
            _str(m, k)
        _str(ev, "entry_mode", ENTRY_MODES)
    elif t == "DEVICE_CHANGE":
        _str(ev, "old_device_id")
        _str(ev, "new_device_id")
    elif t == "LOGIN":
        _str(ev, "device_id")
        _str(ev, "geo")
        if not isinstance(_req(ev, "success"), bool):
            raise Invalid("INVALID_FIELD")
    elif t == "MFS_CASHOUT":
        _str(ev, "agent_id")
        _str(ev, "geo")
        _memo(ev)
    elif t == "PASSWORD_RESET":
        _str(ev, "device_id")
        _str(ev, "method")
    elif t == "REMITTANCE_IN":
        _str(ev, "source_country")
    elif t == "SALARY_CREDIT":
        _str(ev, "source")
    elif t == "TRANSFER":
        _str(ev, "rail", RAILS)
        _str(ev, "device_id")
        _str(ev, "geo")
        cp = _obj(ev, "counterparty")
        for k in ("account_id", "bank", "name"):
            _str(cp, k)
        if "first_seen" not in cp:
            raise Invalid("MISSING_FIELD")
        fs = cp["first_seen"]
        if fs is not None:
            if not isinstance(fs, str) or not DATE_RE.match(fs):
                raise Invalid("INVALID_FIELD")
            try:
                date.fromisoformat(fs)
            except ValueError:
                raise Invalid("INVALID_FIELD")
        _memo(ev)


def validate(ev: Any, sessions: dict) -> str | None:
    """Returns None when valid, else the §8.4 error code (all are HTTP 400)."""
    try:
        if not isinstance(ev, dict):
            raise Invalid("MALFORMED_JSON")
        sid = _req(ev, "session_id")
        seq = _req(ev, "seq")
        t = _req(ev, "type")
        ts = _req(ev, "ts")
        rcv = _req(ev, "received_at")
        if not isinstance(sid, str) or not _int(seq) or seq < 1 or not isinstance(t, str):
            raise Invalid("INVALID_FIELD")
        if not valid_ts(ts) or not valid_ts(rcv):
            raise Invalid("INVALID_FIELD")
        if t not in EVENT_TYPES:
            raise Invalid("UNKNOWN_TYPE")
        if datetime.fromisoformat(rcv.replace("Z", "+00:00")) < datetime.fromisoformat(ts.replace("Z", "+00:00")):
            raise Invalid("INVALID_FIELD")  # received_at is never earlier than ts
        _fields(ev, t)

        session = sessions.get(sid)
        if t != "SESSION_START":
            if session is None:
                raise Invalid("UNKNOWN_SESSION")
            if t in MONEY_TYPES:
                if ev["account_id"] not in session.accounts:
                    raise Invalid("UNKNOWN_ACCOUNT")
                # §7.4: account_id is "always the account of the event's customer"
                owner = session.owners.get(ev["account_id"])
                if owner is not None and owner != ev["customer"]["id"]:
                    raise Invalid("INVALID_FIELD")
                if t == "TRANSFER" and ev["rail"] == "INTERNAL" \
                        and ev["counterparty"]["account_id"] not in session.accounts:
                    raise Invalid("UNKNOWN_ACCOUNT")
        return None
    except Invalid as e:
        return e.code
