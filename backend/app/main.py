"""Night Watch: real-time fraud rule engine for Byte City Bank.

GET  /health  -> {"status": "ok"}
POST /decide  -> one event in, one decision out (Problem Statement §5, §7, §8)
"""
import json
import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

load_dotenv()

from app.nightwatch import compiler  # noqa: E402
from app.nightwatch.pipeline import process  # noqa: E402
from app.nightwatch.session import Sequencer  # noqa: E402
from app.nightwatch.validate import validate  # noqa: E402

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("nightwatch")

sequencer = Sequencer(process, compiler.start_compile)
MAX_BODY = 1_000_000  # bytes


@asynccontextmanager
async def lifespan(app: FastAPI):
    compiler.load_seed()
    log.info("Night Watch ready (model=%s, key set=%s)", os.getenv("GEMINI_MODEL", compiler.DEFAULT_MODELS),
             bool(os.getenv("GEMINI_API_KEY")))
    yield


app = FastAPI(title="Night Watch", version="1.0.0", lifespan=lifespan,
              description="Byte City Bank real-time fraud rule engine. See README.")


@app.get("/health", summary="Liveness check", tags=["Night Watch"])
async def health():
    return {"status": "ok"}


# Swagger "Try it out" examples (docs only: the handler still parses the raw body itself for exact 400 codes)
_CUST = {"id": "C-113", "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000,
         "home_geo": "Rajshahi", "account_age_days": 1460, "last_active_days": 1}
_EXAMPLES = {
    "1_session_start": {"summary": "1. SESSION_START with an English rule (run first)", "value": {
        "session_id": "SWAGGER-1", "seq": 1, "type": "SESSION_START",
        "ts": "2026-12-10T22:30:00+06:00", "received_at": "2026-12-10T22:30:00+06:00",
        "config": {"night_start": "2026-12-10T22:30:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
                   "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
                   "accounts": [{"account_id": "A-113", "customer_id": "C-113", "balance": 80000}],
                   "rules": {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [
                       {"id": "R-BIG-NEW", "priority": 10, "enabled": True,
                        "text": "If the amount is 50000 Taka or more and it's a transfer to a payee they have never "
                                "paid before, decline it as an account takeover, freeze the account, and don't check "
                                "any further rules."}]}}}},
    "2_transfer_approve": {"summary": "2. Small transfer -> APPROVE", "value": {
        "session_id": "SWAGGER-1", "seq": 2, "type": "TRANSFER",
        "ts": "2026-12-10T22:40:00+06:00", "received_at": "2026-12-10T22:40:01+06:00", "customer": _CUST,
        "account_id": "A-113", "amount": 1500, "rail": "NPSB", "device_id": "D-ff02", "geo": "Dhaka",
        "counterparty": {"account_id": "X-771", "bank": "Eastern Bank", "name": "Rakib Traders", "first_seen": None},
        "memo": "rent"}},
    "3_transfer_decline_freeze": {"summary": "3. Big transfer to a new payee -> DECLINE + FREEZE", "value": {
        "session_id": "SWAGGER-1", "seq": 3, "type": "TRANSFER",
        "ts": "2026-12-10T22:45:00+06:00", "received_at": "2026-12-10T22:45:02+06:00", "customer": _CUST,
        "account_id": "A-113", "amount": 60000, "rail": "NPSB", "device_id": "D-ff02", "geo": "Dhaka",
        "counterparty": {"account_id": "X-990", "bank": "City Bank", "name": "Quick Cash", "first_seen": None},
        "memo": "invest bonus"}},
    "4_after_freeze": {"summary": "4. Any payment after the freeze -> ACCOUNT_FROZEN", "value": {
        "session_id": "SWAGGER-1", "seq": 4, "type": "TRANSFER",
        "ts": "2026-12-10T22:50:00+06:00", "received_at": "2026-12-10T22:50:00+06:00", "customer": _CUST,
        "account_id": "A-113", "amount": 100, "rail": "NPSB", "device_id": "D-ff02", "geo": "Dhaka",
        "counterparty": {"account_id": "X-771", "bank": "Eastern Bank", "name": "Rakib Traders",
                         "first_seen": "2026-01-01"}}},
    "5_invalid_amount": {"summary": "5. Invalid: negative amount -> 400 INVALID_FIELD", "value": {
        "session_id": "SWAGGER-1", "seq": 5, "type": "TRANSFER",
        "ts": "2026-12-10T22:55:00+06:00", "received_at": "2026-12-10T22:55:00+06:00", "customer": _CUST,
        "account_id": "A-113", "amount": -5, "rail": "NPSB", "device_id": "D-ff02", "geo": "Dhaka",
        "counterparty": {"account_id": "X-771", "bank": "Eastern Bank", "name": "Rakib Traders", "first_seen": None}}},
    "6_unknown_session": {"summary": "6. Invalid: unknown session -> 400 UNKNOWN_SESSION", "value": {
        "session_id": "NO-SUCH-NIGHT", "seq": 2, "type": "SIM_SWAP",
        "ts": "2026-12-10T22:55:00+06:00", "received_at": "2026-12-10T22:55:00+06:00", "customer": _CUST}},
}
DECIDE_DOC = {"requestBody": {"required": True, "content": {"application/json": {
    "schema": {"type": "object", "description": "One event: envelope (session_id, seq, type, ts, received_at) "
                                                "plus the fields of its type (Problem Statement §7)."},
    "examples": _EXAMPLES}}}}


@app.post("/decide", summary="Decide one event", tags=["Night Watch"], openapi_extra=DECIDE_DOC,
          description="Receives one event and returns the decision (APPROVE / HOLD / DECLINE / ACK) or an error "
                      "code (400 / 409). Pick an example below and run them in order. A session_id can only be "
                      "started once, so change `SWAGGER-1` to a new id to run the demo again.")
async def decide(request: Request):
    raw = await request.body()
    if len(raw) > MAX_BODY:  # an event is a few KB; refuse to parse megabytes
        return JSONResponse({"error": "MALFORMED_JSON"}, 400)
    try:
        ev = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError):  # RecursionError: absurdly nested JSON
        return JSONResponse({"error": "MALFORMED_JSON"}, 400)
    if not isinstance(ev, dict):
        return JSONResponse({"error": "MALFORMED_JSON"}, 400)

    code = validate(ev, sequencer.sessions)
    if code:
        return JSONResponse({"error": code}, 400)

    status, body = await sequencer.submit(ev)
    return JSONResponse(body, status)
