"""Stage 0.3 — Offline Test Harness and Kill Switch tests.

These tests run in the MAIN unittest process. Production bot code is NEVER
imported here (bot module names collide between Swing and Intraday), so the
main process stays free of exchange SDKs, secrets, and real DB handles.
Every check is fully offline: the kill switch raises before any socket/DNS
operation is performed, so zero packets are ever sent.
"""

import json
import socket
import sqlite3
import subprocess
import types
import unittest
from datetime import timezone
from pathlib import Path

from harness.clock import FixedClock, patch_config_clock, patch_module_datetime
from harness.fake_llm import FakeLLMClient, FakeLLMError, VALID_OUTCOMES
from harness.fixtures import (
    FEAR_AND_GREED,
    FIXTURES_DIR,
    INTRADAY_OHLCV_15M,
    INTRADAY_OHLCV_1H,
    INTRADAY_OHLCV_4H,
    RSS_SAMPLE,
    SWING_OHLCV_1D,
    load_fear_and_greed,
    load_ohlcv_df,
    load_rss_items,
)
from harness.kill_switch import (
    INTRADAY_PAPER_DB,
    SWING_PAPER_DB,
    OfflineBlockedError,
    OfflineGuard,
    assert_allowed,
    assert_blocked,
    env_read_guard,
)
from harness.subprocess_runner import (
    INTRADAY_DIR,
    PYTHON_EXE,
    SWING_DIR,
    run_bot_code,
    swing_code,
)
from harness.temp_db import TEMP_DB_ROOT, TempDB

REAL_SWING_ENV = Path(r"D:\crypto_ai_bot\.env")
REAL_INTRADAY_ENV = Path(r"D:\crypto_intraday_bot\.env")


class TestKillSwitchNetwork(unittest.TestCase):
    """Non-loopback connects and DNS lookups must fail LOUDLY (OfflineBlockedError)."""

    def test_non_loopback_connect_blocked(self):
        def attempt():
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2.0)
            try:
                sock.connect(("8.8.8.8", 443))
            finally:
                sock.close()

        assert_blocked(attempt)

    def test_loopback_connect_not_blocked(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def attempt():
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2.0)
            try:
                sock.connect(("127.0.0.1", port))
            finally:
                sock.close()

        try:
            assert_allowed(attempt)
        finally:
            srv.close()

    def test_create_connection_blocked(self):
        assert_blocked(lambda: socket.create_connection(("8.8.8.8", 443), 2.0))

    def test_getaddrinfo_blocked(self):
        assert_blocked(lambda: socket.getaddrinfo("example.com", 80))

    def test_gethostbyname_blocked(self):
        assert_blocked(lambda: socket.gethostbyname("example.com"))

    def test_gethostbyname_ex_blocked(self):
        assert_blocked(lambda: socket.gethostbyname_ex("example.com"))

    def test_localhost_dns_allowed(self):
        assert_allowed(lambda: socket.gethostbyname("localhost"))


class TestKillSwitchProcess(unittest.TestCase):
    """External process launches (Xray or otherwise) fail loudly while the guard is active."""

    def test_subprocess_popen_blocked_under_guard(self):
        assert_blocked(lambda: subprocess.Popen(["cmd", "/c", "echo hello"]))

    def test_controlled_subprocess_allowed_outside_guard(self):
        """Harness subprocesses are launched only when no guard is active."""
        proc = subprocess.run(
            [PYTHON_EXE, "-c", "print(7)"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("7", proc.stdout)


class TestKillSwitchPaperDB(unittest.TestCase):
    """Real PAPER bot_data.db opens must fail loudly; temp DBs are fine."""

    def test_real_paper_db_connect_blocked(self):
        assert_blocked(lambda: sqlite3.connect(str(SWING_PAPER_DB)))
        assert_blocked(lambda: sqlite3.connect(str(INTRADAY_PAPER_DB)))
        assert_blocked(lambda: sqlite3.connect(SWING_PAPER_DB.as_uri() + "?mode=ro", uri=True))

    def test_temp_db_connect_allowed(self):
        with TempDB(prefix="ks") as db_path:
            conn = assert_allowed(lambda: sqlite3.connect(str(db_path)))
            conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER)")
            conn.commit()
            conn.close()

    def test_in_memory_db_allowed(self):
        conn = assert_allowed(lambda: sqlite3.connect(":memory:"))
        conn.close()


class TestKillSwitchDotenv(unittest.TestCase):
    """Real .env files inside bot dirs cannot be read under the guard."""

    def test_dotenv_read_blocked(self):
        # The guard raises before any file system read, so no secret is ever touched.
        with env_read_guard():
            for env_path in (REAL_SWING_ENV, REAL_INTRADAY_ENV):
                with self.assertRaises(OfflineBlockedError):
                    open(env_path, "r", encoding="utf-8")
                with self.assertRaises(OfflineBlockedError):
                    env_path.read_text(encoding="utf-8")

        with OfflineGuard():
            with self.assertRaises(OfflineBlockedError):
                open(REAL_SWING_ENV, "r", encoding="utf-8")


class TestFakeLLM(unittest.TestCase):
    """Every scripted Fake LLM outcome must behave as documented (0 tokens, 0 network)."""

    def test_valid_outcome(self):
        fake = FakeLLMClient(["valid"])
        resp = fake.generate_content("gemini-3.5-flash-lite", "say hello")
        json.loads(resp.text)
        self.assertEqual(fake.total_tokens, 0)
        self.assertEqual(len(fake.calls), 1)

    def test_malformed_outcome(self):
        fake = FakeLLMClient(["malformed"])
        resp = fake.generate_content("gemini-3.5-flash-lite", "say hello")
        self.assertEqual(resp.text, "{ this is not valid json }")
        with self.assertRaises(Exception):
            json.loads(resp.text)

    def test_empty_outcome(self):
        fake = FakeLLMClient(["empty"])
        resp = fake.generate_content("gemini-3.5-flash-lite", "say hello")
        self.assertEqual(resp.text, "")

    def test_429_outcome(self):
        fake = FakeLLMClient(["429"])
        with self.assertRaises(FakeLLMError) as ctx:
            fake.generate_content("gemini-3.5-flash-lite", "say hello")
        self.assertIn("429", str(ctx.exception))

    def test_503_outcome(self):
        fake = FakeLLMClient(["503"])
        with self.assertRaises(FakeLLMError) as ctx:
            fake.generate_content("gemini-3.5-flash-lite", "say hello")
        self.assertIn("503", str(ctx.exception))

    def test_timeout_outcome(self):
        fake = FakeLLMClient(["timeout"])
        with self.assertRaises(TimeoutError):
            fake.generate_content("gemini-3.5-flash-lite", "say hello")

    def test_auth_error_outcome(self):
        fake = FakeLLMClient(["auth_error"])
        with self.assertRaises(FakeLLMError) as ctx:
            fake.generate_content("gemini-3.5-flash-lite", "say hello")
        self.assertIn("401", str(ctx.exception))

    def test_script_exhaustion_defaults_to_valid(self):
        fake = FakeLLMClient(["auth_error"])
        with self.assertRaises(FakeLLMError):
            fake.generate_content("m", "p")
        resp = fake.generate_content("m", "p")  # script exhausted -> valid
        json.loads(resp.text)

    def test_fake_embeddings_deterministic(self):
        fake = FakeLLMClient()
        v1 = fake.embed_content("emb_1", "BTC pump", cfg=None).embeddings[0].values
        v2 = fake.embed_content("emb_1", "BTC pump", config=None).embeddings[0].values
        v3 = fake.embed_content("emb_1", "BTC dump", cfg=None).embeddings[0].values
        self.assertEqual(v1, v2)
        self.assertNotEqual(v1, v3)
        self.assertEqual(len(v1), 8)
        norm = sum(x * x for x in v1) ** 0.5
        self.assertAlmostEqual(norm, 1.0, places=6)

    def test_all_outcomes_are_documented(self):
        self.assertEqual(
            set(VALID_OUTCOMES),
            {"valid", "malformed", "empty", "429", "503", "timeout", "auth_error"},
        )


class TestClock(unittest.TestCase):
    """Controllable UTC clock: fixed time, advance, monkeypatch helpers."""

    def test_fixed_clock_advance(self):
        clock = FixedClock(2024, 1, 1, 12, 0, 0)
        self.assertEqual(clock.utc_now().isoformat(), "2024-01-01T12:00:00+00:00")
        clock.advance(hours=3, seconds=30)
        self.assertEqual(clock.utc_now().isoformat(), "2024-01-01T15:00:30+00:00")
        clock.rewind(days=1)
        self.assertEqual(clock.utc_now().isoformat(), "2023-12-31T15:00:30+00:00")

    def test_patch_config_clock(self):
        from datetime import datetime as real_dt

        def orig_utc_now():
            return real_dt.now(timezone.utc)

        dummy = types.ModuleType("dummy_cfg")
        dummy.utc_now = orig_utc_now
        with patch_config_clock(dummy, FixedClock(2024, 6, 15, 8, 30, 0)):
            self.assertEqual(dummy.utc_now().isoformat(), "2024-06-15T08:30:00+00:00")
            self.assertEqual(dummy.utc_now_iso(), "2024-06-15T08:30:00+00:00")
        # restored after exit
        self.assertIs(dummy.utc_now, orig_utc_now)
        self.assertFalse(hasattr(dummy, "utc_now_iso"))

    def test_patch_module_datetime(self):
        real_datetime = __import__("datetime").datetime
        dummy = types.ModuleType("dummy_mod")
        dummy.datetime = real_datetime
        with patch_module_datetime(dummy, FixedClock(2024, 2, 29, 0, 0, 0)):
            fixed = dummy.datetime.now(timezone.utc)
            self.assertEqual(fixed.isoformat(), "2024-02-29T00:00:00+00:00")
        self.assertIs(dummy.datetime, real_datetime)


class TestFixtures(unittest.TestCase):
    """Deterministic fixtures load identically every time (offline, local files only)."""

    def test_swing_ohlcv_fixture(self):
        df = load_ohlcv_df(SWING_OHLCV_1D)
        self.assertEqual(len(df), 140)
        self.assertEqual(
            list(df.columns),
            ["timestamp", "open", "high", "low", "close", "volume", "datetime"],
        )
        self.assertEqual(df.attrs.get("exchange"), "fixture")
        # Deterministic: two loads give identical frames.
        self.assertTrue(df.equals(load_ohlcv_df(SWING_OHLCV_1D)))
        self.assertAlmostEqual(float(df["close"].iloc[-1]), 102.3603, places=4)

    def test_intraday_ohlcv_fixtures(self):
        frames = {}
        expected_steps = {
            INTRADAY_OHLCV_15M: 900_000,
            INTRADAY_OHLCV_1H: 3_600_000,
            INTRADAY_OHLCV_4H: 14_400_000,
        }
        for name, expected_step in expected_steps.items():
            df = load_ohlcv_df(name)
            self.assertEqual(len(df), 200)
            self.assertTrue(df.equals(load_ohlcv_df(name)))
            diffs = df["timestamp"].diff().dropna().unique().tolist()
            self.assertEqual(diffs, [expected_step], name)
            self.assertTrue((df["low"] <= df["open"]).all())
            self.assertTrue((df["low"] <= df["close"]).all())
            self.assertTrue((df["high"] >= df["open"]).all())
            self.assertTrue((df["high"] >= df["close"]).all())
            self.assertTrue((df["volume"] > 0).all())
            frames[name] = df

        # Each timeframe fixture is an independent deterministic series.
        c15 = frames[INTRADAY_OHLCV_15M]["close"].tolist()
        c1h = frames[INTRADAY_OHLCV_1H]["close"].tolist()
        c4h = frames[INTRADAY_OHLCV_4H]["close"].tolist()
        self.assertNotEqual(c15, c1h)
        self.assertNotEqual(c1h, c4h)

    def test_fear_and_greed_fixture(self):
        fng = load_fear_and_greed()
        self.assertEqual(fng, {"value": 55, "classification": "Neutral"})

    def test_rss_fixture(self):
        items = load_rss_items(RSS_SAMPLE)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "Bitcoin holds steady above key level")
        self.assertTrue(all("summary" in it for it in items))

    def test_fixture_files_exist(self):
        for name in (
            SWING_OHLCV_1D,
            INTRADAY_OHLCV_15M,
            INTRADAY_OHLCV_1H,
            INTRADAY_OHLCV_4H,
            FEAR_AND_GREED,
            RSS_SAMPLE,
        ):
            self.assertTrue((FIXTURES_DIR / name).exists(), f"missing fixture {name}")


class TestTempDB(unittest.TestCase):
    r"""Fresh temporary databases live strictly under D:\crypto_tests\temp_db\."""

    def test_temp_db_isolated_and_cleaned(self):
        with TempDB(prefix="t1") as path_a:
            # Unlinked before first SQLite connect so callers can test fresh DB creation.
            self.assertFalse(path_a.exists())
            self.assertIn(str(TEMP_DB_ROOT), str(path_a))
            conn = sqlite3.connect(str(path_a))
            conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
            conn.execute("INSERT INTO t VALUES (1, 'a')")
            conn.commit()
            self.assertTrue(path_a.exists())
            self.assertEqual(conn.execute("SELECT v FROM t WHERE id=1").fetchone()[0], "a")
            conn.close()

        with TempDB(prefix="t2") as path_b:
            self.assertNotEqual(str(path_a), str(path_b))
            conn = sqlite3.connect(str(path_b))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0], 0)
            conn.close()

        self.assertFalse(path_a.exists())
        self.assertFalse(path_b.exists())
        for sidecar in (path_a.with_suffix(".db-wal"), path_a.with_suffix(".db-shm")):
            self.assertFalse(sidecar.exists())

    def test_temp_db_root_precedence(self):
        self.assertTrue(TEMP_DB_ROOT == Path(r"D:\crypto_tests\temp_db"))


class TestSubprocessRunner(unittest.TestCase):
    """Isolated per-bot subprocess runner: each bot runs in its own process."""

    def test_swing_subprocess_runs_code(self):
        code = """
        import json, os, sys
        print("RESULT_JSON:" + json.dumps({
            "cwd": os.getcwd(),
            "argv0": sys.argv[0],
            "trading_mode": os.environ.get("TRADING_MODE"),
        }))
        """
        res = run_bot_code(SWING_DIR, code)
        self.assertEqual(res["cwd"], str(SWING_DIR))
        self.assertEqual(res["trading_mode"], "TEST")

    def test_intraday_subprocess_runs_code(self):
        code = """
        import json, os
        print("RESULT_JSON:" + json.dumps({"cwd": os.getcwd(), "trading_mode": os.environ.get("TRADING_MODE")}))
        """
        res = run_bot_code(INTRADAY_DIR, code)
        self.assertEqual(res["cwd"], str(INTRADAY_DIR))
        self.assertEqual(res["trading_mode"], "TEST")


class TestLLMClientAuthErrorBehavior(unittest.TestCase):
    """Optional bonus characterization of llm_client error handling (labels N18).

    Current behavior: on 401/403 auth errors llm_client does NOT abort
    immediately; it sleeps 1s and tries the next model, raising only after
    every model fails. Recorded here so Stage 4.2 can change it deliberately.
    """

    def test_auth_error_loops_over_models_with_sleep(self):
        code = r"""
        import json
        from config import load_config, reset_config_cache
        import llm_client
        from pydantic import BaseModel

        reset_config_cache()
        cfg = load_config(overrides={"TRADING_MODE": "TEST", "TEST_ROOT_DIR": r"D:\crypto_tests\temp_db"})

        class Out(BaseModel):
            ok: int

        captured = {"calls": [], "sleeps": []}

        class FakeModels:
            def generate_content(self, model, contents, config):
                captured["calls"].append(model)
                raise Exception("401 invalid credentials: authentication failure")

        class FakeClient:
            def __init__(self, api_key, http_options):
                self.models = FakeModels()

        real_sleep = llm_client.time.sleep
        real_ensure = llm_client.ensure_llm_proxy
        real_client = llm_client.genai.Client
        try:
            llm_client.ensure_llm_proxy = lambda cfg=None: "http://127.0.0.1:19123"
            llm_client.genai.Client = FakeClient
            llm_client.time.sleep = lambda s: captured["sleeps"].append(float(s))
            try:
                llm_client.call_agent_json("sys", "usr", Out, models=["m1", "m2"], cfg=cfg)
                raise AssertionError("expected RuntimeError after every model failed")
            except RuntimeError:
                pass  # expected: all models exhausted
        finally:
            llm_client.time.sleep = real_sleep
            llm_client.ensure_llm_proxy = real_ensure
            llm_client.genai.Client = real_client

        print("RESULT_JSON:" + json.dumps(captured))
        """
        res = swing_code(code, GEMINI_API_KEY="dummy_key_for_validation_only", AGENT2_MODELS="m1,m2")
        self.assertEqual(res["calls"], ["m1", "m2"])
        self.assertEqual(res["sleeps"], [1.0, 1.0])
