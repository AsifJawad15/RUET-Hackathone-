# Explanation video script (≈3 min)

**0:00 Hook (one line).** "Tonight a fraud crew hits Byte City Bank. The rules change mid-night, in plain English, and the network delivers events late, twice or out of order. Night Watch has to give the single correct answer to every event, within 8 seconds."

**0:15 Live demo** (terminal plus browser):
1. Open `https://ruet-hackathone-production.up.railway.app/health`. It shows `{"status":"ok"}`.
2. Run `python scripts/replay_night.py Night_Watch_Night_0.json --url <live> --copies 5`. Five nights run at once with an out-of-order wave and duplicates. Point at **0 mismatches**.
3. Show the seq 6 answer: `HOLD`, `ACCOUNT_TAKEOVER`, `R-ATO-03`. Its facts read `f.mins_since_sim_swap=15` and `f.failed_logins_45m=2`, and one of those two failed logins arrived *after* the SIM swap even though it happened before it.

**1:00 The AI part** (README "English rules → exact rules"):
- The English rule goes to a **router**. Easy rules go to Groq first because it's fast. Hard rules make Groq and Gemini race.
- The answer must pass **deterministic checks** before it can win:
  - the strict schema;
  - outcome words read straight from the text (decision, reason, freeze, stop);
  - every number and every "quoted" value accounted for;
  - the feature-window repair.
- Results are cached, and rule events are ACKed immediately while compiling runs in the background. A slow LLM can never break the 8-second limit.

**1:45 The engine** (README diagram):
- **Validation:** exact 400 codes.
- **Sequencer:** reorder buffer, gap timeout, idempotent duplicates, 409s.
- **Pipeline:** money in, frozen, funds, rules, hold capacity, freeze, apply.
- **Features:** ~50 keyword features as declarative specs with exact windows.
- **Operators:** strict semantics (booleans aren't numbers; missing is false).

**2:30 Proof and safety:**
- 18 automated tests: Night 0, ledger, verdicts, INTERNAL transfers, gap timeout, a 30-request burst, every error code, hostile inputs.
- pip-audit found no known vulnerabilities; bandit found nothing of concern.
- Keys only in environment variables; non-root container; one in-memory instance by design.

**2:50 Close.** "Night Watch applies the desk's rules exactly. No extra checks of our own, so honest customers aren't blocked and every fraud the rules catch is stopped."
