# Night Watch: Byte City Bank's real-time fraud rule engine

RUET CSE Fest 2K27, BYTE CITY AI Hackathon, Mission 01.

An HTTP service that receives every banking event of a "night", puts the events back in order, keeps each account's balance, holds and freezes, **reads the risk desk's fraud rules written in plain English**, compiles them into exact rules with an LLM, and returns the one correct decision synchronously.

| Endpoint | Purpose |
|---|---|
| `GET /health` | `{"status":"ok"}` |
| `POST /decide` | one event in, one decision out (`APPROVE` / `HOLD` / `DECLINE` / `ACK`, or a 400/409/422 error) |

## How a request flows
```
POST /decide
  │
  ├─ validate.py ── 400 MALFORMED_JSON / MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE / UNKNOWN_SESSION / UNKNOWN_ACCOUNT
  │                  (an invalid event changes nothing and does not take its seq's turn)
  │
  ├─ session.py  Sequencer (one per night, nights fully isolated)
  │     duplicate seq, same payload  → the stored answer, byte for byte
  │     duplicate seq, other payload → 409 PAYLOAD_MISMATCH
  │     seq already given up          → 409 STALE_SEQ
  │     out of order                  → waits in a reorder buffer; a missing seq is given up after gap_timeout_ms
  │     RULES_UPDATE / SESSION_START  → compilation starts immediately, while the event waits for its turn
  │
  └─ pipeline.py  strictly in seq order:
        1 money in → credit, APPROVE            5 HOLD over this hour's analyst capacity → APPROVE + HOLD_CAPACITY_EXCEEDED
        2 frozen account → DECLINE              6 DECLINE by a freezing rule → FREEZE action, account frozen
        3 not enough funds → DECLINE            7 apply money: debit / reserve / credit INTERNAL receiver, store the answer
        4 rule engine (engine.py + facts.py)
        ANALYST_VERDICT: FRAUD releases a hold, LEGIT captures it; FRAUD on a transfer marks its payee as a fraudster
```

## The AI part: English rules → exact rules (`compiler.py`)
The desk speaks each rule ("*If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before … decline it as an account takeover, freeze the account, and don't check any further rules.*"). The compiler turns it into the rule language:
```json
{"when": {"all": [{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                  {"fact": "counterparty.is_new", "op": "eq", "value": true},
                  {"any": [{"fact": "event.amount", "op": "gte", "value": 50000},
                           {"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]},
 "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true}, "stop": true}
```
- **Gemini** (`gemini-3.5-flash-lite` first) gets one prompt built from the official keyword table (`keywords.py`, the same data the engine computes from), the desk's speaking conventions and worked examples. It runs at temperature 0 with JSON output.
- **Guardrails around the LLM:**
  - Every translation is validated against the language's schema (operators, value types, decisions, reasons). An invalid one is retried with the error as feedback.
  - A deterministic check makes sure every feature's time window is actually said in the text. Same-meaning features that differ only by window are repaired automatically (for example "60 minutes" → `f.senders_to_cp_60m`, not `_30m`).
  - Concepts the keyword table does not define become `undefined.*`, which always evaluates as missing, exactly as the spec requires.
- **Hybrid router:** easy rules try Groq first (fast); hard rules (grouping, negation, lists, quotes) make Groq and Gemini race. Calls are hedged: after 2.5 s without an answer, or on a 429/503, the next model or key starts. The first answer that passes **every** check wins. One that fails a check is used only as a last resort, for that ruleset only, and is never cached for other nights.
- **Never blocks the 8 s limit:** `SESSION_START` and `RULES_UPDATE` are ACKed immediately, because the spec's expected answer is always the ACK (§1.8), and compilation continues in the background (budget 45 s). A money event waits for a still-running compile until 7.2 s after *its own* arrival. If the new rules still aren't ready, or failed, the previous ruleset stays in force. The service never returns 422.
- Verified translations are cached by exact text, and concurrent nights share one in-flight call.

## Facts and features (`facts.py`, `engine.py`)
- **Every keyword is data.** All ~50 features (`f.out_count_10m`, `f.senders_to_cp_60m`, `f.mins_since_sim_swap`, …) are one declarative spec each: kind (count / distinct / sum / max / latest / minutes since), event types, shared key (account, customer, card, device, payee), filter, window, whether the current event counts, and the empty value. One generic evaluator computes them all.
- **Spec semantics are exact:**
  - Windows include both ends.
  - Minutes are rounded down.
  - In distinct counts, values of different types differ.
  - If the current event has no value at the feature's key, the feature is missing.
  - Features see the whole night so far, including events from before a `RULES_UPDATE`.
- **Operators are strict:**
  - A boolean is never a number.
  - Any operator except `is_missing` is false on a missing fact or a type mismatch, including `neq` and `not_in`.
  - `contains_any` applies Unicode NFC normalisation and lower-cases both sides.
- **Rule evaluation:** enabled rules only, in order of priority and then id. A matching rule with `stop` ends evaluation. The response carries every fact that an enabled rule reads.

## Concurrency and correctness
- **Single process, on purpose.** Each night's state lives in memory and is processed strictly in `seq` order by its own sequencer. Many nights run concurrently on one asyncio event loop without sharing anything. A burst of 30 requests on one account can never overdraw it, because the requests are applied one at a time in seq order.
- **Idempotent.** Each answer is stored by seq. A duplicate gets the identical response even after the rules change, and so does a duplicate of a 422.

## Run and test
```powershell
cd backend
python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt pytest pytest-asyncio
copy ..\.env.example .env   # then put GEMINI_API_KEY=key1,key2 in .env
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python ..\scripts\replay_night.py <night.json> --url http://localhost:8000 --copies 5
.\.venv\Scripts\python ..\scripts\compile_check.py
```
- Tests find Night 0 via `NIGHT0_PATH` or `backend/tests/data/`. They cover Night 0 (exact expected responses, plus parallel and duplicate replays), operators, every pipeline step, hold capacity, freezes, verdicts, INTERNAL transfers, window edges, out-of-order delivery with gap timeout, stale and mismatched duplicates, a 30-request burst, all validation codes and the 422 path.
- `compile_check.py` measures the LLM compiler's accuracy and speed on a corpus of rules written in the desk's style.

## Configuration (env)
| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | (required) | One key, or several separated by commas (rotated on quota errors) |
| `GROQ_API_KEY` | optional | Groq key(s) for the hybrid router (fast first attempt / backup) |
| `ROUTER` | `hybrid` | `hybrid`, `gemini` or `groq` |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest` | Model fallback chain |
| `GEMINI_THINKING` | unset | Thinking budget (number) or level (`minimal`/`low`/…) |
| `COMPILE_BACKGROUND_S` | `45` | Background compile budget per ruleset |
| `RULE_WAIT_S` | `7.2` | How long a money event may wait for a running compile |
| `PORT` | `8000` | Port in the Docker image |

Deploy: `docker build -t nightwatch backend && docker run -p 8000:8000 --env-file backend/.env nightwatch`. Run exactly one instance, never serverless or autoscaled.
