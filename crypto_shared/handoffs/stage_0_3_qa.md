# Stage 0.3 QA Report — Offline Test Harness and Kill Switch

**Owner:** `QA-Auditor`
**Stage:** `0.3` (Offline Test Harness and Kill Switch)
**Date (UTC):** `2026-12-29`
**Mode:** `TEST` only (`0` LLM tokens, `0` non-loopback network calls via `OfflineGuard` kill switch; host network adapter was left enabled for the local runtime)

---

## 1. Files Modified / Created (Stage 0.3 Scope Only)

| File | Action | Purpose |
|---|---|---|
| `D:\crypto_shared\tests\harness\__init__.py` | Updated | Raw docstring to eliminate `\c` `SyntaxWarning`. |
| `D:\crypto_shared\tests\harness\kill_switch.py` | Fixed | Descriptor-safe plain wrappers on `socket.socket.connect`/`connect_ex`, URI-aware real PAPER DB blocking, default `.env` read blocking (`builtins.open` + `io.open`), DNS (`getaddrinfo`, `gethostbyname`, `gethostbyname_ex`) & `subprocess.Popen` blocking, and `assert_blocked`/`assert_allowed` re-resolution inside active `OfflineGuard`. |
| `D:\crypto_shared\tests\harness\clock.py` | Fixed | Added `@contextlib.contextmanager` to `patch_module_datetime` and clean nested `_StubDatetime` restoration. |
| `D:\crypto_shared\tests\harness\fake_llm.py` | Fixed | Accepted both `config=` and `cfg=` keyword arguments in `FakeLLMClient.embed_content`. |
| `D:\crypto_shared\tests\harness\temp_db.py` | Fixed | Raw docstrings to eliminate `\c` `SyntaxWarning`. |
| `D:\crypto_shared\tests\harness\fixtures.py` | Fixed | Raw docstring to eliminate `\c` `SyntaxWarning`. |
| `D:\crypto_shared\tests\test_stage_0_3.py` | Fixed | Fixed `assert_blocked` callables, `test_loopback_connect_not_blocked` ephemeral loopback listener, `test_patch_config_clock` function identity, `test_intraday_ohlcv_fixtures` assertions, `test_temp_db_isolated_and_cleaned` pre-connect assertion, `swing_code` import + `OVERRIDES`, and raw docstring on `TestTempDB`. |
| `D:\crypto_shared\tests\characterization\test_swing_characterization.py` | Fixed | Raw script strings (`r"""..."""`), `sys.path` and `SYMBOL_SNAPSHOT` injection in `swing_run`, `SWING_OHLCV_1D` import, `TempDB` isolation in `test_levels_and_sizing_record_current_values`, and `update_trade_lesson` on second trade in `test_memory_embedding_overwrite_and_no_symbol_filter`. |
| `D:\crypto_shared\tests\characterization\test_intraday_characterization.py` | Created | Pinned Intraday baseline: `15m`/`1h`/`4h` `_calc_tf_stats` indicators, sizing + SL/TP clamping + N1 (35% cap always binds), 0.1% buy/sell fees + 0 slippage accounting, `evaluate_gatekeeper` triggers + N14 bugs, memory embedding overwrite & missing symbol filter, unclosed connections, and `TIME_EXIT_48H` label. |
| `D:\crypto_shared\handoffs\stage_0_3_qa.md` | Created | This Stage 0.3 QA audit report. |

**Production & Secret Safety Confirmed:**
- Zero files modified in `D:\crypto_ai_bot\`, `D:\crypto_intraday_bot\`, `D:\crypto_proxies\`, `D:\crypto_shared\crypto_core\`, `D:\PROJECT_STATE.md`, or `D:\crypto_project_roadmap.md`.
- `D:\crypto_shared\tests\test_stage_0_2.py` untouched and all 13 Stage `0.2` tests pass.
- Neither `.env` nor `D:\crypto_proxies\config.json` was read.

---

## 2. Summary of Fixes (15 Baseline Failures/Errors + SyntaxWarnings)

1. **`SyntaxWarning` (`\c`, `\t`)**: Converted docstrings and subprocess script literals in `harness\__init__.py`, `harness\temp_db.py`, `harness\fixtures.py`, `test_stage_0_3.py`, and `characterization\test_swing_characterization.py` to raw strings (`r"""..."""`). Verified clean under `-W error::SyntaxWarning`.
2. **`OfflineGuard` socket & function interception (`kill_switch.py`, `test_stage_0_3.py`)**:
   - Replaced bound method `self._guarded_connect` with plain closure functions so `socket.socket` descriptor binding receives `(sock, address)`.
   - Guarded `socket.socket.connect_ex`, `file:` SQLite URIs, and `io.open` alongside `builtins.open` (with `block_env_reads=True` by default).
   - Fixed `assert_blocked`/`assert_allowed` and `test_stage_0_3.py` so `getaddrinfo`, `gethostbyname`, `gethostbyname_ex`, `sqlite3.connect`, and `subprocess.Popen` resolve inside the active `OfflineGuard` (no child process spawned).
   - Updated `test_loopback_connect_not_blocked` to connect to an ephemeral `127.0.0.1:0` listener instead of timing out on port `1`.
3. **`clock.py` & `test_stage_0_3.py`**: Added `@contextlib.contextmanager` to `patch_module_datetime` and used a stable function reference in `test_patch_config_clock`.
4. **`fake_llm.py`**: Updated `FakeLLMClient.embed_content` to accept `cfg=` alongside `config=`.
5. **`test_intraday_ohlcv_fixtures`**: Verified exact timeframe bar steps (`900_000`, `3_600_000`, `14_400_000` ms), 200 rows, valid OHLC bounds, deterministic reloads, and independent close series across `15m`/`1h`/`4h`.
6. **`test_temp_db_isolated_and_cleaned`**: Asserted `not path_a.exists()` before first `sqlite3.connect`, `path_a.exists()` after commit, and cleanup of `.db`, `-wal`, `-shm` on context exit.
7. **`TestLLMClientAuthErrorBehavior`**: Imported `swing_code` and replaced undefined `OVERRIDES` with explicit `TEST` overrides.
8. **`test_swing_characterization.py`**: Fixed `r"""..."""` escaping (which had turned `\tests` into `<TAB>ests`), injected `SYMBOL_SNAPSHOT` and `SWING_OHLCV_1D`, fixed `**env_overrides` forwarding, added `TempDB` isolation to `test_levels_and_sizing_record_current_values`, and populated `lesson_learned` on `trade_id_2` in `test_memory_embedding_overwrite_and_no_symbol_filter`.
9. **`test_intraday_characterization.py`**: Created full Intraday baseline coverage (6 tests) with explicit bug labels (`iloc[-1]`, `EMA50 warm-up`, `N1`, `zero slippage`, `N14`, `embedding overwrite`, `missing symbol filter`, `unclosed connections`).

---

## 3. Section 2.1 Invariants Verification

- **No `LIVE` trading**: Verified (`TEST` mode only; `test_stage_0_2.py` confirms `LIVE` rejected).
- **Windows CMD + pinned venv**: Executed via `D:\crypto_ai_bot\venv\Scripts\python.exe`.
- **No new dependencies**: Only Python standard library and existing venv packages used.
- **TEST never touches PAPER**: Confirmed by `OfflineGuard` (`sqlite3.connect`, `.env` reads) and identical pre/post `bot_data.db` SHA-256 hashes.
- **Zero tokens / zero network**: All LLM and market data paths run against `FakeLLMClient` and local fixtures under `D:\crypto_shared\tests\fixtures\`.
- **UTC / closed-candle / deterministic math / N1 / N2 / N14**: Current production baselines pinned and known bugs explicitly labeled for Phases 1–6.

---

## 4. Database SHA-256 Verification (`certutil -hashfile ... SHA256`)

| Database | Pre-Test SHA-256 | Post-Test SHA-256 | Match |
|---|---|---|---|
| `D:\crypto_ai_bot\bot_data.db` | `e99e12388be3e27e0a20d0fc444654b5d895ca71f5e8bfafd9ad190125a6e77f` | `e99e12388be3e27e0a20d0fc444654b5d895ca71f5e8bfafd9ad190125a6e77f` | **IDENTICAL** |
| `D:\crypto_intraday_bot\bot_data.db` | `4e3569454623b6b89dd9e829f41bb76763d091440f22fac90ea686c3f1d182fc` | `4e3569454623b6b89dd9e829f41bb76763d091440f22fac90ea686c3f1d182fc` | **IDENTICAL** |

---

## 5. Exact CMD Test Output (61/61 Passed)

Command:
```cmd
D:\crypto_ai_bot\venv\Scripts\python.exe -m unittest discover -s D:\crypto_shared\tests -v
```

Output:
```text
test_accounting_0_1_pct_fee_zero_slippage (characterization.test_intraday_characterization.TestIntradayCharacterization.test_accounting_0_1_pct_fee_zero_slippage) ... ok
test_gatekeeper_current_triggers_and_n14_bugs (characterization.test_intraday_characterization.TestIntradayCharacterization.test_gatekeeper_current_triggers_and_n14_bugs) ... ok
test_indicators_15m_1h_4h_record_current_values (characterization.test_intraday_characterization.TestIntradayCharacterization.test_indicators_15m_1h_4h_record_current_values) ... ok
test_levels_and_sizing_n1_cap_always_binds (characterization.test_intraday_characterization.TestIntradayCharacterization.test_levels_and_sizing_n1_cap_always_binds) ... ok
test_memory_embedding_overwrite_and_no_symbol_filter (characterization.test_intraday_characterization.TestIntradayCharacterization.test_memory_embedding_overwrite_and_no_symbol_filter) ... ok
test_unclosed_connections_and_time_exit_label (characterization.test_intraday_characterization.TestIntradayCharacterization.test_unclosed_connections_and_time_exit_label) ... ok
test_accounting_fees_omitted (characterization.test_swing_characterization.TestSwingCharacterization.test_accounting_fees_omitted) ... ok
test_indicators_record_current_values (characterization.test_swing_characterization.TestSwingCharacterization.test_indicators_record_current_values) ... ok
test_levels_and_sizing_record_current_values (characterization.test_swing_characterization.TestSwingCharacterization.test_levels_and_sizing_record_current_values) ... ok
test_memory_embedding_overwrite_and_no_symbol_filter (characterization.test_swing_characterization.TestSwingCharacterization.test_memory_embedding_overwrite_and_no_symbol_filter) ... ok
test_time_exit_label (characterization.test_swing_characterization.TestSwingCharacterization.test_time_exit_label) ... ok
test_unclosed_connections (characterization.test_swing_characterization.TestSwingCharacterization.test_unclosed_connections) ... ok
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
test_fixed_clock_advance (test_stage_0_3.TestClock.test_fixed_clock_advance) ... ok
test_patch_config_clock (test_stage_0_3.TestClock.test_patch_config_clock) ... ok
test_patch_module_datetime (test_stage_0_3.TestClock.test_patch_module_datetime) ... ok
test_429_outcome (test_stage_0_3.TestFakeLLM.test_429_outcome) ... ok
test_503_outcome (test_stage_0_3.TestFakeLLM.test_503_outcome) ... ok
test_all_outcomes_are_documented (test_stage_0_3.TestFakeLLM.test_all_outcomes_are_documented) ... ok
test_auth_error_outcome (test_stage_0_3.TestFakeLLM.test_auth_error_outcome) ... ok
test_empty_outcome (test_stage_0_3.TestFakeLLM.test_empty_outcome) ... ok
test_fake_embeddings_deterministic (test_stage_0_3.TestFakeLLM.test_fake_embeddings_deterministic) ... ok
test_malformed_outcome (test_stage_0_3.TestFakeLLM.test_malformed_outcome) ... ok
test_script_exhaustion_defaults_to_valid (test_stage_0_3.TestFakeLLM.test_script_exhaustion_defaults_to_valid) ... ok
test_timeout_outcome (test_stage_0_3.TestFakeLLM.test_timeout_outcome) ... ok
test_valid_outcome (test_stage_0_3.TestFakeLLM.test_valid_outcome) ... ok
test_fear_and_greed_fixture (test_stage_0_3.TestFixtures.test_fear_and_greed_fixture) ... ok
test_fixture_files_exist (test_stage_0_3.TestFixtures.test_fixture_files_exist) ... ok
test_intraday_ohlcv_fixtures (test_stage_0_3.TestFixtures.test_intraday_ohlcv_fixtures) ... ok
test_rss_fixture (test_stage_0_3.TestFixtures.test_rss_fixture) ... ok
test_swing_ohlcv_fixture (test_stage_0_3.TestFixtures.test_swing_ohlcv_fixture) ... ok
test_dotenv_read_blocked (test_stage_0_3.TestKillSwitchDotenv.test_dotenv_read_blocked) ... ok
test_create_connection_blocked (test_stage_0_3.TestKillSwitchNetwork.test_create_connection_blocked) ... ok
test_getaddrinfo_blocked (test_stage_0_3.TestKillSwitchNetwork.test_getaddrinfo_blocked) ... ok
test_gethostbyname_blocked (test_stage_0_3.TestKillSwitchNetwork.test_gethostbyname_blocked) ... ok
test_gethostbyname_ex_blocked (test_stage_0_3.TestKillSwitchNetwork.test_gethostbyname_ex_blocked) ... ok
test_localhost_dns_allowed (test_stage_0_3.TestKillSwitchNetwork.test_localhost_dns_allowed) ... ok
test_loopback_connect_not_blocked (test_stage_0_3.TestKillSwitchNetwork.test_loopback_connect_not_blocked) ... ok
test_non_loopback_connect_blocked (test_stage_0_3.TestKillSwitchNetwork.test_non_loopback_connect_blocked) ... ok
test_in_memory_db_allowed (test_stage_0_3.TestKillSwitchPaperDB.test_in_memory_db_allowed) ... ok
test_real_paper_db_connect_blocked (test_stage_0_3.TestKillSwitchPaperDB.test_real_paper_db_connect_blocked) ... ok
test_temp_db_connect_allowed (test_stage_0_3.TestKillSwitchPaperDB.test_temp_db_connect_allowed) ... ok
test_controlled_subprocess_allowed_outside_guard (test_stage_0_3.TestKillSwitchProcess.test_controlled_subprocess_allowed_outside_guard)
Harness subprocesses are launched only when no guard is active. ... ok
test_subprocess_popen_blocked_under_guard (test_stage_0_3.TestKillSwitchProcess.test_subprocess_popen_blocked_under_guard) ... ok
test_auth_error_loops_over_models_with_sleep (test_stage_0_3.TestLLMClientAuthErrorBehavior.test_auth_error_loops_over_models_with_sleep) ... ok
test_intraday_subprocess_runs_code (test_stage_0_3.TestSubprocessRunner.test_intraday_subprocess_runs_code) ... ok
test_swing_subprocess_runs_code (test_stage_0_3.TestSubprocessRunner.test_swing_subprocess_runs_code) ... ok
test_temp_db_isolated_and_cleaned (test_stage_0_3.TestTempDB.test_temp_db_isolated_and_cleaned) ... ok
test_temp_db_root_precedence (test_stage_0_3.TestTempDB.test_temp_db_root_precedence) ... ok

----------------------------------------------------------------------
Ran 61 tests in 53.267s

OK
```

Also verified with `-W error::SyntaxWarning`: `Ran 61 tests in 50.989s — OK` (zero warnings).

**VERDICT: PASS**
