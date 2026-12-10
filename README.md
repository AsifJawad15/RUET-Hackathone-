# Night Watch: real-time fraud rule engine API

**Team Skippers** · BYTE CITY AI Hackathon · RUET CSE Fest 2K27 · Mission 01

| | |
|---|---|
| **Live API** | https://ruet-hackathone-production.up.railway.app |
| **Endpoints** | `GET /health` → `{"status":"ok"}` · `POST /decide` → one event in, one decision out |
| **Swagger / OpenAPI** | https://ruet-hackathone-production.up.railway.app/docs |
| **Stack** | Python 3.12 · FastAPI · asyncio · Gemini + Groq LLMs · Docker · Railway |
| **Proof** | Official Night 0 replayed 5× concurrently on the live URL: **0 mismatches** · **23 automated tests** · pip-audit: **0 known vulnerabilities** |

## What it does
Byte City Bank streams every event of a "night" (logins, SIM swaps, transfers, card payments, salary credits and more) to `POST /decide`. Night Watch must:
1. **Put events back in order.** They arrive late, twice, out of order, or never.
2. **Keep the bank's state per night:** balances, holds, freezes, analyst capacity and history.
3. **Understand fraud rules written in plain English.** The rules change mid-night. Each one is compiled into an exact condition tree and evaluated.
4. **Return the single correct answer** (`APPROVE` / `HOLD` / `DECLINE` / `ACK`, or an exact error code) within 8 seconds.

## Architecture
```
POST /decide  (main.py: reads the raw body itself, so every error has the exact spec code)
  │
  ├─ validate.py ─────── 400 MALFORMED_JSON / MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE /
  │                      UNKNOWN_SESSION / UNKNOWN_ACCOUNT  (invalid events change nothing)
  │
  ├─ session.py ──────── Sequencer: one reorder buffer per night (nights fully isolated)
  │                       out of order   → waits; missing seq given up after gap_timeout_ms
  │                       duplicate      → the stored answer, byte for byte (idempotency)
  │                       same seq, new payload → 409 PAYLOAD_MISMATCH · given-up seq → 409 STALE_SEQ
  │
  └─ pipeline.py ─────── Problem Statement §10.2, strictly in seq order, as one unit of work (rollback on error)
        1 money in → credit       4 rule engine (engine.py + facts.py)     7 apply money, store the answer
        2 frozen → DECLINE        5 hold over hourly analyst capacity → APPROVE + HOLD_CAPACITY_EXCEEDED
        3 no funds → DECLINE      6 DECLINE by a freezing rule → FREEZE action
        ANALYST_VERDICT: FRAUD releases a hold, LEGIT captures it, FRAUD marks the payee a confirmed fraudster
```

## The AI part: English rule → exact rule, verified (`compiler.py`, `checks.py`)
> *"If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and either the amount is 50000 Taka or more or the account sent 1 or more outgoing payments in the 10 minutes before this one, decline it as an account takeover, freeze the account, and don't check any further rules."*

```json
{"when": {"all": [{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                  {"fact": "counterparty.is_new", "op": "eq", "value": true},
                  {"any": [{"fact": "event.amount", "op": "gte", "value": 50000},
                           {"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]},
 "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true}, "stop": true}
```
- **The prompt is built from data.** It comes from the official keyword table (`keywords.py`, the same data the engine computes from), the desk's speaking conventions and worked examples. Temperature 0, JSON output.
- **Hybrid router.**
  - `is_hard()` reads the rule text. Easy rules go to **Groq** first, because it's fast. Hard rules (grouping, negation, lists, quoted values) make **Groq and Gemini race**.
  - Calls are **hedged** across model × API key. If one is slow (2.5 s) or rate-limited, the next starts in parallel.
- **The LLM proposes, code verifies.** The first answer that passes **every** deterministic check wins:
  - schema and operator types are validated;
  - decision, reason, freeze and stop are read from the desk's fixed outcome words and **override** the LLM;
  - every number in the text must be used and every number used must be in the text, and every `"quoted"` value must match exactly;
  - feature time windows must match. Same-meaning features that differ only by window are repaired automatically.

  A failed check triggers a retry with a correction note.
- **Verified translations are cached** for every night. Unverified fallbacks are never cached.
- **It never blocks the 8 s limit.** `SESSION_START` / `RULES_UPDATE` are ACKed immediately; the spec says the expected answer is always the ACK. Compilation continues in the background, and a money event waits for it until 7.2 s after its own arrival.

## Rule engine and features (`engine.py`, `facts.py`, `keywords.py`)
- **About 50 history features** (`f.out_count_10m`, `f.senders_to_cp_60m`, `f.mins_since_sim_swap`, …) are **declarative specs**: kind, event types, shared key, filter, window, whether the current event counts. One generic evaluator computes them all. Windows include both ends, minutes are floored, and missing keys read as missing.
- **Only spec fields exist.** A field not listed for an event's type is ignored and reads as missing.
- **Operators are strict.** A boolean is never a number. A missing value or a type mismatch makes the leaf false (even for `neq` / `not_in`). `contains_any` uses Unicode NFC normalisation and lower-casing.
- **Evaluation order:** enabled rules only, by priority then id, and `stop` ends evaluation.
- **Combining matched rules** (as clarified by the organizers):
  - the **strictest decision** wins (DECLINE > HOLD > APPROVE);
  - `reason_codes` come only from the rules with the winning decision;
  - `facts` echo every feature or built-in read by an enabled rule.
- **Money is exact.** Balances are integer Taka with no floats. A hold reserves funds. An approved INTERNAL transfer credits the receiver at once.

## Software engineering
- **Layered and single-responsibility.** HTTP (`main.py`), validation, sequencing, pipeline, facts, engine and compiler are separate modules with docstrings that cite the spec section each one implements.
- **Concurrency without locks across nights.** One asyncio event loop serves many nights at once; each night is processed strictly in order by its own sequencer. A burst of 30 requests on one account can't overdraw it.
- **One instance by design.** State is in memory, so it must not be serverless or multi-replica (`--workers 1`, 1 Railway replica).
- **23 tests** (`backend/tests`):
  - Night 0 (exact expected responses, plus parallel and duplicate replays);
  - operators, every pipeline step, ledger, hold capacity, freeze, verdicts and INTERNAL transfers;
  - window edges, gap timeout, stale and mismatched seqs, a 30-request burst;
  - every validation code, hostile inputs, rollback;
  - unverified translations not being cached, and the reason-code rule.

## Security
- `pip-audit`: no known vulnerabilities; **dependencies are pinned**. `bandit` static scan: only intentional low-severity notes.
- API keys live only in environment variables (`.env` is gitignored). Keys travel in headers, never in URLs or logs.
- Docker runs as a **non-root** user. Bodies over 1 MB and absurdly nested JSON get `400`, not a crash.
- **Customer memos are never sent to the LLM**, so they can't be used for prompt injection. LLM output is only ever data and must pass the schema plus the checks.
- A per-event **unit of work** rolls money back if processing fails, so no half-moved Taka. Errors never leak stack traces.

## Project layout
```
backend/app/main.py                 FastAPI app: /health, /decide (+ Swagger examples)
backend/app/nightwatch/
  validate.py   session.py   pipeline.py   engine.py   facts.py   keywords.py   compiler.py   checks.py
  seed_rules.json                   Night 0 rules compiled by hand (tests run offline)
backend/tests/                      pytest suite + replay harness + Night 0 fixture (tests/data)
backend/Dockerfile                  single-worker, non-root image
scripts/replay_night.py             replay a night against any URL (--copies N runs nights concurrently)
scripts/demo.ps1                    live demo used in the video
scripts/compile_check.py            LLM compiler accuracy/latency benchmark
scripts/check_deploy.sh, check_reasons.py   quick live checks
scripts/dev/                        one-off diagnostics (model lists, latency, key type)
VIDEO.md                            explanation video script
```

## Run it
```powershell
cd backend
python -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
copy ..\.env.example .env           # then add your GEMINI_API_KEY / GROQ_API_KEY
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python ..\scripts\replay_night.py tests\data\Night_Watch_Night_0.json --url http://localhost:8000 --copies 5
```
Docker: `docker build -t nightwatch backend` then `docker run -p 8000:8000 --env-file backend/.env nightwatch`.

## Configuration
| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | required | One key or several, comma-separated (rotated on quota errors) |
| `GROQ_API_KEY` | optional | Groq key(s) for the hybrid router |
| `ROUTER` | `hybrid` | `hybrid`, `gemini` or `groq` |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest` | Gemini fallback chain |
| `GROQ_MODEL` | `openai/gpt-oss-120b,qwen/qwen3.8-27b` | Groq models |
| `RULE_WAIT_S` | `7.2` | How long a money event may wait for a running compile |
| `COMPILE_BACKGROUND_S` | `45` | Background compile budget per ruleset |
| `PORT` | `8000` | Port inside the Docker image |
