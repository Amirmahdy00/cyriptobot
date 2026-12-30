# Stage 0.3 Context Pack — Offline Test Harness and Kill Switch

**Role:** `@QA-Auditor` (Owner & Builder for Stage 0.3)
**Lead:** `@Architect-PM`
**Status:** READY FOR BUILD
**Prerequisites:** Stage `0.2` (`[x]`, backed up to `D:\crypto_backups\stage_0_2\`)
**Mode:** TEST only (`LIVE` strictly disabled; PAPER databases read-only hash check only)

---

## 1. Non-Negotiable Global Invariants (Master Plan Section 2)

1. **No live trading.** No order placement, withdrawal, or private exchange endpoints. No exchange credential fields. `LIVE` is rejected at configuration load.
2. **Windows CMD only**, Python 3.13.1, venv at `D:\crypto_ai_bot\venv\Scripts\python.exe`. No Bash or PowerShell.
3. **No new dependency** without Owner approval. Prefer the standard library and pinned packages.
4. **Migrations are non-destructive.** No dropping, rebuilding, or deleting of tables, columns, or rows. Back up before migrating.
5. **TEST never touches PAPER** databases, reports, caches, locks, or ports.
6. **Tests use zero tokens and zero network.**
7. **Money math is deterministic.** An LLM may propose action, symbol, confidence, and reasons. It never sets size, price, stop, target, or fees.
8. **Exits never depend on the LLM, news, proxy, or memory.**
9. **Indicators and signals use closed candles only.**
10. **UTC everywhere** in storage and logic. Local time is display only.
11. **Every state change is atomic and idempotent.**
12. **Fail closed for entries, keep managing exits.** Doubtful data means no new position.
13. **Secrets** never appear in logs, reports, fixtures, prompts, or backups shared outside the machine. **NEVER read or modify `.env` or `D:\crypto_proxies\config.json` or any `bot_data.db`.**
14. **Stage discipline:** change ONLY the listed files. Keep earlier tests passing (`test_stage_0_2.py`). Do NOT modify any production file in `0.3`.
15. **Every record is versioned** (strategy, prompt, risk, execution, snapshot, memory schema, model ID).

### Target Layout (Section 2.2)
- `D:\crypto_shared\crypto_core\` (Phase `0.5` — do NOT touch in `0.3`)
- `D:\crypto_shared\tests\` and `D:\crypto_shared\tests\fixtures\` (Stage `0.3` write scope)
- `D:\crypto_ai_bot\` and `D:\crypto_intraday_bot\` (**READ-ONLY** in Stage `0.3`)
- `D:\crypto_tests\temp_db\` and `D:\crypto_tests\reports\` (disposable runtime test output only)

### Canonical Money Rules (Section 2.3 — Reference for Later Stages)
- **Buy fill** = reference price × (1 + entry slippage).
- **Sell fill** = reference price × (1 − slippage for that exit type: normal or stop-loss).
- **Allocation** is total cash leaving the wallet. Entry fee = allocation × buy fee rate. Quantity = (allocation − fee) ÷ buy fill.
- **Net proceeds** = quantity × sell fill × (1 − sell fee rate).
- **Net PnL** = net proceeds − allocation. **PnL %** = net PnL ÷ allocation.
- **Stop loss fraction (L)** = (allocation − net proceeds at the stop) ÷ allocation, including stop slippage.
- **Planned risk** = allocation × L. **R multiple** = net PnL ÷ planned risk.
- **Equity** = cash + liquidation value of open positions (after exit slippage and fee) at the latest valid closed price.
- Keep full price precision internally. Round cash to 4 decimals and allocation down to cents.
- *(Note: characterization tests in `0.3` record CURRENT production behavior, which differs from Section 2.3 until Stages `2.1`/`2.2`.)*

### Test Convention (Section 2.4)
```cmd
D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests
```

---

## 2. Approved Owner Decisions (D1–D6)

| ID | Decision | Approved Default | Enforcement Stage |
|---|---|---|---|
| D1 | Swing portfolio cap (N2) | Keep 2%; second position uses only leftover budget | Stage `2.2` |
| D2 | Intraday inert risk setting (N1) | Keep 35% cap and 1.5% ceiling; report binding constraint per trade | Stage `2.2` |
| D3 | Minimum net reward-to-risk to enter | 1.3 intraday, 1.7 swing | Stage `2.2` |
| D4 | Minimum confidence for AI `CLOSE` | 65 swing, 68 intraday | Stage `2.4` |
| D5 | Model IDs in config | Unverified; verify against account model list | Stage `4.1` |
| D6 | Version control | Use Git if installable; otherwise per-stage folder snapshots | Ongoing |

---

## 3. Active Stage Block — 0.3 Offline Test Harness and Kill Switch

- **Depends:** `0.2` (`[x]`)
- **Objective:** Safe, deterministic, offline tests before any refactor.
- **Files (WRITE ONLY here):**
  - `D:\crypto_shared\tests\` (harness modules, Stage `0.3` test module, e.g. `harness\`, `test_stage_0_3.py`)
  - `D:\crypto_shared\tests\fixtures\` (deterministic OHLCV, RSS XML, Fear & Greed JSON fixtures)
  - `D:\crypto_shared\tests\characterization\` (Swing & Intraday characterization tests)
  - `D:\crypto_shared\handoffs\stage_0_3_qa.md` (audit report)
- **Strictly READ-ONLY (DO NOT modify or create files inside):**
  - `D:\crypto_ai_bot\*` (NEVER read `.env` or open `bot_data.db`; only hash `bot_data.db` with `certutil -hashfile ... SHA256`)
  - `D:\crypto_intraday_bot\*` (NEVER read `.env` or open `bot_data.db`; only hash `bot_data.db` with `certutil -hashfile ... SHA256`)
  - `D:\crypto_proxies\*` (NEVER read `config.json`)
  - `D:\crypto_backups\*`
  - `D:\crypto_shared\crypto_core\*`
  - `D:\PROJECT_STATE.md`, `D:\crypto_project_roadmap.md`
  - Keep existing `D:\crypto_shared\tests\test_stage_0_2.py` untouched and passing!
- **Design requirements:**
  1. **Network & process kill switch:** Fail loudly on:
     - Any non-loopback socket connection (`socket.socket.connect`, `socket.create_connection`).
     - Any DNS lookup (`socket.getaddrinfo`, `socket.gethostbyname`, `socket.gethostbyname_ex`).
     - Any Xray / external process launch (`subprocess.Popen`, blocking `xray` executables loudly while allowing controlled harness subprocesses when launched outside the active guard).
     - Any attempt to open a real PAPER database (`D:\crypto_ai_bot\bot_data.db` or `D:\crypto_intraday_bot\bot_data.db`) via SQLite guard (`sqlite3.connect` wrapper).
     - Any attempt to read real `.env` files inside the bot directories (optional bonus guard, recommended if simple & clean).
  2. **Fake LLM** with scripted outcomes:
     - `valid` (returns valid Pydantic/JSON output)
     - `malformed` (invalid JSON)
     - `empty` (`""` or `None` response text)
     - `429` (rate limit / quota exhausted)
     - `503` (transient service unavailable)
     - `timeout` (request timeout error)
     - `auth_error` (`401` / `403` authentication failure)
     - Plus deterministic fake embedding vectors when testing memory paths.
  3. **Fake market data & RSS from fixtures** under `D:\crypto_shared\tests\fixtures\`:
     - Deterministic OHLCV series for Swing (`1d`) and Intraday (`15m`, `1h`, `4h`).
     - Deterministic Fear & Greed JSON and RSS XML feeds.
  4. **Controllable clock** helper (fixed UTC time, advance by seconds/hours/days, monkeypatch helper for module `datetime`).
  5. **Fresh temporary database per test** created strictly under `D:\crypto_tests\temp_db\` (cleaned up cleanly on exit).
  6. **Isolated subprocess runner** so Swing and Intraday bots each execute in their own Python process (module names collide: `config`, `market_data`, `risk_engine`, `paper_db`, `llm_client`, `proxy_manager`).
  7. **Characterization tests** (`D:\crypto_shared\tests\characterization\`) recording CURRENT behavior, with **known bugs explicitly labeled** (docstring/comments/assertions) so later stages change them deliberately:
     - **Indicators:** Swing `calculate_indicators` (`1d`) & Intraday `_calc_tf_stats` (`15m/1h/4h`). Label known bugs: uses unclosed `iloc[-1]` candle; EMA50 warm-up on 80–100 bars.
     - **Sizing & SL/TP levels:** Swing `calculate_swing_levels` / `execute_buy_with_risk_guard` & Intraday `calculate_intraday_levels` / `execute_buy_with_risk_guard`. Label known bugs: N1 (Intraday 35% position cap binds before 1.5% risk ceiling even at 3.5% SL); N2 (Swing portfolio cap not enforced); no slippage; Swing 0% fee.
     - **Accounting & Memory:** `open_paper_trade`, `close_paper_trade`, `get_total_equity`, `update_trade_lesson`, `search_similar_memories` in both bots. Label known bugs: Swing omits buy/sell fees; `update_trade_lesson` overwrites entry `embedding_json`; `search_similar_memories` has no symbol filter; `paper_db.py` does not explicitly close connections on context exit.
     - **Gatekeeper:** Intraday `evaluate_gatekeeper`. Label known bugs (N14): wakes all agents whenever `open_trades` is non-empty; wakes on overbought (`RSI >= 68`) with no open position; re-fires on persistent conditions.
     - **LLM error handling note (optional bonus characterization):** If clean to cover using Fake LLM, record current behavior (e.g. `llm_client.py` loops/sleeps 1s on `401`/`403` auth errors rather than aborting immediately, N18).
- **Acceptance:**
  - Full discovery suite (`D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests`) passes with `0` tokens and `0` network (note clearly whether network adapter was simulated via kill switch vs physically disabled).
  - Both existing Stage `0.2` tests (`test_stage_0_2.py`, 13 tests) and all new Stage `0.3` + characterization tests pass.
  - Pre/post PAPER `bot_data.db` SHA-256 hashes are identical.
- **Required Tests:**
  - Deliberately attempt a non-loopback network connection -> fails loudly.
  - Deliberately attempt a DNS lookup (`getaddrinfo`, `gethostbyname`) -> fails loudly.
  - Deliberately attempt an Xray launch (`subprocess.Popen`) -> fails loudly.
  - Deliberately attempt to open Swing and Intraday real PAPER `bot_data.db` -> fails loudly.
  - Verify every scripted Fake LLM outcome (`valid`, `malformed`, `empty`, `429`, `503`, `timeout`, `auth_error`).
  - Verify controllable clock and fixture loaders work deterministically.
  - Characterization tests for both Swing and Intraday (each in its own subprocess).

---

## 4. Baseline State Facts (`D:\PROJECT_STATE.md`)
- **Python:** 3.13.1 (`D:\crypto_ai_bot\venv\Scripts\python.exe`)
- **Swing DB SHA-256 baseline:** `e99e12388be3e27e0a20d0fc444654b5d895ca71f5e8bfafd9ad190125a6e77f` (`trades=0, wallet=1, decision_logs=2`)
- **Intraday DB SHA-256 baseline:** `4e3569454623b6b89dd9e829f41bb76763d091440f22fac90ea686c3f1d182fc` (`trades=0, wallet=1, decision_logs=3`)
- **Stage 0.2 Backup:** `D:\crypto_backups\stage_0_2\`
- **Discovery note:** Make sure `__init__.py` exists where needed so `unittest discover -s D:\crypto_shared\tests` actually discovers tests under `characterization\` too! Verify the discovered test count includes them.

---

## 5. QA-Auditor Deliverable Checklist
1. Build harness, fixtures, kill-switch tests, and Swing/Intraday characterization tests ONLY under `D:\crypto_shared\tests\`.
2. Confirm ZERO production files modified (`D:\crypto_ai_bot\*`, `D:\crypto_intraday_bot\*`, `D:\crypto_proxies\*`, `D:\PROJECT_STATE.md`, `D:\crypto_project_roadmap.md`).
3. Compute pre-test and post-test SHA-256 hashes of both `bot_data.db` files via Windows CMD `certutil -hashfile ... SHA256`.
4. Run full discovery via Windows CMD:
   - `D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests -v`
5. Save full report to `D:\crypto_shared\handoffs\stage_0_3_qa.md` and reply in `#Crypto-Bots-Team` with `VERDICT: PASS` or `FAIL`, changed files list, exact test counts (confirming `characterization\` ran!), and pre/post DB hashes.
