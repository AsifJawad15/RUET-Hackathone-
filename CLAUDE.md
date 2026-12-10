# Night Watch: team context (read first)

RUET CSE Fest 2K27, BYTE CITY AI Hackathon, Mission 01 "Night Watch". Build window 6:00–10:00 PM BST, 10 Dec 2026.
The problem PDFs are NOT in this repo. Ask a teammate for `Night_Watch_Problem_Statement.pdf`, `Night_Watch_Rule_Language.pdf` and `Night_Watch_Night_0.json`. Locally they're in `D:\hackathone\BYTECITY_AIHackathon_RUET_CSEFEST_2K27\problem_set\`, and `backend/tests/conftest.py` expects them there (`NIGHT0` path).

## Task in one paragraph
An HTTP API with `GET /health` → `{"status":"ok"}` and `POST /decide` (one banking event in, one JSON decision out). An automated grader streams many "nights" (one `session_id` each, several concurrently) with out-of-order, duplicated, lost and late events. Each response is graded field by field: status, decision, reason_codes, matched_rules, actions, balance_after, and every value in facts. Fraud rules arrive as **plain English** and are compiled with an LLM (Gemini) into a JSON condition language over a fixed keyword table. Each request has an 8 s timeout. After 10 PM the service must stay up and unchanged for 48 h.

## Status (as of ~7:55 PM; live URL https://ruet-hackathone-production.up.railway.app)
DONE and tested (`cd backend; .venv\Scripts\python -m pytest -q` → 23 passed):
- `app/main.py`: FastAPI. Parses the raw body itself (no FastAPI 422s).
- `app/nightwatch/validate.py`: all 400 codes (MALFORMED_JSON, MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE, UNKNOWN_SESSION, UNKNOWN_ACCOUNT).
- `app/nightwatch/session.py`: per-night state plus the Sequencer:
  - reorder buffer; a missing seq is given up after `gap_timeout_ms`, measured from when a later event arrived;
  - duplicate → stored answer; different payload → 409 PAYLOAD_MISMATCH (`received_at` ignored); seq already given up → 409 STALE_SEQ.
- `app/nightwatch/pipeline.py`: §10.2 steps 1–7, hold capacity per Dhaka hour, FREEZE, ANALYST_VERDICT (release/capture/INTERNAL credit/confirmed_fraud payee), 422 COMPILATION_FAILED semantics.
- `app/nightwatch/keywords.py`: the whole keyword table as data (features are declarative specs).
- `app/nightwatch/facts.py`: generic feature evaluator.
- `app/nightwatch/engine.py`: strict operators (a bool is not a number; type mismatch or missing → false, also for neq/not_in; contains_any uses NFC + lowercase).
- `app/nightwatch/compiler.py`: Gemini REST:
  - each rule compiled in its own parallel call; cached by text; concurrent nights share in-flight calls; 6.8 s budget;
  - fallback chain over models × keys on 429/503;
  - schema validation with retry; deterministic window `repair()` and `sanity()` check.
- `app/nightwatch/seed_rules.json`: Night 0 rules compiled by hand (lets tests run offline; `NW_NO_SEED=1` disables it).
- Verified live: `scripts/replay_night.py` on Night 0, 5 copies at once against local uvicorn with real Gemini → 0 mismatches, compile ≈2 s.

## Audit response (audit report reviewed ~8:05 PM)
Fixed:
- NW-04: event fields not listed for the event's type, or not in the keyword table, read as missing (`keywords.TYPE_FIELDS`, `facts.field`).
- NW-05: timestamps must be exactly `+06:00`.
- NW-06: account/customer owner mismatch → 400 INVALID_FIELD.
- NW-07: a per-event unit of work rolls the money state back on an exception.
- NW-03: unverified translations are never cached; thresholds must be integers.
- NW-09: portable Night 0 fixture (`tests/data`, `NIGHT0_PATH`); deps pinned.

Rejected on purpose:
- NW-01/NW-10: spec §1.8 says the expected answer is always the ACK, so a 422 only loses that event's checks.
- NW-02: the early-ACK trade-off.
- NW-08: no durable store, by design for the competition.

## Decisions and assumptions (don't silently change them)
- **SESSION_START / RULES_UPDATE are ACKed immediately; rules compile in the background** (the expected answer is always the ACK, §1.8). A money-out event waits for a still-running compile until 7.2 s after *its own* arrival (`RULE_WAIT_S`). If the newest ruleset is still compiling at that point, or failed, the newest *older* compiled ruleset is used (`pipeline.resolve_rules`, `Session.rules_queue`). The service never returns 422.
- **LLM output is checked deterministically** (`app/nightwatch/checks.py`):
  - decision, reason, freeze and stop are read from the fixed outcome words and override Gemini;
  - every number said must be used, and every number used must be said;
  - every "quoted" value must appear verbatim;
  - the `repair()` window fix.
  Failed checks trigger one retry with a correction note.
- **Hybrid LLM router** (`compiler._compile_one`): `is_hard(text)` routes easy rules to Groq first and races Groq and Gemini on hard ones. Calls are hedged. The first answer that passes ALL checks wins; one that fails a check is only a fallback and the next request gets a correction note. Groq key: `GROQ_API_KEY` (a `gsk_` key under `XAI_API_KEY` also works). Groq's free tier is 8k tokens/min (≈1–2 rules/min with our ~4.4k-token prompt), so it's mostly an emergency backup. `ROUTER=gemini|groq|hybrid` (default hybrid). Benchmark: hybrid scored 15/15 on the corpus.
- **Security:** pip-audit found no known vulnerabilities; bandit found 2 low-severity notes (intentional). Bodies over 1 MB and deeply nested JSON get 400 MALFORMED_JSON.
- **Gemini calls are hedged:** after 2.5 s without an answer, or on 429/503, the next (model, key) starts in parallel, at most 3 in flight; the first good answer wins. Gemini was badly degraded at ~7:20 PM (6–27 s latencies, many 503s). More keys help.
- **Single process, in-memory state, `--workers 1`.** No DB, no replicas, no serverless (Vercel won't work: state would split across instances). No rate limiting (the grader bursts).
- **Combining matched rules (confirmed by the organizer):** decision = strictest (DECLINE > HOLD > APPROVE); reason_codes = reasons of the matched rules **whose decision is the winning one**, in evaluation order, de-duplicated (NONE dropped when other codes are present); freeze only if final = DECLINE and a matched DECLINE rule has freeze. Duplicates may differ only in `received_at`, which we already ignore.
- Money-in and steps 2/3 (frozen / insufficient funds) return `facts: {}`. Non-money events return the plain ACK.
- `received_at < ts` → 400 INVALID_FIELD. Timestamps must be `YYYY-MM-DDTHH:MM:SS±HH:MM`.
- Gemini: `gemini-2.5-flash` is unavailable to new keys. `gemini-3.5-flash` is too slow (~9.7 s). The default chain is `gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest`: 14/15 on the corpus at ~2 s per ruleset.

## Secrets
`backend/.env` (gitignored) holds `GEMINI_API_KEY=key1,key2,...` (comma-separated, rotated on quota errors). Never commit it or paste keys in chat. `.env.example` shows the format.

## TODO (in order)
1. **Deploy** one always-on instance with HTTPS (Railway, VPS + Caddy, or GOTMYHOST/Poridhi). Use `backend/Dockerfile` (respects `$PORT`). Set `GEMINI_API_KEY` in the host's env. Avoid hosts that sleep when idle.
2. Run `backend\.venv\Scripts\python scripts\replay_night.py <Night_0.json> --url https://<host> --copies 5` → must print 0 mismatches.
3. Add more Gemini keys (different Google accounts = separate quota).
4. Optional hardening:
   - re-run `python ../scripts/compile_check.py` from `backend/`;
   - add more phrasings to `backend/tests/compile_corpus.py`, especially outcome-first sentences, "none of", "is missing or null", typed values ("the number 1", "the string \"7000\""), and enum plain words;
   - tune the prompt in `compiler.py` `SYSTEM_PROMPT`.
5. Record the explanation video (script in VIDEO.md). Before 10:00 PM submit the base URL + repo + video. Make the repo public by 10:05 PM. **No commits or redeploys after 10 PM.**

## Commands
```powershell
cd backend
python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt pytest pytest-asyncio
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
.\.venv\Scripts\python ..\scripts\replay_night.py <night.json> --url http://localhost:8000 --copies 5
.\.venv\Scripts\python ..\scripts\compile_check.py          # LLM accuracy/latency benchmark
```
