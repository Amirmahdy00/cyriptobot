# Stage 0.2 Context Pack — Configuration Wiring Completion

**Role:** `@Quant-Core-Dev` (Builder)
**Reviewer:** `@QA-Auditor` (Independent Verification)
**Lead:** `@Architect-PM`
**Status:** READY FOR BUILD
**Prerequisites:** Stage `0.1` (`[x]`)
**Mode:** PAPER / TEST only (`LIVE` strictly disabled)

---

## 1. Non-Negotiable Global Invariants (Master Plan Section 2)

1. **No live trading.** No order placement, withdrawal, or private exchange endpoints. No exchange credential fields. `LIVE` is rejected at configuration load.
2. **Windows CMD only**, Python 3.13.1, venv at `D:\crypto_ai_bot\venv\Scripts\python.exe`. No Bash or PowerShell.
3. **No new dependency** without Owner approval. Prefer the standard library and pinned packages.
4. **Migrations are non-destructive.** No dropping, rebuilding, or deleting of tables, columns, or rows.
5. **TEST never touches PAPER** databases, reports, caches, locks, or ports.
6. **Tests use zero tokens and zero network.**
7. **Money math is deterministic.** An LLM never sets size, price, stop, target, or fees.
8. **Exits never depend on the LLM, news, proxy, or memory.**
9. **Indicators and signals use closed candles only.** (Do NOT alter indicator/candle logic in 0.2 — that is Stage 1.3/1.4.)
10. **UTC everywhere** in storage and logic. Local time is display only.
11. **Every state change is atomic and idempotent.** (Full transactional overhaul is Stage 1.2/2.4.)
12. **Fail closed for entries, keep managing exits.**
13. **Secrets** never appear in logs, reports, fixtures, prompts, or backups shared outside the machine. **NEVER read or modify `.env` or `D:\crypto_proxies\config.json` or any `bot_data.db`.**
14. **Stage discipline:** change ONLY the allowed files listed below. No behavior changes to trading math, exits, retries, proxy ports, locks, or schemas. Stop and report if code contradicts this brief.
15. **Every record is versioned** (strategy, prompt, risk, execution, snapshot, memory schema, model ID).

### Target Layout Reminder (Section 2.2)
- `D:\crypto_shared\crypto_core\` (Phase 0.5 — do NOT extract core in 0.2)
- `D:\crypto_shared\tests\` (owned by `@QA-Auditor`)
- `D:\crypto_ai_bot\` (Swing bot) & `D:\crypto_intraday_bot\` (Intraday bot)
- `D:\crypto_tests\temp_db\` & `reports\` (disposable test output)

### Test Convention (Section 2.4)
```cmd
D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests
```

---

## 2. Approved Owner Decisions (D1–D6)

Owner explicitly approved all defaults:

| ID | Decision | Approved Default | Enforcement Stage |
|---|---|---|---|
| D1 | Swing portfolio cap (N2) | Keep 2%; second position uses only leftover budget | Stage 2.2 (label **declared, not enforced** in 0.2) |
| D2 | Intraday inert risk setting (N1) | Keep 35% cap and 1.5% ceiling; report binding constraint per trade | Stage 2.2 |
| D3 | Minimum net reward-to-risk to enter | 1.3 intraday, 1.7 swing | Stage 2.2 |
| D4 | Minimum confidence for AI `CLOSE` | 65 swing, 68 intraday | Stage 2.4 |
| D5 | Model IDs in config | Unverified; verify against account model list | Stage 4.1 |
| D6 | Version control | Use Git if installable; otherwise per-stage folder snapshots | Ongoing |

---

## 3. Active Stage Block — 0.2 Configuration Wiring Completion

- **Depends:** 0.1
- **Objective:** Make `config.py` the single source of truth for settings in both bots. Solves part of B4, N17, and N18.
- **Design requirements:**
  - Wire symbols, timeframes, risk, hold hours, confidence, minimum trade, fees, timeouts, models, proxy paths, and port.
  - Load configuration **once per process** and pass it on.
  - Reject infinite numbers (`inf`, `-inf`) as well as `NaN`.
  - Reject a `DATABASE_PATH` inside the *other* bot's folder (`D:\crypto_intraday_bot` for swing, `D:\crypto_ai_bot` for intraday).
  - `TEST_ROOT_DIR` must NOT be a drive root or contain (or equal) either bot folder.
  - `TEST` mode must NOT read the bot's `.env` file.
  - Print an effective-configuration summary with secrets masked (never leak even a fragment of `GEMINI_API_KEY` or a sentinel key).
  - Label values that are not yet enforced (slippage, portfolio cap, Swing fees, and `llm_timeout_sec` if SDK call doesn't apply it) as **"declared, not enforced"**.
  - **No trading behavior changes.**
- **Acceptance:**
  - Changing each wired setting changes behavior.
  - No duplicate hardcoded constants remain for those settings.
  - `LIVE`, a wrong `BOT_TYPE`, a cross-bot `DATABASE_PATH`, an invalid `TEST_ROOT_DIR`, and `inf`/`-inf`/`NaN` each fail with a clear `ConfigValidationError`.
- **Tests (to be written by `@QA-Auditor`):**
  - Table of valid and invalid overrides (`LIVE`, wrong `BOT_TYPE`, `inf`, `-inf`, `NaN`, out-of-bounds values, cross-bot DB path).
  - TEST-mode path escape attempts (drive root, ancestor of bot folder, bot folder itself, other bot folder).
  - Sentinel key in a fixture `.env` never appears in stdout/summary or `TEST` config.
  - Singleton / load-once verification.
  - Read-only integrity verification of `D:\crypto_backups\baseline_0_1\` `.sqlite.bak` copies under `D:\crypto_tests\temp_db\`.

---

## 4. Exact Allowed File Paths

Modify ONLY these files. Do NOT read or touch `.env`, `D:\crypto_proxies\config.json`, `bot_data.db`, `D:\crypto_backups\`, `D:\PROJECT_STATE.md`, or `D:\crypto_project_roadmap.md`:

**Swing (`D:\crypto_ai_bot\`):**
1. `D:\crypto_ai_bot\config.py`
2. `D:\crypto_ai_bot\risk_engine.py`
3. `D:\crypto_ai_bot\llm_client.py`
4. `D:\crypto_ai_bot\proxy_manager.py`
5. `D:\crypto_ai_bot\market_data.py`
6. `D:\crypto_ai_bot\paper_db.py`
7. `D:\crypto_ai_bot\run_bot.py`
8. `D:\crypto_ai_bot\run_phase1.py`
9. `D:\crypto_ai_bot\.env.example`

**Intraday (`D:\crypto_intraday_bot\`):**
10. `D:\crypto_intraday_bot\config.py`
11. `D:\crypto_intraday_bot\risk_engine.py`
12. `D:\crypto_intraday_bot\llm_client.py`
13. `D:\crypto_intraday_bot\proxy_manager.py`
14. `D:\crypto_intraday_bot\market_data.py`
15. `D:\crypto_intraday_bot\paper_db.py`
16. `D:\crypto_intraday_bot\run_intraday.py`
17. `D:\crypto_intraday_bot\scheduler_15m.py`
18. `D:\crypto_intraday_bot\.env.example`

---

## 5. Architect-PM Pre-Build Audit Findings (Exact Gaps to Fix)

### A. `config.py` (Both Bots)
- **`_get_float`:** Currently checks `val != val` (NaN only). Change to `not math.isfinite(val)` so `inf`, `-inf`, and `NaN` are all rejected with `ConfigValidationError`.
- **`TEST` mode `.env` leak (N17):** Currently `_ensure_dotenv_loaded()` runs unconditionally at the start of `load_config()`. Determine effective `TRADING_MODE` from `overrides` and `os.environ` **first**; if effective `TRADING_MODE == "TEST"`, do **NOT** read `BASE_DIR / ".env"`. Also allow tests to pass an explicit `env_file` or rely on `overrides` / `os.environ` without mutating `os.environ` in TEST mode. Note: if a `fixture .env` exists in a test, loading must skip it whenever `TRADING_MODE == "TEST"`.
- **Load once per process:** Currently `get_config()` calls `load_config()` every time. Cache a module-level `_CACHED_CONFIG: BotConfig | None = None` so `get_config()` returns the cached instance on subsequent calls (and add `reset_config_cache()` only for clean isolated tests). `load_config(overrides=...)` validates and returns a fresh `BotConfig` without silently overwriting the cached singleton.
- **Cross-bot DB isolation & `TEST_ROOT_DIR` validation (N17):**
  - Define `OTHER_BOT_DIR`: `Path(r"D:\crypto_intraday_bot").resolve()` for swing, `Path(r"D:\crypto_ai_bot").resolve()` for intraday.
  - Validate `TEST_ROOT_DIR` in `validate()`:
    - Reject if it is a filesystem drive root (`resolved == Path(resolved.anchor)`).
    - Reject if it equals or is an ancestor of `base_dir` or `other_bot_dir` (`base_dir.is_relative_to(resolved)` or `other_bot_dir.is_relative_to(resolved)`).
    - Reject if it is inside `base_dir` or `other_bot_dir` (`resolved.is_relative_to(base_dir)` or `resolved.is_relative_to(other_bot_dir)`).
  - Validate `DATABASE_PATH` in `assert_safe_database_path()`:
    - In **both** `PAPER` and `TEST` modes, reject if `resolved_db.is_relative_to(other_bot_dir)`.
    - Keep existing checks (`TEST` must be inside `test_root_dir` and never equal `main_paper_db`; `PAPER` must not be inside `test_root_dir`).
    - Also reject `TEST` `DATABASE_PATH` if inside `base_dir` (already implied by `test_root_dir` check once `TEST_ROOT_DIR` is validated).
- **Additional config fields to add & wire (eliminating hardcoded constants):**
  - `sl_atr_multiplier: float` (env `SL_ATR_MULTIPLIER`, swing default `1.8`, intraday default `1.6`; validate `> 0` and finite).
  - `llm_proxy: str` (env `LLM_PROXY`, default `""`).
  - `news_cache_ttl_sec: int` (intraday env `NEWS_CACHE_TTL_SECONDS`, default `5400` i.e. 90 min; validate `> 0`).
  - `scheduler_interval_minutes: int` (intraday env `SCHEDULER_INTERVAL_MINUTES`, default `15`; validate `> 0`).
- **Keep `BOT_PROXY_PORT` default at `18088` for both bots in 0.2** (port separation to `18098` belongs to Stage `0.4` — do NOT change runtime behavior early).
- **Effective-config summary helper:** Add `format_effective_config(self) -> str` (or `safe_summary(self) -> dict` + formatter):
  - Mask `gemini_api_key` strictly as `"<set>"` or `"<unset>"` (zero characters of the key exposed).
  - Explicitly label unenforced settings with `(declared, not enforced)`:
    - Both bots: `max_portfolio_risk_pct`, `entry_slippage_rate`, `exit_slippage_rate`, `sl_slippage_rate`, `stress_slippage_rate`, `llm_timeout_sec` (unless verified & applied via local SDK check).
    - Swing only: `buy_fee_rate`, `sell_fee_rate` (not applied in swing `paper_db.py` until Stage 2.1/2.2).
  - Note clearly if `llm_proxy` contains credentials (mask userinfo/URL secret if present, or show `"<set>"` / `"<unset>"`).

### B. `risk_engine.py` (Both Bots)
- Remove all duplicate module-level constants:
  - Swing: `MAX_OPEN_POSITIONS`, `RISK_PER_TRADE_PCT`, `MAX_POSITION_PCT`, `MAX_HOLD_DAYS`, `MIN_CONFIDENCE_TO_BUY`.
  - Intraday: `MAX_OPEN_POSITIONS`, `RISK_PER_TRADE_PCT`, `MAX_POSITION_PCT`, `MAX_HOLD_HOURS`, `MIN_CONFIDENCE_TO_BUY`.
- Remove all inline hardcoded literals (`0.04`, `0.12`, `1.8`, `2.2`, `20.0` in swing; `0.012`, `0.035`, `1.6`, `2.0`, `20.0` in intraday).
- Accept optional `cfg: BotConfig | None = None` in `check_and_close_triggered_trades`, `calculate_swing_levels` / `calculate_intraday_levels`, and `execute_buy_with_risk_guard` (defaulting to `get_config()`).
- Wire Swing time exit to `days_open >= (cfg.max_hold_hours / 24.0)` (336 / 24 = 14.0 days exact; keep `"TIME_EXIT_14D"` label unchanged to preserve behavior).
- Wire Intraday time exit to `hours_open >= cfg.max_hold_hours` (keep `"TIME_EXIT_48H"` label unchanged).
- Wire `min_trade_usdt` to `cfg.min_trade_usdt`.
- Keep exact sizing math unchanged (no portfolio cap enforcement yet; no fee/slippage added to swing).

### C. `llm_client.py` (Both Bots)
- Remove unused `import os`.
- Remove duplicate module-level model lists (`AGENT1_NEWS_MODELS`, `AGENT2_ANALYST_MODELS`, `AGENT3_REFLECT_MODELS`, `AGENT4_DECISION_MODELS`, `EMBEDDING_MODELS`).
- Accept optional `cfg: BotConfig | None = None` in `get_client`, `call_agent_json`, and `get_embedding`, defaulting to `get_config()`.
- Pass `cfg=cfg` into `ensure_llm_proxy(cfg=cfg)`.
- Default `model_list` in `call_agent_json` to `list(cfg.agent2_models)`; iterate `cfg.embedding_models` in `get_embedding`.
- Check installed `google.genai.types.HttpOptions` locally before touching `llm_timeout_sec`; if unsupported or ambiguous, leave `llm_timeout_sec` labeled `(declared, not enforced)` for Stage 4.2. Do NOT change retry/fallback behavior.

### D. `proxy_manager.py` (Both Bots)
- Remove hardcoded `BOT_PROXY_PORT = 18088` constant.
- Remove direct `os.getenv("LLM_PROXY", ...)`, `os.getenv("PROXIES_DIR", ...)`, `os.getenv("XRAY_EXE_PATH", ...)` reads.
- Remove hardcoded `timeout=6` in `_can_reach_google` and hardcoded `"D:\\crypto_proxies"` in the error message.
- Accept `cfg: BotConfig | None = None` in `ensure_llm_proxy(cfg=cfg)`, pass `timeout_sec=cfg.proxy_check_timeout_sec` to `_can_reach_google`, and pass `port=cfg.bot_proxy_port` to `_prepare_temp_config`.
- Use `cfg.llm_proxy`, `str(cfg.proxies_dir)`, `str(cfg.xray_exe_path)`.
- Do NOT add port-collision check, per-bot `_active_xray.json`, or file locks (those are Stage `0.4`).

### E. `market_data.py` (Both Bots)
- **Swing (`D:\crypto_ai_bot\market_data.py`):**
  - Accept optional `cfg: BotConfig | None = None` in `fetch_ohlcv_df`, `fetch_fear_and_greed`, and `fetch_crypto_news`.
  - Wire CCXT timeout to `int(cfg.market_data_timeout_sec * 1000)` (was hardcoded `10000`).
  - Wire Fear & Greed and RSS timeouts to `cfg.news_timeout_sec` (were hardcoded `8` and `12`).
- **Intraday (`D:\crypto_intraday_bot\market_data.py`):**
  - **Delete the unused leftover `cache_file = "news_cache.json"` at module level (line 14).**
  - **Delete hardcoded `NEWS_CACHE_TTL_SECONDS = 90 * 60` (line 15)** and use `cfg.news_cache_ttl_sec`.
  - **Remove the 2 exact shadowed duplicate pairs** of `_fetch_binance_vision` and `_fetch_kucoin_direct` (keep 1 clean definition of each, identical logic, timeout wired to `cfg.market_data_timeout_sec`).
  - Move `from config import get_config` from inside `fetch_cached_news_and_fng` to module level.
  - Accept optional `cfg: BotConfig | None = None` in `_fetch_binance_vision`, `_fetch_kucoin_direct`, `fetch_ohlcv_df`, `fetch_intraday_snapshot`, and `fetch_cached_news_and_fng`.
  - Wire Fear & Greed and RSS timeouts to `cfg.news_timeout_sec` (were hardcoded `8` and `10`).
  - Do NOT alter indicator math, closed-candle handling (Stage 1.3/1.4), or empty-cache TTL logic (Stage 5.3).

### F. `paper_db.py` (Both Bots)
- Accept optional `cfg: BotConfig | None = None` in `get_conn` and all DB functions (`init_db`, `get_wallet_balance`, `get_open_trades`, `get_closed_trades_needing_reflection`, `get_total_equity`, `open_paper_trade`, `close_paper_trade`, `update_trade_lesson`, `log_decision`, `search_similar_memories`).
- Wire SQLite busy timeout:
  - `sqlite3.connect(str(cfg.database_path), timeout=cfg.sqlite_busy_timeout_ms / 1000.0)`
  - `conn.execute(f"PRAGMA busy_timeout = {int(cfg.sqlite_busy_timeout_ms)}")`
  - (Do NOT enable WAL or change schema — that is Stage `1.2`.)
- `init_db(initial_balance_usdt: float | None = None, cfg: BotConfig | None = None)` defaults `initial_balance_usdt` to `cfg.initial_balance_usdt`.
- **Intraday only:** Remove hardcoded `EXCHANGE_FEE_RATE = 0.001`. Wire entry fee in `open_paper_trade` to `cfg.buy_fee_rate`, and exit fee in `close_paper_trade` and liquidation estimate in `get_total_equity` to `cfg.sell_fee_rate`. (Default behavior unchanged since both default to `0.001`.)
- Keep `cfg.assert_safe_database_path()` inside `get_conn()`.

### G. Entry Scripts, Scheduler & `.env.example` (Both Bots)
- **`D:\crypto_ai_bot\run_bot.py`:**
  - Remove hardcoded `SYMBOLS`.
  - Load `cfg = get_config()` once in `main()`, print `cfg.format_effective_config()`, pass `cfg` through all calls.
  - Use `cfg.symbols`, `cfg.analysis_timeframe`, `cfg.agent1_models`, `cfg.agent2_models`, `cfg.agent3_models`, `cfg.agent4_models`.
- **`D:\crypto_intraday_bot\run_intraday.py`:**
  - Remove hardcoded `SYMBOLS`.
  - Load `cfg = get_config()` once in `main()`, print `cfg.format_effective_config()`, pass `cfg` through all calls.
  - Use `cfg.symbols`, `cfg.agent1_models`, `cfg.agent2_models`, `cfg.agent3_models`, `cfg.agent4_models`.
- **`D:\crypto_ai_bot\run_phase1.py`:**
  - Wire minimally to `cfg = get_config()` (`cfg.symbols`, `cfg.initial_balance_usdt`, `cfg.analysis_timeframe`, `cfg.agent1_models`, pass `cfg` to calls) so no duplicate hardcoded constants remain. Keep `phase1_report.json` output path unchanged for compatibility.
- **`D:\crypto_intraday_bot\scheduler_15m.py`:**
  - Remove hardcoded `INTERVAL_MINUTES = 15`.
  - Load `cfg = get_config()` once, print `cfg.format_effective_config()` (or safe summary header), and sleep `cfg.scheduler_interval_minutes * 60`.
  - Do NOT add child timeouts, absolute path rework, or locks (Stage `0.4`).
- **Both `.env.example` files:**
  - Document new fields (`SL_ATR_MULTIPLIER`, `LLM_PROXY`, `AGENT1_MODELS`..`AGENT4_MODELS`, `EMBEDDING_MODELS`, and for intraday `NEWS_CACHE_TTL_SECONDS`, `SCHEDULER_INTERVAL_MINUTES`) matching defaults in `config.py`, with a clear note on unenforced settings and `LIVE` disabled.

---

## 6. Current State Facts (`D:\PROJECT_STATE.md`)
- Python 3.13.1 at `D:\crypto_ai_bot\venv\Scripts\python.exe`.
- Swing DB: `trades=0`, `wallet=1`, `decision_logs=2` (`D:\crypto_ai_bot\bot_data.db`).
- Intraday DB: `trades=0`, `wallet=1`, `decision_logs=3` (`D:\crypto_intraday_bot\bot_data.db`).
- Baseline backup: `D:\crypto_backups\baseline_0_1\` (read-only).
- Do NOT run both bots concurrently until Stage `0.4` completes.

---

## 7. Builder Handoff Checklist
When reporting completion in `#Crypto-Bots-Team`:
1. List every modified file (confirm zero unlisted files touched).
2. Confirm zero `.env`, `D:\crypto_proxies\config.json`, or `bot_data.db` reads/writes.
3. Confirm whether `llm_timeout_sec` was wired or labeled `(declared, not enforced)` (cite local SDK check).
4. List any edge cases, contradictions, or deferred items for later stages (`0.4`, `1.2`, `1.3`, `2.1`, `2.2`, `4.2`).
5. **Do NOT run live LLM/network calls** and **do NOT modify `D:\PROJECT_STATE.md` or `D:\crypto_project_roadmap.md`**.
