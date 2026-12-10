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


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/decide")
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
