# Night Watch: explanation video (target 3:40, hard limit 4:00)

**How to use this:** record the voice for one scene at a time, reading the **Bolo** part. Then record the screen for that scene following the **Dekhao** part; OBS mouse-follow zoom (hotkey) goes on the **Zoom** spot. Drop the animation clips (`D:\hackathone\nightwatch-video\*.mp4`) where the script says **CLIP**. VS Code at font size 18+, dark theme, sidebar closed.

Before recording, open these tabs:
1. VS Code: `README.md`, `backend/app/nightwatch/compiler.py`, `checks.py`, `session.py`, `pipeline.py`, `keywords.py`, `engine.py`, `backend/app/main.py`, `backend/requirements.txt`
2. Terminal (PowerShell) in `D:\hackathone\ruet`
3. Browser: Railway dashboard, GitHub repo

---

## Scene 1: Hook (0:00–0:15)
**Dekhao:** CLIP A (`A_hook.mp4`)

**Bolo:**
> Assalamu alaikum, amra Team Skippers. Amader project **Night Watch**: Byte City Bank-er jonno ekta **real-time fraud rule engine API**. Challenge ta holo: rules ashe plain English-e, majh-raate change hoy, events ashe out-of-order, duplicate, ba harie jay, ar protita answer 8 second-er moddhe exact hote hobe.

---

## Scene 2: Architecture and API design (0:15–0:40)
**Dekhao:** CLIP B (`B_architecture.mp4`), then README.md, the "How a request flows" diagram.
**Zoom:** the validate → sequencer → pipeline lines in the diagram.

**Bolo:**
> API design ekdom simple rakhsi, spec onujayi duita endpoint: `GET /health` ar `POST /decide`. Protita request age **validation layer** e jay, jekhane exact error code dei: `MALFORMED_JSON`, `MISSING_FIELD`, `UNKNOWN_SESSION`, ei rokom. Tarpor **sequencer**, jeta events ke abar order e boshay. Tarpor **decision pipeline**, jekhane balance, hold, freeze shob handle hoy. Code **layered architecture** e bhaga: validate, session, pipeline, facts, engine, compiler. Protita module er ekta single responsibility.

---

## Scene 3: The AI part, English to rules (0:40–1:20)
**Dekhao:** CLIP C (`C_ai_compiler.mp4`), then `compiler.py`:
- line **301** `is_hard()` (zoom on the HARD_WORDS regex above it, line 297)
- line **374** `_compile_one()`: scroll to the loop around lines **415–430** (zoom on "`if problem is None: … return rule, True`")
- then `checks.py` line **49** `outcome_from_text()` and line **106** `number_problems()`

**Bolo:**
> Ebar main AI part. Bank-er risk desk rule likhe English-e. Amra **LLM** diye oita ekta exact JSON condition tree te compile kori. Ekhane ekta **hybrid router** banaisi: `is_hard()` dekhe rule ta easy na hard. Easy hole age **Groq** e pathai, karon Groq onek fast. Hard hole Groq ar **Gemini** ekshathe race kore. Kintu LLM bhul korte pare, tai amra LLM ke blindly trust kori na. Protita answer **deterministic checks** pass korte hoy: schema validation, outcome words text theke directly pora, protita number ar "quoted" value match kina, time window thik ache kina. Je answer shob check pass kore, sheta jete. Fail korle correction note diye abar try kore. Ar verified answer **cache** hoy, tai same rule abar ashle LLM call lage na.

---

## Scene 4: Out-of-order, idempotency, concurrency (1:20–1:50)
**Dekhao:** CLIP D (`D_out_of_order.mp4`), then `session.py` line **79** `submit()`.
**Zoom:** lines **84–93** (duplicate → stored answer, `PAYLOAD_MISMATCH`, `STALE_SEQ`), then line **127** `_arm_gap_timer`.

**Bolo:**
> Network messy, tai events ulta-palta ashe. Protita night-er ekta **reorder buffer** ache. Seq 4 jodi 3 er age ashe, 4 wait kore, 3 process hoy, tarpor 4. Kono event harie gele `gap_timeout`, mane 1.5 second wait kore sheta skip kori, ar pore ashle `409 STALE_SEQ`. **Idempotency**: same event duibar ashle hubohu same answer dei, ar payload alada hole `409 PAYLOAD_MISMATCH`. **Concurrency**-te onek night ekshathe chole. Kintu protita night strictly order e process hoy, tai 30 ta request ekshathe ashleo balance kokhono overdraw hoy na.

---

## Scene 5: Bank mechanics, features, rule engine (1:50–2:20)
**Dekhao:** `pipeline.py` line **127** `_money_out()`, then scroll through the **step 2 … step 7** comments (lines 138–180); `keywords.py` line **60** `FEATURES`; `engine.py` line **36** `compare()`.
**Zoom:** each "# step N" comment; then `engine.py` lines **10–11** (`_is_num`: `not isinstance(x, bool)`, so a boolean is never a number) and the `compare()` lines 36–40 (missing → false).

**Bolo:**
> Money event e spec er 7-step pipeline follow kori: frozen account check, balance check, rule engine, hourly analyst **hold capacity**, freeze, ar finally ledger update. Shob amount integer Taka, float ekdom nai. Rule gula je **features** pore, jemon "last 10 minute e koyta payment", shegula keyword table theke **declarative spec** hishebe likhsi. 50 tar moto feature, ekta generic evaluator. Operators **strict**: boolean kokhono number na, missing value hole condition false. Ar onek rule ekshathe match korle **strictest decision** jete: DECLINE, tarpor HOLD, tarpor APPROVE. Reason code ashe shudhu winning decision er rule theke, ekdom organizer er clarification moto. Spec ja bole, exactly tai.

---

## Scene 6: Live demo (2:20–2:55)
**Dekhao:** terminal, run:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
```
then
```powershell
backend\.venv\Scripts\python scripts\replay_night.py backend\tests\data\Night_Watch_Night_0.json --url https://ruet-hackathone-production.up.railway.app --copies 5
```
**Zoom:** each coloured result line; at the end "**0 mismatch(es)**".

**Bolo:**
> Ekhon live deployed service e demo dekhai, Railway te host kora. Health ok. Notun English rule pathalam, ACK ashlo instantly, karon compile background e chole. Payment HOLD holo, kon rule match korse ar facts shoho. Duplicate pathale same answer, alada payload e 409. Bhul amount e 400 `INVALID_FIELD`. Ar official practice night ta 5 ta copy ekshathe chalalam: **zero mismatch**.

---

## Scene 7: Security, testing, software engineering (2:55–3:25)
**Dekhao:** CLIP E (`E_security.mp4`), then terminal:
```powershell
cd backend; .\.venv\Scripts\python -m pytest -q; .\.venv\Scripts\python -m pip_audit -r requirements.txt
```
then `requirements.txt` (pinned versions), `main.py` lines **48–55** (body limit, nested JSON), `pipeline.py` line **77** `process()` (rollback snapshot).
**Zoom:** "23 passed", "No known vulnerabilities found", the `snapshot = (...)` line.

**Bolo:**
> Security niye: dependency gula **pip-audit** diye scan korsi, kono known vulnerability nai, ar version **pin** kora. **Bandit** static scan clean. 1 MB er beshi body ba deeply nested JSON e crash na kore 400 dei. API key shudhu environment variable e, code e na. Container **non-root** user e chole. Customer er memo kokhono LLM e jay na, tai **prompt injection** er risk nai. Ar processing er majhe error hole **rollback** hoy, tai taka kokhono half-move hoy na. Total **23 ta automated test**: Night 0, ledger, gap timeout, burst, protita error code.

---

## Scene 8: Close (3:25–3:40)
**Dekhao:** Railway dashboard (Active, 1 replica), then the GitHub repo page.

**Bolo:**
> Shob mile Night Watch: AI diye English rule bujhe, kintu deterministic code diye verify kore, ar bank er rules exactly apply kore. Nijer theke kono extra rule add kori na, tai honest customer block hoy na, ar rule je fraud dhore sheta thamay. Dhonnobad!

---

## Terms checklist (all are said above)
REST API design · validation & error codes · layered architecture · single responsibility · LLM / AI compiler · hybrid router · hedged requests · deterministic verification · caching · reorder buffer · gap timeout · idempotency · 409 conflict handling · concurrency · ledger / integer money · declarative features · strict operators · live deployment (Railway) · pip-audit · bandit · pinned dependencies · secrets in env · non-root container · input limits · prompt injection · rollback / unit of work · automated tests

## Clip list
The clips are silent, so your voice goes on top. If a scene's voice runs longer than its clip, freeze the clip's last frame; if it runs shorter, speed the clip up to 1.25×. The whole video must stay under 4:00.

| Clip | File | Length | Used in |
|---|---|---|---|
| A | `A_hook.mp4` | ~7 s | Scene 1 |
| B | `B_architecture.mp4` | ~13 s | Scene 2 |
| C | `C_ai_compiler.mp4` | ~16 s | Scene 3 |
| D | `D_out_of_order.mp4` | ~14 s | Scene 4 |
| E | `E_security.mp4` | ~8 s | Scene 7 |
