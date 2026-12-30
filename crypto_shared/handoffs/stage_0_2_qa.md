# Stage 0.2 QA Audit Report — Configuration Wiring Completion

**Auditor:** `@QA-Auditor`
**Builder:** `@Quant-Core-Dev`
**Brief:** `D:\crypto_shared\handoffs\stage_0_2_brief.md`
**Test Suite:** `D:\crypto_shared\tests\test_stage_0_2.py`
**Runtime:** Windows CMD, `D:\crypto_ai_bot\venv\Scripts\python.exe` (Python 3.13.1, 0 LLM tokens, 0 external network calls)
**Verdict:** `VERDICT: PASS`

---

## 1. Pre/Post `bot_data.db` SHA-256 Integrity Hashes

Computed via Windows CMD `certutil -hashfile ... SHA256` before and after running the full `unittest` suite:

| File | Pre-Test SHA-256 | Post-Test SHA-256 | Match |
|---|---|---|---|
| `D:\crypto_ai_bot\bot_data.db` | `e99e12388be3e27e0a20d0fc444654b5d895ca71f5e8bfafd9ad190125a6e77f` | `e99e12388be3e27e0a20d0fc444654b5d895ca71f5e8bfafd9ad190125a6e77f` | IDENTICAL |
| `D:\crypto_intraday_bot\bot_data.db` | `4e3569454623b6b89dd9e829f41bb76763d091440f22fac90ea686c3f1d182fc` | `4e3569454623b6b89dd9e829f41bb76763d091440f22fac90ea686c3f1d182fc` | IDENTICAL |

---

## 2. Baseline 0.1 Backup Integrity Check (`D:\crypto_tests\temp_db\`)

Originals in `D:\crypto_backups\baseline_0_1\` were never opened in place. Copies under `D:\crypto_tests\temp_db\` passed `PRAGMA integrity_check;` and row-count checks:

| Backup Copy (`D:\crypto_tests\temp_db\...`) | `PRAGMA integrity_check;` | `trades` | `wallet` | `decision_logs` |
|---|---|---|---|---|
| `swing_bot_data.sqlite.bak` | `[('ok',)]` | `0` | `1` | `2` |
| `intraday_bot_data.sqlite.bak` | `[('ok',)]` | `0` | `1` | `3` |

---

## 3. Scope, Static & Invariant Audit

1. **Allowed Files Only (18/18 verified by directory timestamps & inspection):**
   - `D:\crypto_ai_bot\`: `config.py`, `risk_engine.py`, `llm_client.py`, `proxy_manager.py`, `market_data.py`, `paper_db.py`, `run_bot.py`, `run_phase1.py`, `.env.example`.
   - `D:\crypto_intraday_bot\`: `config.py`, `risk_engine.py`, `llm_client.py`, `proxy_manager.py`, `market_data.py`, `paper_db.py`, `run_intraday.py`, `scheduler_15m.py`, `.env.example`.
   - Real `.env` files, `D:\crypto_proxies\config.json`, `bot_data.db` files, `D:\PROJECT_STATE.md`, and `D:\crypto_project_roadmap.md` were NOT read or modified.
2. **Duplicate Constants & Dead Code Removed:**
   - AST + source inspection confirmed zero leftover module constants (`MAX_OPEN_POSITIONS`, `RISK_PER_TRADE_PCT`, `MAX_POSITION_PCT`, `MAX_HOLD_DAYS`, `MAX_HOLD_HOURS`, `MIN_CONFIDENCE_TO_BUY`, `AGENT1_NEWS_MODELS`, `EMBEDDING_MODELS`, `BOT_PROXY_PORT`, `EXCHANGE_FEE_RATE`, `NEWS_CACHE_TTL_SECONDS`, `INTERVAL_MINUTES`, `SYMBOLS`, `cache_file = "news_cache.json"`).
   - `D:\crypto_intraday_bot\market_data.py` contains exactly 1 `def _fetch_binance_vision(` and 1 `def _fetch_kucoin_direct(`, with `from config import BotConfig, get_config` at module level.
   - `proxy_manager.py` has zero `os.getenv` reads; `llm_client.py` has zero `import os`; `BOT_PROXY_PORT` default remains `18088` in both bots; `paper_db.py` makes no WAL or schema changes (`journal_mode` remains `delete`).
3. **`google-genai` 3.11.0 `HttpOptions.timeout` SDK Verification:**
   - `D:\crypto_ai_bot\venv\Lib\site-packages\google\genai\types.py` (lines 3182-3183): `timeout: Optional[int]` — `"Timeout for the request in milliseconds."`
   - `D:\crypto_ai_bot\venv\Lib\site-packages\google\genai\_api_client.py` (lines 387-394, 2068, 2081): `get_timeout_in_seconds` divides `timeout / 1000.0` before constructing `HttpRequest(timeout=timeout_in_seconds)`.
   - Both `llm_client.py` files pass `timeout=max(1, int(round(cfg.llm_timeout_sec * 1000)))` into every `types.HttpOptions(...)` call. Therefore `llm_timeout_sec` is genuinely enforced and appropriately excluded from `_UNENFORCED_FIELDS`.
4. **Secret Masking, Unenforced Labels, & `.env.example`:**
   - `format_effective_config()` / `safe_summary()` render `gemini_api_key` strictly as `"<set>"` / `"<unset>"` and `llm_proxy` as `"<unset>"` / `"<set> (masked)"` / `"<set> (credentials masked)"`.
   - `_UNENFORCED_FIELDS` labels `max_portfolio_risk_pct`, `entry_slippage_rate`, `exit_slippage_rate`, `sl_slippage_rate`, `stress_slippage_rate` as `(declared, not enforced)` in both bots, plus `buy_fee_rate` and `sell_fee_rate` in Swing only (Intraday applies them in `paper_db.py`).
   - Both `.env.example` files match `config.py` defaults and document `LIVE` disabled, `TEST` `.env` skip, unenforced items, and D5.

---

## 4. Automated Offline `unittest` Execution Output

All subprocess tests block non-loopback `socket.socket.connect` and `socket.create_connection`, mock external HTTP/CCXT/GenAI/Xray calls, and run under `TRADING_MODE=TEST` using disposable temp paths inside `D:\crypto_tests\temp_db\`.

### Command & Output (`-v`)
```cmd
D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests -v
```
```text
test_baseline_0_1_backup_copies_integrity_and_counts (test_stage_0_2.TestStage02BaselineBackups.test_baseline_0_1_backup_copies_integrity_and_counts) ... ok
test_entry_scripts_import_cleanly_and_wire_cfg (test_stage_0_2.TestStage02BehavioralWiring.test_entry_scripts_import_cleanly_and_wire_cfg) ... ok
test_intraday_paper_db_fees_and_risk_engine_wiring (test_stage_0_2.TestStage02BehavioralWiring.test_intraday_paper_db_fees_and_risk_engine_wiring) ... ok
test_llm_client_and_proxy_manager_wiring_both_bots (test_stage_0_2.TestStage02BehavioralWiring.test_llm_client_and_proxy_manager_wiring_both_bots) ... ok
test_market_data_wiring_both_bots (test_stage_0_2.TestStage02BehavioralWiring.test_market_data_wiring_both_bots) ... ok
test_swing_paper_db_and_risk_engine_wiring (test_stage_0_2.TestStage02BehavioralWiring.test_swing_paper_db_and_risk_engine_wiring) ... ok
test_defaults_and_validation_matrix_both_bots (test_stage_0_2.TestStage02ConfigValidationAndIsolation.test_defaults_and_validation_matrix_both_bots) ... ok
test_singleton_and_reset_config_cache (test_stage_0_2.TestStage02ConfigValidationAndIsolation.test_singleton_and_reset_config_cache) ... ok
test_test_mode_skips_dotenv_and_masks_secrets_and_unenforced_labels (test_stage_0_2.TestStage02ConfigValidationAndIsolation.test_test_mode_skips_dotenv_and_masks_secrets_and_unenforced_labels) ... ok
test_test_root_dir_escapes_and_cross_bot_db_rejected (test_stage_0_2.TestStage02ConfigValidationAndIsolation.test_test_root_dir_escapes_and_cross_bot_db_rejected) ... ok
test_env_examples_match_defaults_and_docs (test_stage_0_2.TestStage02StaticAndScope.test_env_examples_match_defaults_and_docs) ... ok
test_no_duplicate_constants_or_leaks (test_stage_0_2.TestStage02StaticAndScope.test_no_duplicate_constants_or_leaks) ... ok
test_sdk_http_options_timeout_is_milliseconds (test_stage_0_2.TestStage02StaticAndScope.test_sdk_http_options_timeout_is_milliseconds) ... ok

----------------------------------------------------------------------
Ran 13 tests in 29.893s

OK
```

### Standard Discovery Command Output
```cmd
D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests
```
```text
.............
----------------------------------------------------------------------
Ran 13 tests in 27.904s

OK
```

---

## 5. Non-Blocking Observations / Deferred Items (Matches Roadmap)

1. **`paper_db.py` connection closing (`Stage 1.2`):** `with get_conn(cfg) as conn:` commits/rolls back transactions without explicitly calling `conn.close()` on exit (triggering Python `ResourceWarning` if GC has not collected the connection). Expected in Stage 0.2 and scheduled for Stage 1.2.
2. **Legacy compatibility items retained intentionally:** `D:\crypto_intraday_bot\market_data.py` retains unused `import ccxt` / `_CACHED_EXCHANGE` / `_EXCHANGE_INSTANCES` / `_get_exchange_order()` from baseline 0.1, and `D:\crypto_ai_bot\run_phase1.py` retains `phase1_report.json` in `cwd`.
3. **Concurrent bot run (`Stage 0.4`):** Both bots keep `BOT_PROXY_PORT=18088` and shared `_active_xray.json`; do not run concurrently until Stage 0.4.

---

**VERDICT: PASS**
