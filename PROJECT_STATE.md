# PROJECT STATE — Crypto AI Trading Bots

**Last Updated:** Stage 1.1 Closed (2026-12-30)
**Mode:** PAPER ONLY (`LIVE` strictly disabled at config load)

## 1. Environment & Paths
- **Python:** 3.13.1 (`D:\crypto_ai_bot\venv\Scripts\python.exe` on Owner's Windows PC; CI uses `windows-latest` Python 3.13)
- **Swing Bot:** `D:\crypto_ai_bot` (Entry: `run_bot.py`; legacy `run_phase1.py` moved to backup in `0.5`)
- **Intraday Bot:** `D:\crypto_intraday_bot` (Entry: `scheduler_15m.py` -> `run_intraday.py`)
- **Shared Folder:** `D:\crypto_shared\` (`crypto_core\`, `docs\`, `handoffs\`, `tests\`)
- **Disposable Test Output:** `D:\crypto_tests\temp_db\` and `D:\crypto_tests\reports\` (CI/Linux automatically falls back to `<tempdir>\crypto_tests\`)
- **Portable Path Resolution (Stage 1.1 Wrap-Up):** `crypto_core/paths.py` provides `is_canonical_windows_layout()`, `resolve_workspace_root()`, `resolve_default_test_root()`, and `resolve_default_proxies_dir()`. When `D:\crypto_ai_bot` exists on the Owner's Windows PC, exact `D:\` defaults are preserved; otherwise (GitHub Actions `D:\a\...` or Linux) it resolves `CRYPTO_WORKSPACE_ROOT` or the repository root and uses disposable temp paths. `crypto_core/locking.py` preserves Win32 `LockFileEx`/`UnlockFileEx` + `msvcrt.locking` on Windows (`os.name == "nt"`) with an OS-guarded `fcntl.flock` fallback on POSIX.
- **Testing & Harness (Stage 0.3–1.1):** Offline zero-token `unittest` suite under `crypto_shared/tests/` (`86` tests total; local-only backup assertions in `test_stage_0_2.py` and `test_stage_0_5.py` skip gracefully when excluded backup artifacts are absent in CI). Includes `OfflineGuard` kill switch (`harness/kill_switch.py`), `FakeLLMClient` (`harness/fake_llm.py`), `FixedClock` (`harness/clock.py`), `TempDB` (`harness/temp_db.py`), isolated `subprocess_runner.py`, deterministic fixtures (`tests/fixtures/`), Swing/Intraday characterization suites (`tests/characterization/`), and Stage 1.1 domain contract tests (`test_stage_1_1.py`).
- **Proxies:** `D:\crypto_proxies` (`xray.exe`, `config.json`; per-bot `_active_xray.json` in each bot folder in `PAPER` mode, isolated under `test_root_dir` in `TEST` mode; Swing port `18088`, Intraday port `18098`)
- **Backups:**
  - `D:\crypto_backups\baseline_0_1\` (read-only baseline; copies verified `PRAGMA integrity_check;` = `ok`)
  - `D:\crypto_backups\stage_0_2\` (Stage 0.2 snapshot confirmed by Owner)
  - `D:\crypto_backups\stage_0_3\` (Stage 0.3 snapshot: code, configs without `.env`, tests, harness, fixtures, characterization, handoffs)
  - `D:\crypto_backups\stage_0_4\` (Stage 0.4 snapshot: port separation, per-bot Xray config, port/child checks, Win32 file locks, scheduler timeout/cwd, safe reflection; 69/69 tests)
  - `D:\crypto_backups\stage_0_5\` (Stage 0.5 snapshot: `crypto_core\` + `crypto_shared.pth` + thin wrappers + `deprecated\run_phase1.py`; 76/76 tests)
- **Shared Core (`0.5` + `1.1`):** `crypto_shared/crypto_core/` (`atomic_io.py`, `clock.py`, `config.py`, `locking.py`, `llm_transport.py`, `paths.py`, `profiles.py`, `proxy.py`, and `domain/`), resolved via `crypto_shared.pth` (or `PYTHONPATH` fallback in non-canonical runners). Both bots' `config.py`, `llm_client.py`, and `proxy_manager.py` are thin wrappers; `GEMINI_API_KEY` is required only before AI calls. (`paper_db.py`, `market_data.py`, `risk_engine.py` remain in bots until Phases 1–2.)
  - `get_config()` caches config once per process; `load_config(overrides=..., env_file=...)` validates without mutating the singleton.
  - `TEST` mode skips `.env` completely; rejects `LIVE`, wrong `BOT_TYPE`, cross-bot `DATABASE_PATH`, invalid `TEST_ROOT_DIR` (drive root / ancestor / bot folder), `inf`, `-inf`, and `NaN`.
  - Startup summary masks `GEMINI_API_KEY` (`<set>`/`<unset>`) and `LLM_PROXY` (`<unset>`/`<set> (masked)`/`<set> (credentials masked)`).
  - `llm_timeout_sec` IS enforced (milliseconds via `google-genai` 3.11.0 `HttpOptions.timeout`).
  - Labeled `(declared, not enforced)`: `max_portfolio_risk_pct`, `entry_slippage_rate`, `exit_slippage_rate`, `sl_slippage_rate`, `stress_slippage_rate` (both bots), plus `buy_fee_rate` and `sell_fee_rate` (Swing only; Intraday applies them in `paper_db.py`).

## 2. Approved Owner Decisions (D1–D6)
| ID | Decision | Approved Default | Enforcement Stage |
|---|---|---|---|
| D1 | Swing portfolio cap (N2) | Keep 2%; second position uses only leftover budget | Stage `2.2` (declared, not enforced in `0.2`) |
| D2 | Intraday inert risk setting (N1) | Keep 35% cap and 1.5% ceiling; report binding constraint per trade | Stage `2.2` |
| D3 | Minimum net reward-to-risk to enter | 1.3 intraday, 1.7 swing | Stage `2.2` |
| D4 | Minimum confidence for AI `CLOSE` | 65 swing, 68 intraday | Stage `2.4` |
| D5 | Model IDs in config | Unverified; verify against account model list | Stage `4.1` |
| D6 | Version control | Use Git if installable; otherwise per-stage folder snapshots | Ongoing |

## 3. Current Database State (SQLite: `bot_data.db`)
- **Swing DB (`D:\crypto_ai_bot\bot_data.db`):** `trades`: 0, `wallet`: 1, `decision_logs`: 2
  - SHA-256 (verified Stage 0.3 close): `e99e12388be3e27e0a20d0fc444654b5d895ca71f5e8bfafd9ad190125a6e77f`
  - `trades` columns: `id, symbol, side, status, entry_price, qty, stop_loss, take_profit, exit_price, pnl_usdt, pnl_pct, entry_reason, market_snapshot_json, lesson_learned, opened_at, closed_at, embedding_json, close_reason`
- **Intraday DB (`D:\crypto_intraday_bot\bot_data.db`):** `trades`: 0, `wallet`: 1, `decision_logs`: 3
  - SHA-256 (verified Stage 0.3 close): `4e3569454623b6b89dd9e829f41bb76763d091440f22fac90ea686c3f1d182fc`
  - `trades` columns: `id, symbol, status, entry_price, entry_cost_usdt, qty, stop_loss, take_profit, exit_price, pnl_usdt, pnl_pct, fees_paid_usdt, entry_reason, market_snapshot_json, lesson_learned, opened_at, closed_at, embedding_json, close_reason`
- **Baseline Backup Copies (`D:\crypto_backups\baseline_0_1\`):** Verified via temp copies under `D:\crypto_tests\temp_db\`; both pass `PRAGMA integrity_check;` (`[('ok',)]`) with matching row counts.

## 4. Architecture Summary
- **Swing:** CCXT (`kucoin, okx, gate, bybit, binance`) `1d` candles -> EMA20/50, RSI14, ATR14 -> Agent 1 (News) -> Agent 2 (Structure) -> Agent 3 (Memory Embedding) -> Agent 4 (Decision) -> Risk Engine (`2%` risk, `4-12%` SL, `1.8x` ATR, `2.2x` RR, `336h`/`14d` max hold, `65%` min conf, `$20` min trade, `0%` fee applied in `paper_db.py`).
- **Intraday:** Direct REST (`kucoin_direct`, `binance_vision`) `15m/1h/4h` candles -> Gatekeeper -> cached RSS (`NEWS_CACHE_TTL_SECONDS`, default `5400s`) -> Agent 1 -> Agent 2 (+ `weak_no_trade` filter) -> Agent 3 -> Agent 4 -> Risk Engine (`1.5%` risk, `1.2-3.5%` SL, `1.6x` ATR, `2.0x` RR, `48h` max hold, `68%` min conf, `$20` min trade, `0.1%` buy/sell fee wired from config).
- **Proxy Port (Stage 0.4):** Swing defaults to `BOT_PROXY_PORT=18088`, Intraday defaults to `BOT_PROXY_PORT=18098`; temp Xray config is per bot (`<bot_dir>\_active_xray.json` in `PAPER`, isolated in `TEST`); port occupancy and child-alive checks enforced.
- **Process Locks & Scheduler (Stage 0.4):** Win32 `LockFileEx` per bot + scheduler (`run_bot.py`, `run_phase1.py`, `run_intraday.py`, `scheduler_15m.py`) with OS-guarded POSIX fallback; `scheduler_15m.py` uses absolute paths, bot `cwd`, and `SCHEDULER_CHILD_TIMEOUT_SEC` (default `600s`); reflection failures log and skip without crashing the cycle.
- **Domain Contracts (Stage 1.1):** Canonical immutable Pydantic v2 contracts under `crypto_core/domain/` (`Candle`, `TimeframeFeatures`, `Snapshot`, `TradeDecision`, `CostModel`, `RiskVerdict`, `OrderIntent`, `Position`, `ExitEvent`, `CycleRecord`) and `crypto_shared/CONTRACTS.md`, enforcing UTC timestamps, finite floats, strict fields, versioning, and one-way state machines (`OPEN -> CLOSED`, `CREATED -> FILLED|REJECTED|EXPIRED`).

## 5. Known Open Issues & Deferred Observations
- **Resolved in 0.2:** Hardcoded constants removed and wired to `config.py`; `TEST` `.env` leak, cross-bot DB path, and `TEST_ROOT_DIR` escapes closed; duplicate Intraday fetchers and unused `cache_file` removed; `llm_timeout_sec` applied via SDK `HttpOptions.timeout` (ms); config cached once per process.
- **Resolved in 0.4:** Xray port `18088`/`18098` & per-bot `_active_xray.json` separation; port occupancy + our-child-alive checks; Win32 OS file locks (`LockFileEx`) per bot & scheduler; `scheduler_15m.py` absolute paths, `cwd`, and `600s` child timeout; reflection failures logged and skipped without crashing cycle.
- **Resolved in 1.1:** Legacy `market_snapshot` substring removed from `Snapshot` docstring in `crypto_core/domain/market.py`; path resolution and test suites made portable between Owner's Windows PC (`D:\`) and CI/Linux runners; local-only backup assertions skip gracefully when absent.
- **P0 (tracked for 1.2–2.5):** No Candle Replay (spot price only); uses unclosed `iloc[-1]` bar; no slippage & missing Swing fees; no portfolio total risk cap; no SQLite WAL/transactional atomicity; `run_bot.py` has no scheduler.
- **P1 (tracked for 1.2–6.3):** Reflection overwrites entry `embedding_json`; entry embedding mixes 3 symbols & retrieval lacks symbol filter; Gatekeeper wakes all agents whenever `open_trades` > 0 or on overbought without position; Agent 1 biases Agent 2; no AI news cache; `llm_client.py` sleeps 1s and falls back immediately without backoff/circuit breaker; minimal `decision_logs`; `paper_db.py` does not explicitly call `conn.close()` on context exit (`1.2`).
- **P2 (tracked for 1.2–1.3):** Diverged `trades` schemas & function signatures between Swing and Intraday; Intraday `market_data.py` retains unused baseline `ccxt` helpers (`import ccxt`, `_CACHED_EXCHANGE`, `_EXCHANGE_INSTANCES`, `_get_exchange_order()`).

## 6. Roadmap Progress
- [x] 0.1 Architecture Audit & Backup (Verified via temp copies in `0.2`)
- [x] 0.2 Configuration Wiring Completion (QA `VERDICT: PASS`, 13/13 offline tests, backed up to `D:\crypto_backups\stage_0_2\`)
- [x] 0.3 Offline Test Harness and Kill Switch (QA `VERDICT: PASS`, 61/61 offline tests, 0 SyntaxWarnings, backed up to `D:\crypto_backups\stage_0_3\`)
- [x] 0.4 Operational Safety Hotfixes (69/69 offline tests, 0 SyntaxWarnings, backed up to `D:\crypto_backups\stage_0_4\`)
- [x] 0.5 Shared Core Extraction (76/76 offline tests, 0 SyntaxWarnings, `crypto_core\` + `.pth`, backed up to `D:\crypto_backups\stage_0_5\`)
- [x] 1.1 Domain Contracts and Versioning (`crypto_core/domain/` + `CONTRACTS.md` + portable path/CI wrap-up; Stage 1.2 NOT started)
- [ ] 1.2 Unified Schema, Migrations and Repository (Next)
