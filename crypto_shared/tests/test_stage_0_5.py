r"""Stage 0.5 offline tests — Shared core extraction.

Covers:
- Single .pth file in venv resolves `crypto_core` from an unrelated working directory
- Importing from Swing and Intraday resolves to the same shared `crypto_core` objects
- Profile separation in a single process (SWING_PROFILE vs INTRADAY_PROFILE) with zero bot branches in core
- GEMINI_API_KEY is NOT required for config load, DB, or position/risk work, and IS required before AI calls
- Atomic file writing (including temp cleanup on failure), locking, proxy checks, and run_phase1.py backup move
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sysconfig
import tempfile
import unittest
from pathlib import Path

from harness.kill_switch import OfflineGuard
from harness.subprocess_runner import INTRADAY_DIR, PYTHON_EXE, SWING_DIR, intraday_code, swing_code
from harness.temp_db import TEMP_DB_ROOT

TEST_ROOT = TEMP_DB_ROOT.parent
CRYPTO_SHARED_DIR = Path(__file__).resolve().parent.parent
CRYPTO_CORE_DIR = CRYPTO_SHARED_DIR / "crypto_core"


class TestStage05PthAndCoreResolution(unittest.TestCase):
    def test_single_pth_and_import_from_unrelated_cwd(self):
        canonical_site_packages = Path(r"D:\crypto_ai_bot\venv\Lib\site-packages")
        site_packages = canonical_site_packages if canonical_site_packages.exists() else Path(sysconfig.get_path("purelib"))
        pth_path = site_packages / "crypto_shared.pth"
        has_pth = pth_path.exists()

        if canonical_site_packages.exists():
            pth_files = sorted(p.name for p in site_packages.glob("*.pth"))
            self.assertEqual(pth_files, ["crypto_shared.pth"])
            self.assertEqual(
                pth_path.read_text(encoding="utf-8").strip(),
                r"D:\crypto_shared",
            )
        elif has_pth:
            self.assertEqual(
                Path(pth_path.read_text(encoding="utf-8").strip()).resolve(),
                CRYPTO_SHARED_DIR.resolve(),
            )

        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as unrelated_cwd:
            env = os.environ.copy()
            if has_pth:
                env.pop("PYTHONPATH", None)
            else:
                env["PYTHONPATH"] = str(CRYPTO_SHARED_DIR)
            proc = subprocess.run(
                [
                    PYTHON_EXE,
                    "-c",
                    (
                        "import json, crypto_core, crypto_core.config, crypto_core.clock, "
                        "crypto_core.paths, crypto_core.locking, crypto_core.proxy, "
                        "crypto_core.llm_transport, crypto_core.atomic_io, crypto_core.profiles; "
                        "print(json.dumps({'core_file': crypto_core.__file__}))"
                    ),
                ],
                cwd=unrelated_cwd,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            info = json.loads(proc.stdout.strip())
            self.assertEqual(
                Path(info["core_file"]).resolve(),
                (CRYPTO_CORE_DIR / "__init__.py").resolve(),
            )

    def test_both_bots_resolve_to_same_core_and_wrappers_are_thin(self):
        for runner, bot_dir, bot_name in (
            (swing_code, SWING_DIR, "swing"),
            (intraday_code, INTRADAY_DIR, "intraday"),
        ):
            with self.subTest(bot=bot_name):
                res = runner(
                    """
                    import json
                    import config
                    import llm_client
                    import proxy_manager
                    import crypto_core.clock as core_clock
                    import crypto_core.config as core_config
                    import crypto_core.locking as core_locking
                    import crypto_core.paths as core_paths

                    assert config.BotConfig is core_config.BotConfig
                    assert config.ConfigValidationError is core_config.ConfigValidationError
                    assert config.utc_now is core_clock.utc_now
                    assert config.utc_now_iso is core_clock.utc_now_iso
                    assert config.ensure_utc is core_clock.ensure_utc
                    assert config.parse_utc_iso is core_clock.parse_utc_iso
                    assert proxy_manager.get_temp_xray_config_path is core_paths.get_temp_xray_config_path

                    entry_mod = __import__("run_bot" if config.EXPECTED_BOT_TYPE == "swing" else "run_intraday")
                    assert entry_mod.BotFileLock is core_locking.BotFileLock
                    assert entry_mod.get_lock_path is core_paths.get_bot_lock_path
                    print("RESULT_JSON:" + json.dumps({"ok": True}))
                    """
                )
                self.assertTrue(res["ok"])

                for fname in ("config.py", "proxy_manager.py", "llm_client.py"):
                    line_count = len((bot_dir / fname).read_text(encoding="utf-8").splitlines())
                    self.assertLessEqual(
                        line_count,
                        65,
                        f"{bot_dir / fname} should be a thin wrapper (got {line_count} lines)",
                    )

    def test_run_phase1_moved_to_backup(self):
        self.assertFalse((SWING_DIR / "run_phase1.py").exists())
        backup_path = Path(r"D:\crypto_backups\stage_0_5\deprecated\run_phase1.py")
        if not backup_path.exists():
            self.skipTest("Local backup artifacts not present in CI")
        self.assertTrue(backup_path.exists())


class TestStage05ProfileSeparationAndKeyDeferral(unittest.TestCase):
    def test_profile_separation_in_single_process(self):
        from crypto_core.config import get_config, load_config, reset_config_cache
        from crypto_core.profiles import INTRADAY_PROFILE, SWING_PROFILE

        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            old_mode = os.environ.get("TRADING_MODE")
            old_root = os.environ.get("TEST_ROOT_DIR")
            try:
                os.environ["TRADING_MODE"] = "TEST"
                os.environ["TEST_ROOT_DIR"] = tmp
                reset_config_cache()

                sw = get_config(SWING_PROFILE)
                intra = get_config(INTRADAY_PROFILE)
                self.assertEqual(sw.bot_type, "swing")
                self.assertEqual(intra.bot_type, "intraday")
                self.assertEqual(sw.bot_proxy_port, 18088)
                self.assertEqual(intra.bot_proxy_port, 18098)
                self.assertEqual(sw.analysis_timeframe, "1d")
                self.assertEqual(intra.analysis_timeframe, "15m")
                self.assertIn("(declared, not enforced)", sw.safe_summary()["buy_fee_rate"])
                self.assertNotIn("(declared, not enforced)", intra.safe_summary()["buy_fee_rate"])

                # Resetting one profile leaves the other cached singleton untouched.
                reset_config_cache(SWING_PROFILE)
                self.assertIs(get_config(INTRADAY_PROFILE), intra)
                self.assertIsNot(get_config(SWING_PROFILE), sw)

                sw_custom = load_config(SWING_PROFILE, overrides={"TRADING_MODE": "TEST", "TEST_ROOT_DIR": tmp, "MAX_HOLD_HOURS": "120"})
                self.assertEqual(sw_custom.max_hold_hours, 120)
                self.assertEqual(get_config(INTRADAY_PROFILE).max_hold_hours, 48)
            finally:
                reset_config_cache()
                if old_mode is None:
                    os.environ.pop("TRADING_MODE", None)
                else:
                    os.environ["TRADING_MODE"] = old_mode
                if old_root is None:
                    os.environ.pop("TEST_ROOT_DIR", None)
                else:
                    os.environ["TEST_ROOT_DIR"] = old_root

        # Core modules must not branch on bot_type strings directly.
        for py_file in CRYPTO_CORE_DIR.glob("*.py"):
            if py_file.name == "profiles.py":
                continue
            src = py_file.read_text(encoding="utf-8")
            self.assertNotIn('"swing"', src, py_file.name)
            self.assertNotIn("'swing'", src, py_file.name)
            self.assertNotIn('"intraday"', src, py_file.name)
            self.assertNotIn("'intraday'", src, py_file.name)

    def test_gemini_key_deferred_to_ai_calls_not_db_or_positions(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            for runner, bot_dir, bot_name in (
                (swing_code, SWING_DIR, "swing"),
                (intraday_code, INTRADAY_DIR, "intraday"),
            ):
                with self.subTest(bot=bot_name):
                    res = runner(
                        f"""
                        import json
                        from pathlib import Path
                        from pydantic import BaseModel
                        from config import load_config
                        import llm_client
                        import paper_db
                        import risk_engine

                        # 1) PAPER config validates cleanly even with missing or placeholder GEMINI_API_KEY
                        dummy_paper_db = str((Path({str(bot_dir)!r}) / "nonexistent_paper_check.db").resolve())
                        for bad_key in ("", "your_google_ai_studio_api_key_here"):
                            cfg_p = load_config(
                                overrides={{
                                    "TRADING_MODE": "PAPER",
                                    "DATABASE_PATH": dummy_paper_db,
                                    "GEMINI_API_KEY": bad_key,
                                }},
                                env_file=Path({str(tmp)!r}) / "missing.env",
                            )
                            assert cfg_p.trading_mode == "PAPER"

                        # 2) DB & position checks succeed in TEST mode with NO GEMINI_API_KEY
                        cfg_t = load_config(overrides={{
                            "TRADING_MODE": "TEST",
                            "TEST_ROOT_DIR": {str(tmp)!r},
                            "GEMINI_API_KEY": "",
                        }})
                        paper_db.init_db(cfg=cfg_t)
                        assert paper_db.get_wallet_balance(cfg=cfg_t) == 1000.0
                        assert paper_db.get_open_trades(cfg=cfg_t) == []
                        assert risk_engine.check_and_close_triggered_trades({{}}, cfg=cfg_t) == []

                        # 3) AI calls fail clearly when GEMINI_API_KEY is missing or placeholder
                        class Out(BaseModel):
                            ok: int

                        for bad_key in ("", "your_google_ai_studio_api_key_here"):
                            cfg_ai = load_config(overrides={{
                                "TRADING_MODE": "TEST",
                                "TEST_ROOT_DIR": {str(tmp)!r},
                                "GEMINI_API_KEY": bad_key,
                            }})
                            for fn in (
                                lambda: llm_client.get_client(cfg=cfg_ai),
                                lambda: llm_client.call_agent_json("s", "u", Out, cfg=cfg_ai),
                                lambda: llm_client.get_embedding("hello", cfg=cfg_ai),
                            ):
                                try:
                                    fn()
                                    raise AssertionError("Expected ValueError for missing/placeholder GEMINI_API_KEY")
                                except ValueError as exc:
                                    assert "GEMINI_API_KEY" in str(exc)

                        print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                        """
                    )
                    self.assertTrue(res["ok"])


class TestStage05CoreUtilities(unittest.TestCase):
    def test_atomic_write_json_and_failure_cleanup(self):
        from crypto_core.atomic_io import atomic_write_json, atomic_write_text

        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            target = Path(tmp) / "nested" / "report.json"
            atomic_write_json(target, {"status": "ok", "fa": "سلام"})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"status": "ok", "fa": "سلام"})
            self.assertEqual([p.name for p in target.parent.iterdir()], ["report.json"])

            # Failure during os.replace leaves original file intact and cleans up temp file.
            orig_replace = os.replace
            try:
                def fail_replace(src, dst):
                    raise OSError("simulated replace failure")

                os.replace = fail_replace
                with self.assertRaises(OSError):
                    atomic_write_text(target, "corrupted")
            finally:
                os.replace = orig_replace

            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"status": "ok", "fa": "سلام"})
            self.assertEqual([p.name for p in target.parent.iterdir()], ["report.json"])

    def test_core_locking_and_proxy_behaviors(self):
        from crypto_core.config import load_config
        from crypto_core.locking import BotFileLock
        from crypto_core.profiles import INTRADAY_PROFILE, SWING_PROFILE
        from crypto_core.proxy import ensure_llm_proxy, stop_proxy

        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            lock_path = Path(tmp) / "core_test.lock"
            with BotFileLock(lock_path):
                second = BotFileLock(lock_path)
                self.assertFalse(second.acquire())
            third = BotFileLock(lock_path)
            self.assertTrue(third.acquire())
            third.release()

            proxies_dir = Path(tmp) / "proxies"
            proxies_dir.mkdir()
            (proxies_dir / "node1.json").write_text(
                json.dumps({"inbounds": [{"protocol": "http", "port": 1080}], "outbounds": []}),
                encoding="utf-8",
            )
            fake_xray = Path(tmp) / "xray.exe"
            fake_xray.write_text("dummy", encoding="utf-8")

            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", 0))
            srv.listen(5)
            occ_port = srv.getsockname()[1]
            try:
                cfg_sw = load_config(
                    SWING_PROFILE,
                    overrides={
                        "TRADING_MODE": "TEST",
                        "TEST_ROOT_DIR": tmp,
                        "PROXIES_DIR": str(proxies_dir),
                        "XRAY_EXE_PATH": str(fake_xray),
                        "BOT_PROXY_PORT": str(occ_port),
                        "LLM_PROXY": "",
                    },
                )
                with OfflineGuard():
                    with self.assertRaises(RuntimeError):
                        ensure_llm_proxy(cfg_sw, reach_fn=lambda *a, **kw: False)

                cfg_in = load_config(
                    INTRADAY_PROFILE,
                    overrides={
                        "TRADING_MODE": "TEST",
                        "TEST_ROOT_DIR": tmp,
                        "PROXIES_DIR": str(proxies_dir),
                        "XRAY_EXE_PATH": str(fake_xray),
                        "LLM_PROXY": "",
                    },
                )

                class LiveProc:
                    def poll(self): return None
                    def terminate(self): pass
                    def wait(self, timeout=None): pass

                with OfflineGuard():
                    url = ensure_llm_proxy(
                        cfg_in,
                        reach_fn=lambda *a, **kw: True,
                        popen_fn=lambda *a, **kw: LiveProc(),
                        sleep_fn=lambda s: None,
                    )
                    self.assertEqual(url, "http://127.0.0.1:18098")
                    stop_proxy()
            finally:
                srv.close()


if __name__ == "__main__":
    unittest.main()
