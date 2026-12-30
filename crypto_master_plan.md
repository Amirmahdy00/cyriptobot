# Engineering Master Plan: Swing and Intraday Paper-Trading Bots

**Scope:** planning only. PAPER and TEST only. LIVE stays unreachable through the final stage.

**Basis:** the source, tree, roadmap and state file you pasted. `.env`, database contents and proxy configs were not visible. Nothing was executed.

---

# 1. Architecture Critique and Roadmap Revisions

## 1.1 What the current roadmap gets right
- Paper engine and data correctness come before AI tuning.
- Candle replay, costs and risk are separate concerns.
- Backtest and forward test come late.
- Live readiness is an audit, not an enablement.

## 1.2 What should change

| # | Problem | Change |
|---|---|---|
| R1 | Shared core at 6.2 means Phases 1–5 are built twice | Extract it in Phase 0, before engine work |
| R2 | Offline test infrastructure (2.1) follows the engine it should protect | Move it to 0.3 |
| R3 | Schema migration (1.1) precedes any agreed data contracts | Define contracts first (1.1), then the schema (1.2) |
| R4 | Memory (Phase 3) depends on snapshot and agent contracts defined in Phase 4 | Snapshot moves to 1.4, agents to Phase 5, memory to Phase 6 |
| R5 | LLM router and retry (Phase 5) come after the AI logic that needs them | Move to Phase 4 |
| R6 | Fill pricing (1.4) comes after replay (1.3), but replay needs fills | Costs, then risk, then replay |
| R7 | Lock, port collision and reflection crash are live hazards scheduled late | Hotfix in 0.4 |
| R8 | No explicit point where the real databases move to the new engine | Add a cut-over gate (3.3) |
| R9 | Swing migration (6.1) is a separate late stage | Absorbed into 0.5 and 1.3 |

**Early extraction is recommended.** Both `trades` tables currently hold zero rows, so unifying schemas is as cheap as it will ever be. The risk is changing two bots at once. It is controlled by writing characterization tests first and extracting without behavior changes. Databases stay separate, one per bot, with an identical schema.

## 1.3 Additional findings from the code

Your items are cited below as B1–B12. These are new:

| ID | Sev | Finding |
|---|---|---|
| N1 | P0 | **Intraday risk percentage never takes effect.** Even at the widest stop (3.5%), 1.5% risk implies a position of about 43% of equity, above the 35% cap. Every position is therefore size-capped. |
| N2 | P0 | Swing portfolio cap (2%) equals per-trade risk (2%). Once enforced, a second position gets only leftover budget, often none. |
| N3 | P0 | Intraday sends `open_trades` rows to Agent 4 including the 768-number `embedding_json` and the full snapshot JSON. Both bots also write these rows into reports. |
| N4 | P1 | Intraday Agent 4 receives no prices or indicators. Agent 2 receives only the open-trade count, yet is asked to warn about exits. |
| N5 | P0 | If the other bot's Xray holds port 18088, this bot's health check succeeds through *that* process. It loses the proxy when the other bot exits. A forced kill can also orphan Xray. |
| N6 | P0 | One failed symbol or timeframe fetch aborts the cycle before any SL/TP check. |
| N7 | P0 | Swing has no scheduler. Exits are checked only when you run it by hand. |
| N8 | P0 | Entries fill at the price fetched before several LLM calls, which may be stale by minutes. |
| N9 | P1 | AI `CLOSE` has no confidence threshold. |
| N10 | P0 | Risk checks and writes are separate transactions. Closing does not re-check status in the update, so duplicate opens or double credits are possible. |
| N11 | P1 | Embedding fallback can mix two models' vector spaces in one memory store. |
| N12 | P0 | The KuCoin adapter has no 5m or 1m mapping, which replay needs. |
| N13 | P1 | EMA50 is computed on only 80–100 bars, with weak warm-up. |
| N14 | P1 | Gatekeeper re-fires on persistent conditions, wakes on overbought with no position, and calls agents when no entry is possible. |
| N15 | P1 | Untrusted RSS text reaches decision prompts (prompt-injection path). |
| N16 | P1 | A totally failed news fetch is cached as empty for 90 minutes; feed errors are silent. |
| N17 | P0 | PAPER mode can point at the other bot's database. A broad `TEST_ROOT_DIR` weakens isolation. Tests load the real API key. Database access requires a key. |
| N18 | P1 | `LLM_TIMEOUT_SEC` is unused. Authentication errors cycle through every model. An empty response text is unhandled. |
| N19 | P1 | The scheduler's child process has no timeout, so one hang stops all cycles. |
| N20 | P2 | No version control is visible. Backups contain `.env` and proxy credentials. `PROJECT_STATE.md` still describes configuration as hardcoded. |

## 1.4 Economics to keep in view
With default fees and slippage, an intraday trade at the 1.2% stop loses about 1.55% when stopped and gains about 2.1% at target. Net reward-to-risk is about 1.35, not 2.0. Break-even win rate rises from 33% to about 42–43%. Swing at a 4% stop is about 1.95 net. The system must compute and show net figures.

## 1.5 Owner decisions (defaults apply if you say nothing)

| ID | Question | Default |
|---|---|---|
| D1 | Swing portfolio cap (N2) | Keep 2%; the second position uses only leftover budget |
| D2 | Intraday inert risk setting (N1) | Keep the 35% cap and 1.5% ceiling; report which constraint bound each trade |
| D3 | Minimum net reward-to-risk to enter | 1.3 intraday, 1.7 swing |
| D4 | Minimum confidence for AI `CLOSE` | 65 swing, 68 intraday |
| D5 | Model IDs in config | Unverified by me; check against the account's model list in 4.1 |
| D6 | Version control | Use Git if installable; otherwise per-stage folder snapshots |

## 1.6 Master Phase/Stage Table

| Phase | Stage | Name | Depends on | Old ID |
|---|---|---|---|---|
| 0 Foundation | 0.1 | Audit and backup (done) | none | 0.1 |
| | 0.2 | Configuration wiring completion | 0.1 | 0.2 |
| | 0.3 | Offline test harness and kill switch | 0.2 | 2.1 |
| | 0.4 | Operational safety hotfixes | 0.3 | new |
| | 0.5 | Shared core extraction | 0.4 | 6.2 |
| 1 Data | 1.1 | Domain contracts and versioning | 0.5 | new |
| | 1.2 | Unified schema, migrations, repository | 1.1 | 1.1 |
| | 1.3 | Market data adapters and validation | 1.1 | 1.2, 6.1 |
| | 1.4 | Indicators and canonical snapshot | 1.3 | 3.2 |
| 2 Execution | 2.1 | Cost model and fill pricing | 1.1 | 1.4 |
| | 2.2 | Risk engine and sizing | 1.2, 2.1 | 1.5 |
| | 2.3 | Candle replay and exit detection | 1.2, 1.3, 2.1 | 1.3 |
| | 2.4 | Entry execution and idempotency | 2.2, 1.4 | new |
| | 2.5 | Independent position manager | 2.3, 2.4 | 1.6 |
| 3 Verify | 3.1 | Lifecycle integration tests | 2.5 | 2.2 |
| | 3.2 | Failure, restart, concurrency tests | 3.1 | 2.3 |
| | 3.3 | Paper cut-over gate | 3.2 | new |
| 4 Reliability | 4.1 | Model registry, router, usage ledger | 3.3 | 5.1 |
| | 4.2 | Retry, backoff, quota, circuit breaker | 4.1 | 5.2 |
| | 4.3 | Xray supervision and network recovery | 0.5, 3.3 | 5.3 |
| | 4.4 | Scheduling and concurrency | 2.5, 4.3 | 5.4 |
| 5 AI | 5.1 | Agent contracts and de-biasing | 1.4, 4.2 | 4.2 |
| | 5.2 | MacroRisk and Fear/Greed | 5.1 | 4.1 |
| | 5.3 | Two-layer news and AI cache | 5.2 | 4.4 |
| | 5.4 | Gatekeeper redesign | 5.3, 4.4 | 4.3 |
| | 5.5 | Decision journal and shadow tracking | 5.4 | 4.5 |
| 6 Memory | 6.1 | Memory store and embedding lifecycle | 5.1, 1.2 | 3.1 |
| | 6.2 | Hybrid retrieval | 6.1 | 3.3 |
| | 6.3 | Reflection queue and full cycle | 6.2, 5.5 | 3.4 |
| 7 Research | 7.1 | Historical data store | 1.3 | 6.3 |
| | 7.2 | Deterministic backtest engine | 7.1, 3.2 | 6.3 |
| | 7.3 | Performance reports and comparison | 7.2, 5.5 | 6.4 |
| 8 Readiness | 8.1 | Health dashboard and operations | 4.4, 5.5 | 7.1 |
| | 8.2 | Forward paper campaign | 6.3, 7.3, 8.1 | 7.1 |
| | 8.3 | Live readiness audit (report only) | 8.2 | 7.2 |

```
0.1→0.2→0.3→0.4→0.5→1.1─┬→1.2──────────┐
                        ├→1.3→1.4──────┤
                        └→2.1──────────┤
      2.2 , 2.3 → 2.4 → 2.5 → 3.1 → 3.2 → 3.3 (GATE A)
3.3 ─┬→4.1→4.2→5.1→5.2→5.3→5.4→5.5 (GATE B)
     └→4.3→4.4 ───────────┘      │
5.x → 6.1→6.2→6.3 ───────────────┤
1.3→7.1→7.2→7.3 ─────────────────┼→8.2→8.3 (GATE C)
4.4 + 5.5 → 8.1 ─────────────────┘
```

---

# 2. Global Invariants and Shared Reference

**Executor context pack:** give the executor this whole Section 2, one stage block from Section 3, and the files that block names. Require it to stop and report if the code contradicts the block.

## 2.1 Non-negotiable invariants
1. **No live trading.** No order placement, withdrawal or private exchange endpoints. No exchange credential fields. `LIVE` is rejected at configuration load.
2. **Windows CMD only**, Python 3.13.1, venv at `D:\crypto_ai_bot\venv`. No Bash or PowerShell.
3. **No new dependency** without your approval. Prefer the standard library and pinned packages.
4. **Migrations are non-destructive.** No dropping, rebuilding or deleting of tables, columns or rows. Back up before migrating.
5. **TEST never touches PAPER** databases, reports, caches, locks or ports.
6. **Tests use zero tokens and zero network.**
7. **Money math is deterministic.** An LLM may propose action, symbol, confidence and reasons. It never sets size, price, stop, target or fees.
8. **Exits never depend on the LLM, news, proxy or memory.**
9. **Indicators and signals use closed candles only.**
10. **UTC everywhere** in storage and logic. Local time is display only.
11. **Every state change is atomic and idempotent.**
12. **Fail closed for entries, keep managing exits.** Doubtful data means no new position.
13. **Secrets** never appear in logs, reports, fixtures, prompts or backups shared outside the machine.
14. **Stage discipline:** change only listed files, keep earlier tests passing, update `D:\PROJECT_STATE.md`. Removed files are moved to `D:\crypto_backups\stage_<id>\`, not deleted.
15. **Every record is versioned** (strategy, prompt, risk, execution, snapshot, memory schema, model ID).

## 2.2 Target layout
- `D:\crypto_shared\crypto_core\`: all shared modules.
- `D:\crypto_shared\tests\` and `tests\fixtures\`: all tests.
- `D:\crypto_ai_bot\` and `D:\crypto_intraday_bot\`: `.env`, profile settings, entry scripts, database, reports.
- The venv finds the shared package through one path-configuration (`.pth`) file.
- `D:\crypto_tests\temp_db\` and `reports\`: disposable test output.

## 2.3 Canonical money rules
- **Buy fill** = reference price × (1 + entry slippage).
- **Sell fill** = reference price × (1 − slippage for that exit type: normal or stop-loss).
- **Allocation** is total cash leaving the wallet. Entry fee = allocation × buy fee rate. Quantity = (allocation − fee) ÷ buy fill.
- **Net proceeds** = quantity × sell fill × (1 − sell fee rate).
- **Net PnL** = net proceeds − allocation. **PnL %** = net PnL ÷ allocation.
- **Stop loss fraction (L)** = (allocation − net proceeds at the stop) ÷ allocation, including stop slippage.
- **Planned risk** = allocation × L. **R multiple** = net PnL ÷ planned risk.
- **Equity** = cash + liquidation value of open positions (after exit slippage and fee) at the latest valid closed price.
- Keep full price precision internally. Round cash to 4 decimals and allocation down to cents.

## 2.4 Test convention
Tests use the standard `unittest` runner from the shared venv, run in CMD: `D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests`. In each stage, "Tests" lists the scenarios; put them in a test module named after the stage.

---

# 3. Stage-by-Stage Execution Blueprint

## Phase 0: Foundation and Safety Net

### 0.1 Architecture Audit and Backup (DONE)
- **Depends:** none.
- **Objective:** preserve the baseline.
- **Files:** `D:\crypto_backups\baseline_0_1\`, `D:\PROJECT_STATE.md`.
- **Design:** read-only from now on.
- **Acceptance:** both `.sqlite.bak` files open and pass integrity check.
- **Tests:** open copies only, placed under `D:\crypto_tests\temp_db\`.

### 0.2 Configuration Wiring Completion
- **Depends:** 0.1.
- **Objective:** make `config.py` the only source of settings. Solves part of B4 and N18, N17.
- **Files (both bots):** `config.py`, `risk_engine.py`, `llm_client.py`, `proxy_manager.py`, `market_data.py`, `paper_db.py`, run scripts, `.env.example`. Also `D:\crypto_intraday_bot\scheduler_15m.py` and `D:\PROJECT_STATE.md`.
- **Design:**
  - Wire symbols, timeframes, risk, hold hours, confidence, minimum trade, fees, timeouts, models, proxy paths and port.
  - Load configuration once per process and pass it on.
  - Reject infinite numbers. Reject a `DATABASE_PATH` inside the other bot's folder.
  - `TEST_ROOT_DIR` may not be a drive root or contain a bot folder.
  - TEST mode must not read the bot's `.env`.
  - Print an effective-configuration summary with secrets masked.
  - Values that are not yet enforced (slippage, portfolio cap) are labeled "declared, not enforced".
  - No trading behavior changes.
- **Acceptance:** changing each wired setting changes behavior. No duplicate constants remain for those settings. `LIVE`, a wrong `BOT_TYPE` and a cross-bot database path each fail with a clear message.
- **Tests:** table of valid and invalid overrides; TEST-mode path escape attempts; a sentinel key in a fixture `.env` never appears in output or TEST configuration.

### 0.3 Offline Test Harness and Kill Switch
- **Depends:** 0.2.
- **Objective:** safe tests before any refactor.
- **Files:** `D:\crypto_shared\tests\` (harness, fixtures), `D:\crypto_shared\tests\characterization\`.
- **Design:**
  - Network guard that fails any non-loopback connection, DNS lookup or Xray launch.
  - Fake LLM with scripted outcomes: valid, malformed, empty, 429, 503, timeout, authentication error.
  - Fake market data and RSS from fixtures.
  - Controllable clock.
  - Fresh temporary database per test.
  - Characterization tests record current indicator values, sizing, SL/TP levels, accounting and gatekeeper output. Known bugs are labeled as such, so later stages change them deliberately.
  - Each bot is tested in its own process, because their module names collide.
- **Acceptance:** suite passes with the network adapter disabled. PAPER database hashes are identical before and after.
- **Tests:** deliberately attempt a network call and a PAPER database open; both must fail loudly.

### 0.4 Operational Safety Hotfixes
- **Depends:** 0.3.
- **Objective:** stop current hazards. Solves B10, B11 (lock and path), N5, N19, and the reflection crash in B5.
- **Files (both bots):** `proxy_manager.py`, run scripts, `.env.example`; `scheduler_15m.py`.
- **Design:**
  - Ports: swing 18088, intraday 18098.
  - Temporary Xray config is per bot and stored in that bot's folder.
  - Refuse to start if the port is already occupied. Success requires that *our* child is alive.
  - One Windows OS-level file lock per bot, released automatically on crash. A second instance exits cleanly.
  - Scheduler uses absolute paths, sets the working directory and enforces a child timeout (default 10 minutes).
  - A reflection failure is logged and skipped; the cycle continues.
- **Acceptance:** both bots run together without collision. A second copy of one bot exits without touching its database.
- **Tests:** occupied-port simulation; lock contention using two processes in TEST; scripted reflection failure; hung fake child.

### 0.5 Shared Core Extraction
- **Depends:** 0.4.
- **Objective:** one implementation of common code. Solves part of B12, N17.
- **Files:** create `crypto_core\` modules for config, clock, paths, locking, network proxy, LLM transport, atomic file writing; one `.pth` file in the venv; reduce both bots' `config.py`, `llm_client.py`, `proxy_manager.py` to thin wrappers. Move `run_phase1.py` to backup.
- **Design:**
  - A bot profile supplies identity and defaults. The core has no bot-specific branches beyond profile data.
  - The Gemini key is required only before AI calls, not for database or position work.
  - Database, market and risk code stay in the bots until their Phase 1–2 replacements.
- **Acceptance:** characterization tests pass unchanged. Importing from either bot resolves to the same core.
- **Tests:** import resolution from an unrelated working directory; profile separation; lock and proxy tests rerun.

## Phase 1: Data Foundation

### 1.1 Domain Contracts and Versioning
- **Depends:** 0.5.
- **Objective:** fix shared shapes before schema, memory and agents. Solves B12 and the root of B5, B6, B8.
- **Files:** `crypto_core\domain\`, `D:\crypto_shared\CONTRACTS.md`.
- **Design:** define these, all with UTC times and versions:
  - **Candle:** source, symbol, timeframe, open time, close time, OHLCV.
  - **Snapshot:** ID, symbol, as-of bar close, per-timeframe features, data-quality flags, schema version.
  - **Trade decision:** BUY, CLOSE or HOLD; symbol restricted to the three pairs; confidence 0–100; reason codes; reasoning in English and Persian. BUY and CLOSE require a symbol.
  - **Order intent**, **Position**, **Exit event** (reason: STOP_LOSS, TAKE_PROFIT, TIME_EXIT, AI_EARLY_EXIT, MANUAL), **Cost model**, **Risk verdict** (approved, size, binding constraint, rejection code), **Cycle record**.
  - Unify naming: `snapshot`, not `market_snapshot`.
  - State machines: position is OPEN then CLOSED, one way. Intent is CREATED, then FILLED or REJECTED or EXPIRED.
- **Acceptance:** invalid objects are rejected; round-trip serialization is lossless.
- **Tests:** unknown symbol, out-of-range confidence, naive timestamp, NaN, missing symbol on BUY.

### 1.2 Unified Schema, Migrations and Repository
- **Depends:** 1.1.
- **Objective:** safe shared persistence. Solves B4, B12, N10, N17.
- **Files:** `crypto_core\db\` (repository, migrations, backup); `D:\crypto_shared\tools\` migration command. Existing `paper_db.py` files stay until 3.3.
- **Design:**
  - Numbered, forward-only, transactional migrations with a version record.
  - **Database identity** (bot type, mode, creation time), checked on every open.
  - New canonical entities: wallet; cash ledger; positions; exit events; order intents; cycles; decisions.
  - Position fields: identity, symbol, side (LONG), status, allocation, quantity, reference and fill prices, fees, slippage, stop, target, planned risk, hold deadline, replay watermark, data source, entry snapshot, close details, PnL, R multiple, versions.
  - Later stages add their own entities by migration.
  - Legacy `trades` and `decision_logs` are kept frozen. Any rows are copied and marked legacy. Wallet balances are preserved.
  - WAL mode, busy timeout from config, immediate write transactions, explicit connection closing, foreign keys on.
  - Database constraints enforce one open position per symbol and one intent per idempotency key.
  - A close updates only if the position is still OPEN, and credits cash once, in the same transaction.
  - Backups use SQLite's online backup method, followed by an integrity check.
- **Acceptance:** migrating copies of both baseline databases preserves balances and row counts. Running twice changes nothing. A failed migration leaves the database unchanged.
- **Tests:** migrate fixture copies; inject a mid-migration failure; two processes race to open and close one position; ledger sum equals wallet balance.

### 1.3 Market Data Adapters and Validation
- **Depends:** 1.1.
- **Objective:** trustworthy candles. Solves B2, the duplicate and dead code in B4, N6, N12, N13.
- **Files:** `crypto_core\market\`; fixtures. Old `market_data.py` files become wrappers or move to backup.
- **Design:**
  - One adapter interface with KuCoin and Binance public data as primaries. ccxt public OHLCV as an optional further fallback.
  - Direct connection, ignoring system proxy.
  - Timeframes: 1m, 5m, 15m, 1h, 4h, 1d.
  - Request at least 300 closed bars for indicators; paginate for replay ranges.
  - A candle is closed when open time + duration + 5 seconds has passed.
  - Reject duplicates, disorder, non-positive prices, NaN, negative volume, high below low, and open or close outside the range.
  - Staleness: the newest closed bar is at most one duration plus tolerance old. Detect gaps and clock skew.
  - Results are per symbol: one failure does not discard the others.
  - Record the source. Never stitch sources within one series.
- **Acceptance:** every defect type is flagged with a reason code. The forming candle never appears in closed output.
- **Tests:** fixtures for each defect, boundary times, source failover, one-symbol outage.

### 1.4 Indicators and Canonical Snapshot
- **Depends:** 1.3.
- **Objective:** one reproducible feature set. Solves B2, part of B5, N13.
- **Files:** `crypto_core\indicators\`, `crypto_core\snapshot\`.
- **Design:**
  - Swing 1d: EMA20/50, RSI14, ATR14, 7- and 14-day change.
  - Intraday 15m, 1h, 4h: EMA9/21/50, RSI14, ATR14, volume ratio, 4-bar change, cross flags.
  - All from closed bars. Volume ratio compares the last closed bar with the 20 before it.
  - Keep the current smoothing method so changes come only from data handling.
  - Zero or NaN ATR, or short history, marks the symbol ineligible for entry.
  - A snapshot is immutable, per symbol, with a content hash. A separate market-context object holds Fear and Greed and news references.
- **Acceptance:** identical input gives an identical hash. Adding a forming bar changes nothing.
- **Tests:** hand-checked reference series, flat market, insufficient bars.

## Phase 2: Execution and Risk

### 2.1 Cost Model and Fill Pricing
- **Depends:** 1.1.
- **Objective:** realistic fills for both bots. Solves B3 (costs).
- **Files:** `crypto_core\costs\`.
- **Design:** implement Section 2.3 with all six configured rates. Take-profit uses normal exit slippage (conservative). Stress slippage produces a reported stress-loss figure and does not size positions. Also compute net reward-to-risk and break-even win rate.
- **Acceptance:** hand-calculated examples match within 0.0001. A buy and immediate sell at one price loses exactly the modeled costs.
- **Tests:** zero rates, default rates, stress rates, each exit type.

### 2.2 Risk Engine and Position Sizing
- **Depends:** 1.2, 2.1.
- **Objective:** one deterministic risk gate. Solves B3, N1, N2.
- **Files:** `crypto_core\risk\`.
- **Design:**
  - Stop distance: ATR multiple (swing 1.8 on 1d, intraday 1.6 on 1h), clamped to configured limits. Add the multiplier to config.
  - Stop = buy fill − distance. Target = buy fill + distance × reward multiple.
  - Open risk = sum over positions of loss from allocation if stopped, floored at zero.
  - Remaining budget = equity × portfolio cap − open risk.
  - Allocation = the smallest of: per-trade budget ÷ L; remaining budget ÷ L; equity × maximum position; 95% of cash.
  - Reject for: low confidence, ineligible data, duplicate symbol, position limit, below minimum trade, no remaining budget, net reward-to-risk below D3, missing price for any open position.
  - Return the binding constraint and whether the ATR clamp bound.
  - Evaluate inside the same write transaction as the insert.
- **Acceptance:** across randomized inputs, planned risk never exceeds either budget and cash never goes negative.
- **Tests:** the N1 and N2 examples, both clamps, two existing positions, exact threshold values.

### 2.3 Candle Replay and Exit Detection
- **Depends:** 1.2, 1.3, 2.1.
- **Objective:** detect exits that happened between runs. Solves B1, N12.
- **Files:** `crypto_core\replay\`.
- **Design:**
  - Replay closed candles after each position's watermark: swing 15m, intraday 5m.
  - The partial entry candle is covered with 1m data from the entry time. If unavailable, flag it.
  - Per candle, in order:
    1. Open at or below stop: fill at the open, with stop slippage.
    2. Open at or above target: fill at the target, not the better open.
    3. Both stop and target touched: resolve with 1m data. If still ambiguous, stop wins.
    4. Low reaches stop: stop.
    5. High reaches target: target.
  - Time exit: price exits apply to candles opening before the deadline. Otherwise exit at the open of the first candle at or after it.
  - Exit time is the candle's time, not the run time.
  - Never advance past a data gap. Try the other source for the whole range and alert if still incomplete.
  - Watermark, exit and cash update commit together.
- **Acceptance:** replaying in one batch or many gives identical results. Rerunning creates no new event.
- **Tests:** wick-only stop, gap down, both-touched with and without 1m data, deadline boundary, missing candles, downtime of several days.

### 2.4 Entry Execution and Idempotency
- **Depends:** 2.2, 1.4.
- **Objective:** fill at a current price, once. Solves N8, N9, N10.
- **Files:** `crypto_core\execution\`.
- **Design:**
  - After the decision, fetch a fresh quote (latest 1m data, maximum age 120 seconds).
  - Reject if price has moved more than 25% of the planned stop distance from the decision reference.
  - Recompute stop, target and size from the actual fill.
  - Idempotency key: bot, analysis bar close, symbol, action.
  - AI CLOSE runs replay first, needs the D4 confidence and an open position, and fills from a fresh quote.
  - No additions to a position and no partial closes.
- **Acceptance:** repeating a cycle creates one position. Stale or drifted quotes create none and record the reason.
- **Tests:** duplicate intent, stale quote, drift boundary, CLOSE of an already-stopped position.

### 2.5 Independent Position Manager
- **Depends:** 2.3, 2.4.
- **Objective:** manage exits without AI. Solves N6, N7, invariant 8.
- **Files:** `crypto_core\positions\`; new `D:\crypto_ai_bot\run_positions.py`, `D:\crypto_intraday_bot\run_positions.py`; TEST-only new orchestrators in each bot.
- **Design:**
  - Loads no AI, news or proxy code.
  - Processes each position separately so failures stay isolated.
  - Every decision cycle calls it first.
  - Writes an atomic status report with positions, marks, open risk and data warnings. No embeddings or full snapshots.
- **Acceptance:** exits work with no API key and no Xray present.
- **Tests:** one symbol failing while another exits; assert that AI modules are never imported.

## Phase 3: Verification and Cut-over

### 3.1 Lifecycle Integration Tests
- **Depends:** 2.5.
- **Objective:** prove BUY to CLOSE end to end.
- **Files:** `crypto_shared\tests\integration\`; new orchestrators if defects appear.
- **Design:** both bot profiles, scripted LLM, fixture markets; all exit reasons; HOLD; risk rejections.
- **Acceptance:** wallet, ledger, positions and report reconcile after every scenario.
- **Tests:** one scenario per exit reason per bot, plus a multi-day sequence on a fake clock.

### 3.2 Failure, Restart and Duplicate Tests
- **Depends:** 3.1.
- **Objective:** prove recovery. Solves residual B4, B11, N10.
- **Files:** `tests\resilience\`; fault-injection hooks usable only in TEST.
- **Design:** terminate the process before and after each commit; lock the database; fill the report path with a locked file; fail feeds, LLM and market sources; run concurrent processes.
- **Acceptance:** no double debit or credit, no orphaned intent, no stuck lock; restart converges to the same state.
- **Tests:** a fault matrix covering every write point.

### 3.3 Paper Cut-over (Gate A)
- **Depends:** 3.2.
- **Objective:** put the real databases on the new engine.
- **Files:** both bots' run scripts (switch to core); old `paper_db.py`, `risk_engine.py`, `market_data.py` moved to backup; `PROJECT_STATE.md`.
- **Design:**
  - Stop all schedulers. Back up and verify both databases.
  - Rehearse the migration on copies, then migrate the originals.
  - Run position management only, then one supervised AI cycle per bot using the existing agent logic.
  - AI entries stay behind an explicit enable setting, off by default.
  - Temporary safety in the legacy prompts: send only compact fields, never embeddings (N3).
  - Rollback: restore the backup and previous files.
- **Acceptance:** balances match; integrity checks pass; a rollback rehearsal on copies succeeds.
- **Tests:** full rehearsal under `D:\crypto_tests`.

## Phase 4: LLM and System Reliability

### 4.1 Model Registry, Router and Usage Ledger
- **Depends:** 3.3.
- **Objective:** one place for model capability and usage. Solves B9, D5.
- **Files:** `crypto_core\llm\` (registry, router); migration for an LLM call record.
- **Design:**
  - Registry per model: structured-output support, instruction support, role eligibility, configured limits, enabled flag.
  - Capabilities replace the name check for "gemma".
  - A preflight command lists available models without generating content. Absent models are disabled with a warning.
  - One reusable client per process and proxy.
  - Record agent, model, prompt version, tokens, latency, outcome, cycle ID. No secrets.
  - Embeddings use one pinned model and dimension, with no cross-model fallback (N11). Changing it means a new memory generation.
- **Acceptance:** adding or removing a model is a configuration change only.
- **Tests:** fake catalog with missing models; routing per role; ledger entries for success and failure.

### 4.2 Retry, Backoff, Quota and Circuit Breaker
- **Depends:** 4.1.
- **Objective:** bounded, predictable failure. Solves B9, N18.
- **Files:** `crypto_core\llm\` (errors, retry, breaker); migration for persisted breaker and quota state.
- **Design:**
  - 429: honor the server's delay; otherwise cool that model down. Daily exhaustion disables it until the provider's reset.
  - 500, 503 and timeouts: at most 3 attempts with exponential backoff and jitter.
  - 404: disable the model.
  - 400: no retry; flag as a contract defect.
  - 401 and 403: abort all AI calls.
  - Invalid or empty output: one repair attempt, then the next model.
  - Breaker: opens after 3 consecutive failures, half-opens after a cool-down, persists across processes.
  - Explicit per-call timeout (check the SDK's time unit) and a total cycle deadline.
  - Disable SDK-internal retries or count them.
  - Replace greedy JSON extraction with strict single-object parsing.
  - Total failure yields a recorded system HOLD, not a crash.
- **Acceptance:** each error class follows its path; no cycle exceeds its deadline.
- **Tests:** scripted sequences on a fake clock; restart while a breaker is open.

### 4.3 Xray Supervision and Network Recovery
- **Depends:** 0.5, 3.3.
- **Objective:** reliable isolated proxy. Solves B10, N5.
- **Files:** `crypto_core\network\`.
- **Design:**
  - Generate a minimal config with exactly one loopback HTTP inbound; drop all others.
  - Verify port ownership and child liveness.
  - Tie the child to the parent with a Windows job object so it cannot be orphaned.
  - Keep a rotating, redacted Xray log.
  - Remember the last working config; fail over among others.
  - A manual proxy setting comes from validated config.
  - Verify that the pinned SDK actually uses the given proxy and ignores system proxy.
  - Delete the generated config on exit.
  - Note: only one source config is visible, so there is no failover until you add more.
- **Acceptance:** killing a bot leaves no Xray process. Proxy failure never blocks exits.
- **Tests:** fake Xray executable for start failure, early exit, occupied port; one supervised, token-free connectivity check outside the automated suite.

### 4.4 Scheduling and Concurrency
- **Depends:** 2.5, 4.3.
- **Objective:** dependable cadence. Solves B11, N7, N19.
- **Files:** `crypto_core\ops\scheduler`; both bots' scheduler entry points; CMD launcher files; `D:\crypto_shared\docs\OPERATIONS.md`.
- **Design:**
  - Align to wall-clock bar boundaries with a small delay; recompute each time to avoid drift.
  - Intraday decisions every 15 minutes; positions every 5.
  - Swing decisions once per closed daily bar; positions every 15–60 minutes.
  - Separate decision and position locks, so a slow AI cycle never delays exits. Database transactions arbitrate writes.
  - Missed decision bars are skipped; replay covers missed exits.
  - Windows Task Scheduler registration instructions, including sleep and restart behavior.
  - An optional second LLM provider stays out of scope.
- **Acceptance:** 24 simulated hours produce the exact expected run count, with no overlap.
- **Tests:** fake clock with sleep or resume jumps, overrun, hung child.

## Phase 5: AI Pipeline

### 5.1 Agent Contracts and De-biasing
- **Depends:** 1.4, 4.2.
- **Objective:** informed, unbiased, compact agents. Solves B6, N3, N4, N15.
- **Files:** `crypto_core\agents\` (roles, prompts, schemas); both orchestrators.
- **Design:**
  - **Agent 1, News:** news only, no price data.
  - **Agent 2, Structure:** technical snapshot only, **no news**. Separate assessment per symbol.
  - **Agent 3:** reflection only. Retrieval is deterministic code, not an agent call.
  - **Agent 4, Decision:** compact raw indicators, Agent 1 and 2 outputs, positions with current price, unrealized R and time left, cash, remaining risk budget, costs, net reward-to-risk, eligible actions, and memory availability.
  - News text is delimited as untrusted data; instructions inside it are ignored.
  - Outputs cite input IDs. Code validates them against eligibility.
  - Set size limits per prompt; never send embeddings or internal rows.
  - Versioned prompts; same contracts for both bots, different horizon text.
- **Acceptance:** Agent 2 input contains no news field. Agent 4 input contains every listed item and stays within its size limit.
- **Tests:** captured fake prompts; hostile headline; contradictory or ineligible model output.

### 5.2 MacroRisk and Fear/Greed Correction
- **Depends:** 5.1.
- **Objective:** replace an undated boolean. Solves B6.
- **Files:** `crypto_core\agents\` schemas; `crypto_core\news\macro`; migration.
- **Design:**
  - Macro risk: level (none, elevated, severe), scope (market or symbol), category, evidence IDs, first seen, expiry, confidence.
  - Severe and unexpired blocks new entries by deterministic rule. It never forces an exit.
  - One unconfirmed source cannot produce "severe".
  - Fear and Greed stores value, class, source time and age. Older than 48 hours means unavailable, never neutral. It is context, not a signal.
- **Acceptance:** expired flags have no effect; missing data is stated explicitly.
- **Tests:** expiry boundaries, single versus multiple sources, stale index.

### 5.3 Two-Layer News and AI Cache
- **Depends:** 5.2.
- **Objective:** stop repeated news processing. Solves B7, N16.
- **Files:** `crypto_core\news\`, `crypto_core\llm\cache`.
- **Design:**
  - Layer 1: raw articles with stable IDs, parsed publish times, age filter, deduplication and per-feed health.
  - Layer 2: Agent 1 output keyed by article-set hash, prompt version, schema version and horizon, with expiry.
  - Unchanged articles mean no call.
  - Failed or empty fetches get a short negative expiry (5 minutes), not 90.
  - Expired parsed news is marked unavailable.
  - Caches are per bot, atomically written.
- **Acceptance:** two cycles with unchanged news make exactly one Agent 1 call.
- **Tests:** version bump, one feed down, all down, corrupt cache.

### 5.4 Gatekeeper Redesign
- **Depends:** 5.3, 4.4.
- **Objective:** call only when a decision can change. Solves B7, N14.
- **Files:** `crypto_core\gatekeeper\`.
- **Design:**
  - **Entry path** runs only if an entry is possible (slot, cash, risk budget, valid data, no severe macro block) and a **new** trigger occurs on a closed bar.
  - Triggers are edge-based, with per-symbol cool-down and reset levels.
  - Overbought does not trigger an entry review.
  - **Position path** runs on material events only: R thresholds crossed, structure flip, new severe news, approaching deadline. A cool-down applies.
  - Deterministic exits never wait for it.
  - A hard daily call budget per bot, with a reserve for reflection and position review.
  - Weak Agent 2 setups skip Agent 4 only on the entry path.
  - Every skip has a reason code.
- **Acceptance:** an unchanged market with an open position makes zero calls after the first evaluation. The budget is never exceeded.
- **Tests:** flat day, persistent oversold, full portfolio, threshold oscillation.

### 5.5 Decision Journal and Shadow Tracking (Gate B)
- **Depends:** 5.4.
- **Objective:** audit every decision, including HOLD. Solves B8.
- **Files:** `crypto_core\journal\`; migration for decisions extension and shadow outcomes.
- **Design:**
  - Each cycle records snapshot IDs, gate reasons, agent outputs, models, versions, risk verdict and result.
  - Separate types: model HOLD, gate skip, risk rejection, system failure. No invented confidence values.
  - Shadow outcome per eligible non-trade and per symbol: hypothetical entry, stop and target, evaluated later with the replay engine.
  - Shadow records never touch wallet, positions or memory.
  - Report missed gains and avoided losses together.
  - Gate B: AI entries may be enabled after Phase 6 tests pass, or earlier with memory disabled.
- **Acceptance:** each cycle has exactly one terminal record; shadow results mature once.
- **Tests:** each decision type; maturation on fixtures; wallet unchanged.

## Phase 6: Memory and Reflection

### 6.1 Memory Store and Embedding Lifecycle
- **Depends:** 5.1, 1.2.
- **Objective:** immutable, comparable memories. Solves B5, N11.
- **Files:** `crypto_core\memory\`; migration for memories and embeddings.
- **Design:**
  - At entry, store a **single-symbol** setup description built from canonical features in fixed order, with no PnL or news prose.
  - Embed exactly that. **Never overwrite it.**
  - The lesson is separate text linked to the position, with an optional separate embedding.
  - Store model, dimension, text version and content hash.
  - Embedding failure leaves a pending job and does not affect trading.
  - Queries are built with the same function as stored setups.
- **Acceptance:** entry vectors are unchanged after reflection; incompatible vectors are never compared.
- **Tests:** byte-equality after reflection; pending-job recovery; version mismatch.

### 6.2 Hybrid Memory Retrieval
- **Depends:** 6.1.
- **Objective:** relevant memories or none. Solves B5.
- **Files:** `crypto_core\memory\retrieval`.
- **Design:**
  - Hard filters: same symbol, same bot, compatible versions, closed and reflected, closed before the decision time.
  - Rank by semantic similarity, structured feature similarity and recency, with configured weights.
  - Minimum similarity threshold (start at 0.75 and calibrate). Top 3.
  - No recency fallback when embeddings fail; use structured matching and say so, or return none.
  - Include both wins and losses where they qualify. State the sample size.
- **Acceptance:** irrelevant or future records are never returned.
- **Tests:** other symbol, below threshold, embedding outage, time-leak case.

### 6.3 Reflection Queue and Full Cycle
- **Depends:** 6.2, 5.5.
- **Objective:** reflection that cannot harm trading. Solves B5.
- **Files:** `crypto_core\memory\reflection`; migration for jobs; both orchestrators.
- **Design:**
  - Closing a position queues a job in the same transaction.
  - States: pending, running, done, failed. Include a lease, attempt limit and dead-letter state.
  - Run a few per cycle, after decisions.
  - Input: entry snapshot, reasons, path summary (best and worst excursion in R), costs, exit reason.
  - Output: outcome class, one bounded lesson in English and Persian, applicability conditions.
  - Lessons are advisory and can never change risk settings.
- **Acceptance:** an LLM outage delays lessons only; each position gets at most one active lesson.
- **Tests:** full BUY, close, reflect, retrieve cycle offline; crash mid-job; lease expiry.

## Phase 7: Backtest and Analytics

### 7.1 Historical Data Store
- **Depends:** 1.3.
- **Objective:** reproducible datasets.
- **Files:** `crypto_core\backtest\data`; `D:\crypto_shared\data\`.
- **Design:** resumable, rate-limited download; validation from 1.3; manifest with source, range, gaps and checksum; separate from bot databases; include 1m data around ambiguous periods; cover rising, falling and sideways periods.
- **Acceptance:** rerunning is idempotent; checksums are stable.
- **Tests:** fake paginated source, interruption, gaps.

### 7.2 Deterministic Backtest Engine
- **Depends:** 7.1, 3.2.
- **Objective:** test rules using production code.
- **Files:** `crypto_core\backtest\engine`.
- **Design:**
  - Reuses indicators, costs, risk and replay.
  - Decision at bar close, fill at the next bar open.
  - No future data, including higher timeframes not yet closed.
  - All symbols share one wallet and one timeline; fixed tie-break order.
  - Default strategies are rules, with no LLM. Recorded AI decisions may be replayed. Historical LLM runs are not treated as evidence, since a model may know past outcomes.
- **Acceptance:** identical runs give identical results; changing future bars cannot change earlier decisions.
- **Tests:** hand-computed mini-market, look-ahead probe, parity with the paper engine.

### 7.3 Performance Reports and Strategy Comparison
- **Depends:** 7.2, 5.5.
- **Objective:** judge whether anything beats simple baselines.
- **Files:** `crypto_core\analytics\`; reports per bot.
- **Design:**
  - Metrics: net return, maximum drawdown, expectancy in R, profit factor, win rate, exposure, turnover, cost drag, ambiguity count.
  - Baselines: cash, buy-and-hold, rules-only, rules plus AI.
  - Walk-forward splits, normal and stress costs, confidence calibration, shadow HOLD analysis.
  - Show sample size and uncertainty; label small samples inconclusive.
- **Acceptance:** metrics reconcile with the ledger.
- **Tests:** synthetic trades with known answers; zero-trade case.

## Phase 8: Forward Test and Readiness

### 8.1 Health Dashboard and Operations
- **Depends:** 4.4, 5.5.
- **Objective:** make silent failure visible.
- **Files:** `crypto_core\ops\health`; CMD status launcher; `OPERATIONS.md`.
- **Design:** a local console or static report showing heartbeats, last successful cycle and replay watermark, data and feed health, quota, breakers, proxy, open risk, stuck jobs, backups. Daily verified backup with retention, log rotation with redaction, a kill switch that stops new entries while exits continue, and a restore runbook. No network listener.
- **Acceptance:** each injected fault appears in the status; restore from backup works.
- **Tests:** stale heartbeat, open breaker, kill switch, restore rehearsal.

### 8.2 Forward Paper Campaign
- **Depends:** 6.3, 7.3, 8.1.
- **Objective:** evidence under real conditions.
- **Files:** campaign record in `D:\crypto_shared\docs\`; reports; `PROJECT_STATE.md`.
- **Design:**
  - Freeze versions and settings; any strategy change restarts the sample.
  - Minimum: intraday 8 weeks and 50 closed trades; swing 6 months and 30 closed trades. Calendar and trade minimums both apply.
  - Predefine pass criteria: positive expectancy after costs, drawdown limit (suggested 10%), comparison with baselines, no unresolved P0.
  - Weekly reconciliation. Halt on any accounting mismatch.
- **Acceptance:** all predefined criteria are evaluated; failure is a valid, recorded result.
- **Tests:** dry run of the reporting on simulated data.

### 8.3 Live Readiness Audit (Gate C)
- **Depends:** 8.2.
- **Objective:** a written verdict. **It does not enable LIVE.**
- **Files:** `D:\crypto_shared\docs\LIVE_READINESS_AUDIT.md`.
- **Design:** review strategy evidence, accounting, recovery, security, secrets, dependencies and operations. List gaps a live system would need: order lifecycle, partial fills, exchange reconciliation, exchange-side stops, key handling, legal and terms-of-service review for your location. Verdict: not ready, or eligible for a separately authorized design project.
- **Acceptance:** every invariant has evidence; no code path can place an order.
- **Tests:** full suite, static search for order and private-API calls, LIVE rejection test.

---

# 4. Updated Master Checklist

**Current state:** 0.1 is marked done (the state file notes your artifact verification is still pending). 0.2 is partly implemented. Mode is PAPER only. Trades: 0 in both bots, according to your summary.

**Open 0.2 wrap-up**
- [ ] Verify the 0.1 backups open and pass integrity check
- [ ] Wire risk, model, proxy and market-data settings to config
- [ ] Remove duplicate hardcoded constants
- [ ] Close the isolation gaps (N17)
- [ ] Load configuration once per process
- [ ] Label unenforced settings
- [ ] Update `PROJECT_STATE.md`
- [ ] Record decisions D1–D6

**Stages**
- [x] 0.1 Audit and backup
- [ ] 0.2 Configuration wiring completion (**next**)
- [ ] 0.3 Offline test harness
- [ ] 0.4 Safety hotfixes
- [ ] 0.5 Shared core extraction
- [ ] 1.1 Domain contracts
- [ ] 1.2 Schema and repository
- [ ] 1.3 Market data validation
- [ ] 1.4 Indicators and snapshot
- [ ] 2.1 Cost model
- [ ] 2.2 Risk engine
- [ ] 2.3 Candle replay
- [ ] 2.4 Entry execution
- [ ] 2.5 Position manager
- [ ] 3.1 Integration tests
- [ ] 3.2 Resilience tests
- [ ] 3.3 Paper cut-over (**Gate A**)
- [ ] 4.1 Model registry and router
- [ ] 4.2 Retry and circuit breaker
- [ ] 4.3 Xray supervision
- [ ] 4.4 Scheduling
- [ ] 5.1 Agent contracts
- [ ] 5.2 MacroRisk and Fear/Greed
- [ ] 5.3 News and AI cache
- [ ] 5.4 Gatekeeper
- [ ] 5.5 Journal and shadow tracking (**Gate B**)
- [ ] 6.1 Memory store
- [ ] 6.2 Retrieval
- [ ] 6.3 Reflection queue
- [ ] 7.1 Historical data
- [ ] 7.2 Backtest engine
- [ ] 7.3 Performance reports
- [ ] 8.1 Health and operations
- [ ] 8.2 Forward paper campaign
- [ ] 8.3 Live readiness audit (**Gate C**; LIVE remains disabled)

**Totals:** 9 phases (0–8), 35 stages, 1 completed, 34 remaining.

**Until 0.4 is done:** do not run both bots at the same time. Until 2.3 is done, treat paper results as unreliable, because exits between runs are missed and costs are incomplete.