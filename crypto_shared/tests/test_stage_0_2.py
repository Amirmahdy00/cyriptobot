import ast
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest

from harness.subprocess_runner import INTRADAY_DIR, PYTHON_EXE, SWING_DIR, WORKSPACE_ROOT
from harness.temp_db import TEMP_DB_ROOT

TEST_ROOT = TEMP_DB_ROOT.parent
BACKUP_DIR = Path(r"D:\crypto_backups\baseline_0_1")
CRYPTO_SHARED_DIR = Path(__file__).resolve().parent.parent


def run_in_bot_subprocess(
    bot_dir: Path,
    code: str,
    env_overrides: dict[str, str | None] | None = None,
    cwd: Path | None = None,
) -> dict:
    """Execute Python snippet in an isolated subprocess with non-loopback sockets blocked."""
    preamble = textwrap.dedent(
        f"""
        import json, socket, sys
        if {str(bot_dir)!r} not in sys.path:
            sys.path.insert(0, {str(bot_dir)!r})
        _orig_connect = socket.socket.connect
        def _guarded_connect(self, address):
            host = address[0] if isinstance(address, tuple) and address else str(address)
            if host not in ("127.0.0.1", "::1", "localhost"):
                raise RuntimeError(f"Offline test blocked external network connect to {{address!r}}")
            return _orig_connect(self, address)
        socket.socket.connect = _guarded_connect
        def _guarded_create_connection(address, *args, **kwargs):
            host = address[0] if isinstance(address, tuple) and address else str(address)
            if host not in ("127.0.0.1", "::1", "localhost"):
                raise RuntimeError(f"Offline test blocked create_connection to {{address!r}}")
            raise RuntimeError(f"Offline test blocked loopback create_connection without mock: {{address!r}}")
        socket.create_connection = _guarded_create_connection
        """
    )
    full_script = preamble + "\n" + textwrap.dedent(code)
    env = os.environ.copy()
    env.setdefault("TRADING_MODE", "TEST")
    env.setdefault("TEST_ROOT_DIR", str(TEST_ROOT))
    existing_pp = env.get("PYTHONPATH", "")
    shared_str = str(CRYPTO_SHARED_DIR)
    if shared_str not in existing_pp.split(os.pathsep):
        env["PYTHONPATH"] = f"{shared_str}{os.pathsep}{existing_pp}" if existing_pp else shared_str
    if env_overrides:
        for k, v in env_overrides.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v

    proc = subprocess.run(
        [PYTHON_EXE, "-c", full_script],
        cwd=str(cwd or bot_dir),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Subprocess failed (bot={bot_dir}, rc={proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    for ln in reversed(lines):
        if ln.startswith("RESULT_JSON:"):
            return json.loads(ln[len("RESULT_JSON:"):])
    return {"stdout": proc.stdout, "stderr": proc.stderr}


class TestStage02StaticAndScope(unittest.TestCase):
    def test_no_duplicate_constants_or_leaks(self):
        forbidden_assignments = {
            "MAX_OPEN_POSITIONS",
            "RISK_PER_TRADE_PCT",
            "MAX_POSITION_PCT",
            "MAX_HOLD_DAYS",
            "MAX_HOLD_HOURS",
            "MIN_CONFIDENCE_TO_BUY",
            "AGENT1_NEWS_MODELS",
            "AGENT2_ANALYST_MODELS",
            "AGENT3_REFLECT_MODELS",
            "AGENT4_DECISION_MODELS",
            "EMBEDDING_MODELS",
            "BOT_PROXY_PORT",
            "EXCHANGE_FEE_RATE",
            "NEWS_CACHE_TTL_SECONDS",
            "INTERVAL_MINUTES",
            "SYMBOLS",
            "cache_file",
        }
        bot_files = {
            SWING_DIR: [
                "risk_engine.py",
                "llm_client.py",
                "proxy_manager.py",
                "market_data.py",
                "paper_db.py",
                "run_bot.py",
            ],
            INTRADAY_DIR: [
                "risk_engine.py",
                "llm_client.py",
                "proxy_manager.py",
                "market_data.py",
                "paper_db.py",
                "run_intraday.py",
                "scheduler_15m.py",
            ],
        }
        for bot_dir, rels in bot_files.items():
            for rel in rels:
                src = (bot_dir / rel).read_text(encoding="utf-8")
                tree = ast.parse(src, filename=str(bot_dir / rel))
                for node in tree.body:
                    if isinstance(node, ast.Assign):
                        for tgt in node.targets:
                            if isinstance(tgt, ast.Name):
                                self.assertNotIn(
                                    tgt.id,
                                    forbidden_assignments,
                                    f"Leftover module constant {tgt.id} in {bot_dir / rel}",
                                )

        intraday_md = (INTRADAY_DIR / "market_data.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"^def _fetch_binance_vision\(", intraday_md, re.M)), 1)
        self.assertEqual(len(re.findall(r"^def _fetch_kucoin_direct\(", intraday_md, re.M)), 1)
        self.assertNotIn('cache_file = "news_cache.json"', intraday_md)

        for bot_dir in (SWING_DIR, INTRADAY_DIR):
            pm_src = (bot_dir / "proxy_manager.py").read_text(encoding="utf-8")
            self.assertNotIn("os.getenv", pm_src, f"os.getenv still in {bot_dir / 'proxy_manager.py'}")
            llm_src = (bot_dir / "llm_client.py").read_text(encoding="utf-8")
            llm_tree = ast.parse(llm_src)
            imported = {
                alias.name
                for n in ast.walk(llm_tree)
                if isinstance(n, ast.Import)
                for alias in n.names
            }
            self.assertNotIn("os", imported, f"unused import os in {bot_dir / 'llm_client.py'}")
            db_src = (bot_dir / "paper_db.py").read_text(encoding="utf-8")
            self.assertNotRegex(db_src.upper(), r"\bWAL\b|JOURNAL_MODE", f"WAL must not be enabled in Stage 0.2 ({bot_dir})")

    def test_sdk_http_options_timeout_is_milliseconds(self):
        from google.genai import types
        import inspect

        sig_doc = types.HttpOptions.model_fields["timeout"].description
        self.assertIn("millisecond", sig_doc.lower())
        from google.genai import _api_client

        src = inspect.getsource(_api_client.get_timeout_in_seconds)
        self.assertIn("timeout / 1000.0", src)

    def test_env_examples_match_defaults_and_docs(self):
        for bot_dir, bot_type, expected_port in ((SWING_DIR, "swing", 18088), (INTRADAY_DIR, "intraday", 18098)):
            env_ex = (bot_dir / ".env.example").read_text(encoding="utf-8")
            self.assertIn(f"BOT_TYPE={bot_type}", env_ex)
            self.assertIn(f"BOT_PROXY_PORT={expected_port}", env_ex)
            self.assertIn("LIVE is strictly disabled", env_ex)
            self.assertIn("TEST mode never reads this .env", env_ex)
            self.assertIn("declared, not enforced", env_ex)
            self.assertIn("D5", env_ex)
            self.assertIn("SL_ATR_MULTIPLIER=", env_ex)
            self.assertIn("LLM_PROXY=", env_ex)
            if bot_type == "intraday":
                self.assertIn("NEWS_CACHE_TTL_SECONDS=5400", env_ex)
                self.assertIn("SCHEDULER_INTERVAL_MINUTES=15", env_ex)
                self.assertIn("SCHEDULER_CHILD_TIMEOUT_SEC=600", env_ex)


class TestStage02ConfigValidationAndIsolation(unittest.TestCase):
    def test_defaults_and_validation_matrix_both_bots(self):
        for bot_dir, expected_type, expected_hold, expected_port in (
            (SWING_DIR, "swing", 336, 18088),
            (INTRADAY_DIR, "intraday", 48, 18098),
        ):
            with self.subTest(bot=expected_type):
                res = run_in_bot_subprocess(
                    bot_dir,
                    f"""
                    import json
                    from config import ConfigValidationError, load_config, BotConfig

                    cfg = load_config(overrides={{"TRADING_MODE": "TEST"}})
                    assert cfg.bot_type == {expected_type!r}
                    assert cfg.bot_proxy_port == {expected_port}
                    assert cfg.max_hold_hours == {expected_hold}

                    wrong_type = "intraday" if {expected_type!r} == "swing" else "swing"
                    invalid_cases = [
                        ("LIVE", {{"TRADING_MODE": "LIVE"}}),
                        ("unknown_mode", {{"TRADING_MODE": "STAGING"}}),
                        ("wrong_bot_type", {{"TRADING_MODE": "TEST", "BOT_TYPE": wrong_type}}),
                        ("inf_risk", {{"TRADING_MODE": "TEST", "RISK_PER_TRADE_PCT": "inf"}}),
                        ("neg_inf_sl", {{"TRADING_MODE": "TEST", "SL_ATR_MULTIPLIER": "-inf"}}),
                        ("nan_timeout", {{"TRADING_MODE": "TEST", "LLM_TIMEOUT_SEC": "NaN"}}),
                        ("nan_balance", {{"TRADING_MODE": "TEST", "INITIAL_BALANCE_USDT": "nan"}}),
                        ("zero_balance", {{"TRADING_MODE": "TEST", "INITIAL_BALANCE_USDT": "0"}}),
                        ("zero_min_trade", {{"TRADING_MODE": "TEST", "MIN_TRADE_USDT": "0"}}),
                        ("zero_positions", {{"TRADING_MODE": "TEST", "MAX_OPEN_POSITIONS": "0"}}),
                        ("zero_risk", {{"TRADING_MODE": "TEST", "RISK_PER_TRADE_PCT": "0"}}),
                        ("high_risk", {{"TRADING_MODE": "TEST", "RISK_PER_TRADE_PCT": "0.15"}}),
                        ("port_risk_lt_trade", {{"TRADING_MODE": "TEST", "RISK_PER_TRADE_PCT": "0.05", "MAX_PORTFOLIO_RISK_PCT": "0.02"}}),
                        ("port_risk_gt_25", {{"TRADING_MODE": "TEST", "MAX_PORTFOLIO_RISK_PCT": "0.30"}}),
                        ("max_pos_gt_1", {{"TRADING_MODE": "TEST", "MAX_POSITION_PCT": "1.1"}}),
                        ("sl_min_ge_max", {{"TRADING_MODE": "TEST", "SL_MIN_PCT": "0.05", "SL_MAX_PCT": "0.04"}}),
                        ("sl_max_gt_50", {{"TRADING_MODE": "TEST", "SL_MAX_PCT": "0.55"}}),
                        ("sl_atr_zero", {{"TRADING_MODE": "TEST", "SL_ATR_MULTIPLIER": "0"}}),
                        ("rr_low", {{"TRADING_MODE": "TEST", "RR_MULTIPLIER": "0.4"}}),
                        ("conf_neg", {{"TRADING_MODE": "TEST", "MIN_CONFIDENCE_TO_BUY": "-1"}}),
                        ("conf_gt_100", {{"TRADING_MODE": "TEST", "MIN_CONFIDENCE_TO_BUY": "101"}}),
                        ("hold_zero", {{"TRADING_MODE": "TEST", "MAX_HOLD_HOURS": "0"}}),
                        ("fee_high", {{"TRADING_MODE": "TEST", "BUY_FEE_RATE": "0.06"}}),
                        ("slip_neg", {{"TRADING_MODE": "TEST", "ENTRY_SLIPPAGE_RATE": "-0.01"}}),
                        ("llm_timeout_zero", {{"TRADING_MODE": "TEST", "LLM_TIMEOUT_SEC": "0"}}),
                        ("busy_timeout_zero", {{"TRADING_MODE": "TEST", "SQLITE_BUSY_TIMEOUT_MS": "0"}}),
                        ("port_low", {{"TRADING_MODE": "TEST", "BOT_PROXY_PORT": "80"}}),
                        ("port_high", {{"TRADING_MODE": "TEST", "BOT_PROXY_PORT": "70000"}}),
                        ("empty_symbols_csv", {{"TRADING_MODE": "TEST", "SYMBOLS": ",,,"}}),
                        ("bad_symbol", {{"TRADING_MODE": "TEST", "SYMBOLS": "BTCUSDT"}}),
                    ]
                    if {expected_type!r} == "intraday":
                        invalid_cases.append(("ttl_zero", {{"TRADING_MODE": "TEST", "NEWS_CACHE_TTL_SECONDS": "0"}}))
                        invalid_cases.append(("sched_zero", {{"TRADING_MODE": "TEST", "SCHEDULER_INTERVAL_MINUTES": "0"}}))

                    rejected = []
                    for label, ov in invalid_cases:
                        try:
                            load_config(overrides=ov)
                            raise AssertionError(f"Expected ConfigValidationError for {{label}}")
                        except ConfigValidationError:
                            rejected.append(label)

                    # Also verify empty strategy_version fails validate()
                    from dataclasses import replace
                    try:
                        replace(cfg, strategy_version="").validate()
                        raise AssertionError("Empty strategy_version should fail validate()")
                    except ConfigValidationError:
                        rejected.append("empty_version")

                    print("RESULT_JSON:" + json.dumps({{"rejected_count": len(rejected)}}))
                    """,
                )
                self.assertGreaterEqual(res["rejected_count"], 29)

    def test_test_root_dir_escapes_and_cross_bot_db_rejected(self):
        for bot_dir, other_dir, bot_name in (
            (SWING_DIR, INTRADAY_DIR, "swing"),
            (INTRADAY_DIR, SWING_DIR, "intraday"),
        ):
            with self.subTest(bot=bot_name):
                escape_roots = [str(Path(str(bot_dir)).anchor)]
                if os.name == "nt":
                    for win_root in ("D:\\", "C:\\"):
                        if win_root not in escape_roots:
                            escape_roots.append(win_root)
                outside_db = str(WORKSPACE_ROOT / "crypto_shared" / "outside_test_root.db")
                paper_inside_test_db = str(TEST_ROOT / "paper_inside_test.db")
                res = run_in_bot_subprocess(
                    bot_dir,
                    f"""
                    import json
                    from pathlib import Path
                    from config import ConfigValidationError, load_config

                    escapes = {escape_roots!r} + [
                        {str(bot_dir)!r},
                        {str(other_dir)!r},
                        str(Path({str(bot_dir)!r}).parent),
                        str(Path({str(bot_dir)!r}) / "sub_escape"),
                        str(Path({str(other_dir)!r}) / "sub_escape"),
                    ]
                    for bad_root in escapes:
                        try:
                            load_config(overrides={{"TRADING_MODE": "TEST", "TEST_ROOT_DIR": bad_root}})
                            raise AssertionError(f"TEST_ROOT_DIR escape was not blocked: {{bad_root}}")
                        except ConfigValidationError:
                            pass

                    # Cross-bot DATABASE_PATH rejected in BOTH TEST and PAPER modes
                    cross_cases = [
                        {{"TRADING_MODE": "TEST", "DATABASE_PATH": str(Path({str(other_dir)!r}) / "test.db")}},
                        {{"TRADING_MODE": "PAPER", "DATABASE_PATH": str(Path({str(other_dir)!r}) / "bot_data.db"), "GEMINI_API_KEY": "dummy_key_for_validation_only"}},
                        {{"TRADING_MODE": "TEST", "DATABASE_PATH": str(Path({str(bot_dir)!r}) / "bot_data.db")}},
                        {{"TRADING_MODE": "TEST", "DATABASE_PATH": {outside_db!r}}},
                        {{"TRADING_MODE": "PAPER", "DATABASE_PATH": {paper_inside_test_db!r}, "GEMINI_API_KEY": "dummy_key_for_validation_only"}},
                    ]
                    for ov in cross_cases:
                        try:
                            load_config(overrides=ov)
                            raise AssertionError(f"Unsafe DATABASE_PATH was not blocked: {{ov}}")
                        except ConfigValidationError:
                            pass

                    print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                    """,
                )
                self.assertTrue(res["ok"])

    def test_test_mode_skips_dotenv_and_masks_secrets_and_unenforced_labels(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            fixture_env = Path(tmp) / "fixture.env"
            sentinel_key = "SENTINEL_GEMINI_KEY_SHOULD_NEVER_LEAK_88421"
            sentinel_strat = "SENTINEL_STRATEGY_V999"
            sentinel_proxy_pw = "SUPER_SECRET_PROXY_PASS_7731"
            fixture_env.write_text(
                f"GEMINI_API_KEY={sentinel_key}\n"
                f"STRATEGY_VERSION={sentinel_strat}\n"
                f"LLM_PROXY=http://alice:{sentinel_proxy_pw}@127.0.0.1:9000\n",
                encoding="utf-8",
            )
            for bot_dir, bot_type in ((SWING_DIR, "swing"), (INTRADAY_DIR, "intraday")):
                with self.subTest(bot=bot_type):
                    res = run_in_bot_subprocess(
                        bot_dir,
                        f"""
                        import json, os
                        from config import load_config

                        # 1) TEST via overrides skips fixture .env
                        cfg_ov = load_config(overrides={{"TRADING_MODE": "TEST"}}, env_file={str(fixture_env)!r})
                        summary_ov = cfg_ov.format_effective_config()
                        assert cfg_ov.gemini_api_key == ""
                        assert cfg_ov.strategy_version != {sentinel_strat!r}
                        assert {sentinel_key!r} not in summary_ov
                        assert {sentinel_strat!r} not in summary_ov
                        assert {sentinel_proxy_pw!r} not in summary_ov

                        # 2) TEST via os.environ (no overrides) skips fixture .env
                        os.environ["TRADING_MODE"] = "TEST"
                        cfg_env = load_config(env_file={str(fixture_env)!r})
                        summary_env = cfg_env.format_effective_config()
                        assert cfg_env.gemini_api_key == ""
                        assert cfg_env.strategy_version != {sentinel_strat!r}
                        assert {sentinel_key!r} not in summary_env

                        # 3) PAPER mode reading disposable fixture .env masks secrets completely & labels unenforced fields
                        paper_db_dummy = str(cfg_ov.base_dir / "nonexistent_paper_validation_check.db")
                        cfg_paper = load_config(
                            overrides={{"TRADING_MODE": "PAPER", "DATABASE_PATH": paper_db_dummy}},
                            env_file={str(fixture_env)!r},
                        )
                        paper_summary = cfg_paper.format_effective_config()
                        paper_dict = cfg_paper.safe_summary()
                        assert {sentinel_key!r} not in paper_summary
                        assert "SENTINEL_GEMINI" not in paper_summary
                        assert {sentinel_proxy_pw!r} not in paper_summary
                        assert paper_dict["gemini_api_key"] == "<set>"
                        assert paper_dict["llm_proxy"] == "<set> (credentials masked)"
                        assert "(declared, not enforced)" not in paper_dict["llm_timeout_sec"]
                        for fld in ("max_portfolio_risk_pct", "entry_slippage_rate", "exit_slippage_rate", "sl_slippage_rate", "stress_slippage_rate"):
                            assert "(declared, not enforced)" in paper_dict[fld], fld
                        if {bot_type!r} == "swing":
                            assert "(declared, not enforced)" in paper_dict["buy_fee_rate"]
                            assert "(declared, not enforced)" in paper_dict["sell_fee_rate"]
                        else:
                            assert "(declared, not enforced)" not in paper_dict["buy_fee_rate"]
                            assert "(declared, not enforced)" not in paper_dict["sell_fee_rate"]

                        print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                        """,
                    )
                    self.assertTrue(res["ok"])

    def test_singleton_and_reset_config_cache(self):
        for bot_dir, bot_type in ((SWING_DIR, "swing"), (INTRADAY_DIR, "intraday")):
            with self.subTest(bot=bot_type):
                res = run_in_bot_subprocess(
                    bot_dir,
                    """
                    import json, os
                    from config import get_config, load_config, reset_config_cache

                    reset_config_cache()
                    c1 = get_config()
                    c2 = get_config()
                    assert c1 is c2
                    c3 = load_config(overrides={"TRADING_MODE": "TEST", "INITIAL_BALANCE_USDT": "2500.0"})
                    assert c3 is not c1
                    assert c3.initial_balance_usdt == 2500.0
                    assert get_config() is c1

                    reset_config_cache()
                    os.environ["INITIAL_BALANCE_USDT"] = "3333.0"
                    c4 = get_config()
                    assert c4 is not c1
                    assert c4.initial_balance_usdt == 3333.0
                    print("RESULT_JSON:" + json.dumps({"ok": True}))
                    """,
                )
                self.assertTrue(res["ok"])


class TestStage02BehavioralWiring(unittest.TestCase):
    def test_swing_paper_db_and_risk_engine_wiring(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            db_path = Path(tmp) / "swing_beh.db"
            res = run_in_bot_subprocess(
                SWING_DIR,
                f"""
                import json
                from datetime import datetime, timedelta, timezone
                from config import load_config
                import paper_db
                import risk_engine

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "DATABASE_PATH": {str(db_path)!r},
                    "INITIAL_BALANCE_USDT": "2000.0",
                    "SQLITE_BUSY_TIMEOUT_MS": "1234",
                    "SL_MIN_PCT": "0.05",
                    "SL_MAX_PCT": "0.10",
                    "SL_ATR_MULTIPLIER": "2.0",
                    "RR_MULTIPLIER": "3.0",
                    "MIN_CONFIDENCE_TO_BUY": "80",
                    "MAX_OPEN_POSITIONS": "1",
                    "MAX_POSITION_PCT": "0.25",
                    "RISK_PER_TRADE_PCT": "0.02",
                    "MIN_TRADE_USDT": "50.0",
                    "MAX_HOLD_HOURS": "2",
                    "BUY_FEE_RATE": "0.01",
                    "SELL_FEE_RATE": "0.01",
                }})

                paper_db.init_db(cfg=cfg)
                with paper_db.get_conn(cfg) as conn:
                    busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                    jmode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                assert busy == 1234
                assert jmode.lower() == "delete"
                assert paper_db.get_wallet_balance(cfg=cfg) == 2000.0

                # SL/TP math: atr14=3 => atr*2=6, clamped in [5, 10]; TP = 100 + 6*3 = 118
                sl, tp, sl_pct = risk_engine.calculate_swing_levels(100.0, 3.0, cfg=cfg)
                assert sl == 94.0 and tp == 118.0 and abs(sl_pct - 0.06) < 1e-9

                snap = {{
                    "BTC/USDT": {{"price": 100.0, "atr14": 3.0}},
                    "ETH/USDT": {{"price": 100.0, "atr14": 3.0}},
                }}
                ok_low, msg_low = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 79, "test", snap, None, cfg=cfg)
                assert not ok_low and "80" in msg_low

                ok1, _ = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 80, "test", snap, None, cfg=cfg)
                assert ok1
                # Max open positions = 1 blocks 2nd symbol
                ok2, msg2 = risk_engine.execute_buy_with_risk_guard("ETH/USDT", 90, "test", snap, None, cfg=cfg)
                assert not ok2 and "max open positions (1)" in msg2

                # Swing ignores fees: ideal_alloc = (2000*0.02)/0.06 = 666.67, capped by max_position_pct*2000 = 500.0
                open_tr = paper_db.get_open_trades(cfg=cfg)
                assert len(open_tr) == 1
                assert abs(open_tr[0]["qty"] - 5.0) < 1e-6
                assert paper_db.get_wallet_balance(cfg=cfg) == 1500.0

                # Min trade USDT block test with tiny equity
                cfg_small = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "DATABASE_PATH": {str(Path(tmp) / 'swing_small.db')!r},
                    "INITIAL_BALANCE_USDT": "40.0",
                    "MIN_TRADE_USDT": "50.0",
                }})
                paper_db.init_db(cfg=cfg_small)
                ok_min, _ = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 90, "test", snap, None, cfg=cfg_small)
                assert not ok_min

                # Time exit via cfg.max_hold_hours=2
                old_ts = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
                with paper_db.get_conn(cfg) as conn:
                    conn.execute("UPDATE trades SET opened_at = ? WHERE id = ?", (old_ts, open_tr[0]["id"]))
                    conn.commit()
                closed = risk_engine.check_and_close_triggered_trades(snap, cfg=cfg)
                assert len(closed) == 1 and closed[0]["close_reason"] == "TIME_EXIT_14D"

                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """,
            )
            self.assertTrue(res["ok"])

    def test_intraday_paper_db_fees_and_risk_engine_wiring(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            db_path = Path(tmp) / "intraday_beh.db"
            res = run_in_bot_subprocess(
                INTRADAY_DIR,
                f"""
                import json
                from datetime import datetime, timedelta, timezone
                from config import load_config
                import paper_db
                import risk_engine

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "DATABASE_PATH": {str(db_path)!r},
                    "INITIAL_BALANCE_USDT": "1500.0",
                    "SQLITE_BUSY_TIMEOUT_MS": "2345",
                    "SL_MIN_PCT": "0.02",
                    "SL_MAX_PCT": "0.05",
                    "SL_ATR_MULTIPLIER": "1.5",
                    "RR_MULTIPLIER": "2.5",
                    "MIN_CONFIDENCE_TO_BUY": "75",
                    "MAX_OPEN_POSITIONS": "1",
                    "MAX_POSITION_PCT": "0.20",
                    "RISK_PER_TRADE_PCT": "0.02",
                    "MIN_TRADE_USDT": "30.0",
                    "MAX_HOLD_HOURS": "2",
                    "BUY_FEE_RATE": "0.01",
                    "SELL_FEE_RATE": "0.02",
                }})

                paper_db.init_db(cfg=cfg)
                with paper_db.get_conn(cfg) as conn:
                    busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                    jmode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                assert busy == 2345
                assert jmode.lower() == "delete"
                assert paper_db.get_wallet_balance(cfg=cfg) == 1500.0

                # atr=2 -> atr*1.5=3 -> clamped in [2,5]; tp = 100 + 3*2.5 = 107.5
                sl, tp, sl_pct = risk_engine.calculate_intraday_levels(100.0, 2.0, cfg=cfg)
                assert sl == 97.0 and tp == 107.5 and abs(sl_pct - 0.03) < 1e-9

                snap = {{
                    "BTC/USDT": {{"price": 100.0, "h1": {{"atr14": 2.0}}}},
                    "ETH/USDT": {{"price": 100.0, "h1": {{"atr14": 2.0}}}},
                }}
                ok_low, _ = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 74, "t", snap, None, cfg=cfg)
                assert not ok_low
                ok1, _ = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 75, "t", snap, None, cfg=cfg)
                assert ok1
                ok2, _ = risk_engine.execute_buy_with_risk_guard("ETH/USDT", 90, "t", snap, None, cfg=cfg)
                assert not ok2

                # alloc = min(1500*0.02/0.03=1000, 1500*0.20=300) = 300
                # buy_fee_rate=0.01 -> entry_fee=3.0, net_spent=297.0, qty=2.97
                tr = paper_db.get_open_trades(cfg=cfg)[0]
                assert abs(tr["fees_paid_usdt"] - 3.0) < 1e-6
                assert abs(tr["qty"] - 2.97) < 1e-6
                # equity with sell_fee_rate=0.02 at price=100: cash(1200) + 2.97*100*0.98(291.06) = 1491.06
                eq = paper_db.get_total_equity({{"BTC/USDT": 100.0}}, cfg=cfg)
                assert abs(eq - 1491.06) < 1e-6

                # Time exit at max_hold_hours=2, exit_price=100: exit_fee = 297*0.02 = 5.94, total_fees = 8.94
                old_ts = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
                with paper_db.get_conn(cfg) as conn:
                    conn.execute("UPDATE trades SET opened_at = ? WHERE id = ?", (old_ts, tr["id"]))
                    conn.commit()
                closed = risk_engine.check_and_close_triggered_trades(snap, cfg=cfg)
                assert len(closed) == 1
                assert closed[0]["close_reason"] == "TIME_EXIT_48H"
                assert abs(closed[0]["fees_paid_usdt"] - 8.94) < 1e-6

                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """,
            )
            self.assertTrue(res["ok"])

    def test_llm_client_and_proxy_manager_wiring_both_bots(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            proxies_dir = Path(tmp) / "proxies"
            proxies_dir.mkdir()
            (proxies_dir / "sample.json").write_text(
                json.dumps({"inbounds": [{"protocol": "http", "port": 1080}], "outbounds": []}),
                encoding="utf-8",
            )
            fake_xray = Path(tmp) / "xray.exe"
            fake_xray.write_text("dummy", encoding="utf-8")

            for bot_dir, bot_type in ((SWING_DIR, "swing"), (INTRADAY_DIR, "intraday")):
                with self.subTest(bot=bot_type):
                    res = run_in_bot_subprocess(
                        bot_dir,
                        f"""
                        import json, types as pytypes
                        from pydantic import BaseModel
                        from config import load_config
                        import llm_client
                        import proxy_manager

                        cfg = load_config(overrides={{
                            "TRADING_MODE": "TEST",
                            "GEMINI_API_KEY": "test_dummy_key",
                            "LLM_TIMEOUT_SEC": "12.5",
                            "AGENT2_MODELS": "m2_primary,m2_backup",
                            "EMBEDDING_MODELS": "emb_1,emb_2",
                            "BOT_PROXY_PORT": "19123",
                            "PROXY_CHECK_TIMEOUT_SEC": "3.5",
                            "PROXIES_DIR": {str(proxies_dir)!r},
                            "XRAY_EXE_PATH": {str(fake_xray)!r},
                            "LLM_PROXY": "http://127.0.0.1:18888",
                        }})

                        captured = {{}}
                        def fake_ensure(cfg=None):
                            captured["ensure_cfg_port"] = cfg.bot_proxy_port
                            return "http://127.0.0.1:19123"

                        class FakeModels:
                            def generate_content(self, model, contents, config):
                                captured.setdefault("gen_models", []).append(model)
                                if model == "m2_primary":
                                    raise RuntimeError("429 quota")
                                return pytypes.SimpleNamespace(text='{{"ok": 7}}')
                            def embed_content(self, model, contents, config):
                                captured.setdefault("emb_models", []).append(model)
                                if model == "emb_1":
                                    raise RuntimeError("404 not found")
                                return pytypes.SimpleNamespace(embeddings=[pytypes.SimpleNamespace(values=[0.1, 0.2])])

                        class FakeClient:
                            def __init__(self, api_key, http_options):
                                captured["api_key"] = api_key
                                captured["timeout_ms"] = http_options.timeout
                                captured["proxy"] = http_options.client_args.get("proxy")
                                self.models = FakeModels()

                        class Out(BaseModel):
                            ok: int

                        orig_ensure = llm_client.ensure_llm_proxy
                        orig_client = llm_client.genai.Client
                        orig_sleep = llm_client.time.sleep
                        try:
                            llm_client.ensure_llm_proxy = fake_ensure
                            llm_client.genai.Client = FakeClient
                            llm_client.time.sleep = lambda s: None
                            out, used_model = llm_client.call_agent_json("sys", "usr", Out, cfg=cfg)
                            vec = llm_client.get_embedding("hello", cfg=cfg)
                        finally:
                            llm_client.ensure_llm_proxy = orig_ensure
                            llm_client.genai.Client = orig_client
                            llm_client.time.sleep = orig_sleep

                        assert out.ok == 7 and used_model == "m2_backup"
                        assert captured["gen_models"] == ["m2_primary", "m2_backup"]
                        assert captured["emb_models"] == ["emb_1", "emb_2"]
                        assert vec == [0.1, 0.2]
                        assert captured["timeout_ms"] == 12500
                        assert captured["ensure_cfg_port"] == 19123

                        # Now test proxy_manager directly (manual proxy + xray fallback port rewrite)
                        proxy_calls = []
                        def fake_reach(proxy_url, timeout_sec=None):
                            proxy_calls.append((proxy_url, timeout_sec))
                            return proxy_url == "http://127.0.0.1:18888"

                        orig_reach = proxy_manager._can_reach_google
                        try:
                            proxy_manager._ACTIVE_PROXY_URL = None
                            proxy_manager._can_reach_google = fake_reach
                            chosen = proxy_manager.ensure_llm_proxy(cfg=cfg)
                            assert chosen == "http://127.0.0.1:18888"
                            assert proxy_calls[0] == ("http://127.0.0.1:18888", 3.5)

                            # Now force xray fallback with LLM_PROXY=""
                            proxy_manager._ACTIVE_PROXY_URL = None
                            cfg_xray = load_config(overrides={{
                                "TRADING_MODE": "TEST",
                                "BOT_PROXY_PORT": "19123",
                                "PROXY_CHECK_TIMEOUT_SEC": "4.2",
                                "PROXIES_DIR": {str(proxies_dir)!r},
                                "XRAY_EXE_PATH": {str(fake_xray)!r},
                                "LLM_PROXY": "",
                            }})
                            xray_calls = []
                            def fake_reach_xray(proxy_url, timeout_sec=None):
                                xray_calls.append((proxy_url, timeout_sec))
                                return proxy_url == "http://127.0.0.1:19123"
                            class FakeProc:
                                def poll(self): return None
                                def terminate(self): pass
                                def wait(self, timeout=None): pass
                            popen_args = {{}}
                            def fake_popen(cmd, **kw):
                                popen_args["cmd"] = cmd
                                return FakeProc()
                            proxy_manager._can_reach_google = fake_reach_xray
                            orig_popen = proxy_manager.subprocess.Popen
                            orig_sleep_p = proxy_manager.time.sleep
                            proxy_manager.subprocess.Popen = fake_popen
                            proxy_manager.time.sleep = lambda s: None
                            try:
                                chosen_xray = proxy_manager.ensure_llm_proxy(cfg=cfg_xray)
                            finally:
                                proxy_manager.subprocess.Popen = orig_popen
                                proxy_manager.time.sleep = orig_sleep_p
                                proxy_manager._XRAY_PROC = None
                                proxy_manager._ACTIVE_PROXY_URL = None

                            assert chosen_xray == "http://127.0.0.1:19123"
                            assert xray_calls[0] == ("http://127.0.0.1:19123", 4.2)
                            assert popen_args["cmd"][0] == str(cfg_xray.xray_exe_path)
                            temp_cfg_path = proxy_manager.get_temp_xray_config_path(cfg_xray)
                            written = json.loads(temp_cfg_path.read_text(encoding="utf-8"))
                            assert written["inbounds"][0]["port"] == 19123
                        finally:
                            proxy_manager._can_reach_google = orig_reach

                        print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                        """,
                    )
                    self.assertTrue(res["ok"])

    def test_market_data_wiring_both_bots(self):
        # Swing market_data
        res_swing = run_in_bot_subprocess(
            SWING_DIR,
            """
            import json, types as pytypes
            from config import load_config
            import market_data

            cfg = load_config(overrides={
                "TRADING_MODE": "TEST",
                "MARKET_DATA_TIMEOUT_SEC": "17.5",
                "NEWS_TIMEOUT_SEC": "9.25",
            })

            captured = {}
            class FakeExchange:
                def __init__(self, opts):
                    captured["ccxt_timeout"] = opts["timeout"]
                    self.session = pytypes.SimpleNamespace(trust_env=True)
                def fetch_ohlcv(self, symbol, timeframe="1d", limit=100):
                    return [[i * 86400000, 100, 105, 95, 101, 1000] for i in range(60)]

            orig_kucoin = market_data.ccxt.kucoin
            orig_get = market_data.DIRECT_SESSION.get
            try:
                market_data.ccxt.kucoin = FakeExchange
                df = market_data.fetch_ohlcv_df("BTC/USDT", "1d", 60, cfg=cfg)
                assert len(df) == 60
                assert captured["ccxt_timeout"] == 17500

                timeouts_seen = []
                class FakeResp:
                    def __init__(self, content=b"", js=None):
                        self.content = content
                        self._js = js or {}
                    def raise_for_status(self): pass
                    def json(self): return self._js

                def fake_get(url, **kw):
                    timeouts_seen.append((url, kw.get("timeout")))
                    if "alternative.me" in url:
                        return FakeResp(js={"data": [{"value": "55", "value_classification": "Neutral"}]})
                    return FakeResp(content=b"<rss><channel><item><title>BTC News</title><summary>Ok</summary></item></channel></rss>")

                market_data.DIRECT_SESSION.get = fake_get
                fng = market_data.fetch_fear_and_greed(cfg=cfg)
                news = market_data.fetch_crypto_news(max_per_feed=1, cfg=cfg)
                assert fng["value"] == 55
                assert len(news) == 1
                assert all(t == 9.25 for _, t in timeouts_seen)
            finally:
                market_data.ccxt.kucoin = orig_kucoin
                market_data.DIRECT_SESSION.get = orig_get

            print("RESULT_JSON:" + json.dumps({"ok": True}))
            """,
        )
        self.assertTrue(res_swing["ok"])

        # Intraday market_data
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            res_intra = run_in_bot_subprocess(
                INTRADAY_DIR,
                f"""
                import json
                from datetime import datetime, timezone
                from pathlib import Path
                from config import load_config
                import market_data

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": {str(tmp)!r},
                    "MARKET_DATA_TIMEOUT_SEC": "14.0",
                    "NEWS_TIMEOUT_SEC": "7.5",
                    "NEWS_CACHE_TTL_SECONDS": "120",
                }})

                calls = []
                class FakeResp:
                    def __init__(self, js=None, content=b""):
                        self._js = js
                        self.content = content
                    def raise_for_status(self): pass
                    def json(self): return self._js

                def fake_get(url, **kw):
                    calls.append((url, kw.get("timeout")))
                    if "kucoin.com" in url:
                        rows = [[str(1700000000 + i * 900), "100", "101", "102", "99", "10"] for i in range(50)]
                        return FakeResp(js={{"data": rows}})
                    if "binance.vision" in url:
                        rows = [[1700000000000 + i * 900000, "100", "102", "99", "101", "10"] for i in range(50)]
                        return FakeResp(js=rows)
                    if "alternative.me" in url:
                        return FakeResp(js={{"data": [{{"value": "60", "value_classification": "Greed"}}]}})
                    return FakeResp(content=b"<rss><channel><item><title>Intraday Headline</title><summary>Ok</summary></item></channel></rss>")

                orig_get = market_data.DIRECT_SESSION.get
                try:
                    market_data.DIRECT_SESSION.get = fake_get
                    df_k = market_data._fetch_kucoin_direct("BTC/USDT", "15m", 50, cfg=cfg)
                    df_b = market_data._fetch_binance_vision("BTC/USDT", "15m", 50, cfg=cfg)
                    assert df_k is not None and df_b is not None
                    assert all(t == 14.0 for _, t in calls)

                    calls.clear()
                    # Cache hit when age < 120s
                    cfg.news_cache_path.parent.mkdir(parents=True, exist_ok=True)
                    cfg.news_cache_path.write_text(
                        json.dumps({{"fetched_ts": datetime.now(timezone.utc).timestamp() - 30, "fng": {{"value": 42}}, "news": [{{"title": "Cached"}}]}}),
                        encoding="utf-8",
                    )
                    fng1, news1, hit1 = market_data.fetch_cached_news_and_fng(cfg=cfg)
                    assert hit1 is True and fng1["value"] == 42 and len(calls) == 0

                    # Cache expired when age >= 120s (TTL overridden from 5400 to 120)
                    cfg.news_cache_path.write_text(
                        json.dumps({{"fetched_ts": datetime.now(timezone.utc).timestamp() - 200, "fng": {{"value": 42}}, "news": [{{"title": "Old"}}]}}),
                        encoding="utf-8",
                    )
                    fng2, news2, hit2 = market_data.fetch_cached_news_and_fng(cfg=cfg)
                    assert hit2 is False and fng2["value"] == 60
                    assert all(t == 7.5 for _, t in calls)
                finally:
                    market_data.DIRECT_SESSION.get = orig_get

                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """,
            )
            self.assertTrue(res_intra["ok"])

    def test_entry_scripts_import_cleanly_and_wire_cfg(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            # 1) Swing run_bot.py (run_phase1.py moved to backup in Stage 0.5)
            res_sw = run_in_bot_subprocess(
                SWING_DIR,
                f"""
                import io, json
                from contextlib import redirect_stdout
                from pathlib import Path
                import run_bot
                from config import reset_config_cache

                # Nothing ran on import!
                assert not (Path({tmp!r}) / "swing_test.db").exists()

                reset_config_cache()
                buf = io.StringIO()
                # Stub dependencies to run run_bot.main() offline
                import pandas as pd
                fake_df = pd.DataFrame([
                    {{"timestamp": i, "open": 100, "high": 102, "low": 98, "close": 101, "volume": 100}}
                    for i in range(60)
                ])
                run_bot.fetch_ohlcv_df = lambda sym, timeframe, limit, cfg=None: fake_df
                run_bot.fetch_fear_and_greed = lambda cfg=None: {{"value": 50, "classification": "Neutral"}}
                run_bot.fetch_crypto_news = lambda max_per_feed=5, cfg=None: [{{"title": "Test"}}]
                run_bot.get_embedding = lambda text, cfg=None: [0.1, 0.2]

                def fake_agent(system_role, user_prompt, schema, models=None, cfg=None):
                    name = schema.__name__
                    if name == "NewsVerificationOutput":
                        return schema(overall_sentiment="neutral", macro_risk_alert=False, key_events=[]), models[0]
                    if name == "MarketStructureOutput":
                        return schema(market_bias="neutral", volatility_state="normal", assets=[], summary_en="ok", summary_fa="ok"), models[0]
                    if name == "TradeDecisionOutput":
                        return schema(action="HOLD", target_symbol=None, confidence=50, reasoning_en="hold", reasoning_fa="hold"), models[0]
                    raise AssertionError(name)

                run_bot.call_agent_json = fake_agent
                with redirect_stdout(buf):
                    run_bot.main()
                out_bot = buf.getvalue()
                assert "Effective Configuration [swing | TEST]" in out_bot
                assert "SOL/USDT" not in out_bot  # overridden to BTC/USDT only!
                assert (Path({tmp!r}) / "reports" / "swing_last_run_report.json").exists()
                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """,
                env_overrides={
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": tmp,
                    "SYMBOLS": "BTC/USDT",
                    "AGENT1_MODELS": "custom_a1",
                    "AGENT2_MODELS": "custom_a2",
                    "AGENT4_MODELS": "custom_a4",
                },
                cwd=Path(tmp),
            )
            self.assertTrue(res_sw["ok"])

            # 2) Intraday run_intraday.py & scheduler_15m.py
            res_in = run_in_bot_subprocess(
                INTRADAY_DIR,
                f"""
                import io, json, types as pytypes
                from contextlib import redirect_stdout
                from pathlib import Path
                import run_intraday, scheduler_15m
                from config import reset_config_cache

                assert not (Path({tmp!r}) / "temp_db" / "intraday_test.db").exists()
                reset_config_cache()

                run_intraday.fetch_intraday_snapshot = lambda syms, cfg=None: {{
                    s: {{"price": 100.0, "m15": {{"rsi14": 50, "vol_ratio": 1.0, "change_4bars_pct": 0.1, "ema_cross_up": False}}, "h1": {{"rsi14": 50, "atr14": 1.0, "change_4bars_pct": 0.1, "trend": "bullish"}}, "h4": {{}}}}
                    for s in syms
                }}
                buf = io.StringIO()
                with redirect_stdout(buf):
                    run_intraday.main()
                out_in = buf.getvalue()
                assert "Effective Configuration [intraday | TEST]" in out_in
                assert "BTC/USDT" in out_in and "SOL/USDT" not in out_in

                sleeps = []
                scheduler_15m.subprocess.run = lambda cmd, **kw: pytypes.SimpleNamespace(returncode=0)
                def fake_sleep(sec):
                    sleeps.append(sec)
                    raise StopIteration("stop loop")
                scheduler_15m.time.sleep = fake_sleep
                buf2 = io.StringIO()
                try:
                    with redirect_stdout(buf2):
                        scheduler_15m.main()
                except StopIteration:
                    pass
                assert sleeps == [7 * 60]
                assert "Effective Configuration [intraday | TEST]" in buf2.getvalue()
                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """,
                env_overrides={
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": tmp,
                    "SYMBOLS": "BTC/USDT",
                    "SCHEDULER_INTERVAL_MINUTES": "7",
                },
                cwd=Path(tmp),
            )
            self.assertTrue(res_in["ok"])


class TestStage02BaselineBackups(unittest.TestCase):
    @unittest.skipUnless(
        (BACKUP_DIR / "swing_bot_data.sqlite.bak").exists()
        and (BACKUP_DIR / "intraday_bot_data.sqlite.bak").exists(),
        "Local backup artifacts not present in CI",
    )
    def test_baseline_0_1_backup_copies_integrity_and_counts(self):
        expected = {
            "swing_bot_data.sqlite.bak": {"trades": 0, "wallet": 1, "decision_logs": 2},
            "intraday_bot_data.sqlite.bak": {"trades": 0, "wallet": 1, "decision_logs": 3},
        }
        from contextlib import closing
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            for fname, counts in expected.items():
                src = BACKUP_DIR / fname
                dst = Path(tmp) / fname
                shutil.copy2(src, dst)
                with closing(sqlite3.connect(str(dst))) as conn:
                    integrity = conn.execute("PRAGMA integrity_check;").fetchall()
                    self.assertEqual(integrity, [("ok",)])
                    for tbl, exp_n in counts.items():
                        got = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                        self.assertEqual(got, exp_n, f"{fname} table {tbl}: expected {exp_n}, got {got}")


if __name__ == "__main__":
    unittest.main()
