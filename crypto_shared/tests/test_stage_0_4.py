r"""Stage 0.4 offline tests — Operational safety hotfixes.

Covers:
- Per-bot ports (Swing 18088, Intraday 18098) and Intraday scheduler child timeout config (default 600s)
- Per-bot temp Xray config path (bot folder in PAPER, isolated under test_root_dir in TEST)
- Port occupancy refusal and our-child-alive checks in proxy_manager
- OS-level file locks per bot: clean exit of second instance (DB untouched) & auto-release on crash
- Scheduler absolute paths, working directory, and real hung-child timeout
- Non-crashing reflection failure in both Swing and Intraday cycles (zero tokens, zero network)
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from harness.subprocess_runner import INTRADAY_DIR, PYTHON_EXE, SWING_DIR, intraday_code, swing_code
from harness.temp_db import TEMP_DB_ROOT

TEST_ROOT = TEMP_DB_ROOT.parent
TESTS_DIR = Path(__file__).resolve().parent


class TestStage04ProxyAndPorts(unittest.TestCase):
    def test_per_bot_ports_and_timeout_config(self):
        sw_missing_env = str(SWING_DIR / ".env.nonexistent")
        sw = swing_code(
            f"""
            import json
            from pathlib import Path
            from config import load_config
            import proxy_manager

            cfg_test = load_config(overrides={{"TRADING_MODE": "TEST"}})
            assert cfg_test.bot_proxy_port == 18088
            p_test = proxy_manager.get_temp_xray_config_path(cfg_test)
            assert p_test.parent == (cfg_test.test_root_dir / "temp_db").resolve()
            assert p_test.name == "swing_active_xray.json"

            cfg_paper = load_config(
                overrides={{"TRADING_MODE": "PAPER", "GEMINI_API_KEY": "dummy_validation_key"}},
                env_file=Path({sw_missing_env!r}),
            )
            assert cfg_paper.bot_proxy_port == 18088
            p_paper = proxy_manager.get_temp_xray_config_path(cfg_paper)
            assert p_paper == (cfg_paper.base_dir / "_active_xray.json").resolve()
            print("RESULT_JSON:" + json.dumps({{"ok": True}}))
            """
        )
        self.assertTrue(sw["ok"])

        intra_missing_env = str(INTRADAY_DIR / ".env.nonexistent")
        intra = intraday_code(
            f"""
            import json
            from pathlib import Path
            from config import ConfigValidationError, load_config
            import proxy_manager

            cfg_test = load_config(overrides={{"TRADING_MODE": "TEST"}})
            assert cfg_test.bot_proxy_port == 18098
            assert cfg_test.scheduler_child_timeout_sec == 600.0
            p_test = proxy_manager.get_temp_xray_config_path(cfg_test)
            assert p_test.parent == (cfg_test.test_root_dir / "temp_db").resolve()
            assert p_test.name == "intraday_active_xray.json"

            cfg_paper = load_config(
                overrides={{"TRADING_MODE": "PAPER", "GEMINI_API_KEY": "dummy_validation_key"}},
                env_file=Path({intra_missing_env!r}),
            )
            assert cfg_paper.bot_proxy_port == 18098
            p_paper = proxy_manager.get_temp_xray_config_path(cfg_paper)
            assert p_paper == (cfg_paper.base_dir / "_active_xray.json").resolve()

            for bad in ("0", "-5", "inf", "NaN"):
                try:
                    load_config(overrides={{"TRADING_MODE": "TEST", "SCHEDULER_CHILD_TIMEOUT_SEC": bad}})
                    raise AssertionError(f"Expected rejection for SCHEDULER_CHILD_TIMEOUT_SEC={{bad}}")
                except ConfigValidationError:
                    pass

            print("RESULT_JSON:" + json.dumps({{"ok": True}}))
            """
        )
        self.assertTrue(intra["ok"])

    def test_occupied_port_refused_without_launching_xray_both_bots(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            proxies_dir = Path(tmp) / "proxies"
            proxies_dir.mkdir()
            (proxies_dir / "node1.json").write_text(
                json.dumps({"inbounds": [{"protocol": "http", "port": 1080}], "outbounds": []}),
                encoding="utf-8",
            )
            fake_xray = Path(tmp) / "xray.exe"
            fake_xray.write_text("dummy", encoding="utf-8")

            # Hold an ephemeral loopback port in this test process.
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", 0))
            srv.listen(5)
            occupied_port = srv.getsockname()[1]
            try:
                for runner, bot_name in ((swing_code, "swing"), (intraday_code, "intraday")):
                    with self.subTest(bot=bot_name):
                        res = runner(
                            f"""
                            import json, sys
                            sys.path.insert(0, {str(TESTS_DIR)!r})
                            from harness.kill_switch import OfflineGuard
                            from config import load_config
                            import proxy_manager

                            cfg = load_config(overrides={{
                                "TRADING_MODE": "TEST",
                                "TEST_ROOT_DIR": {str(tmp)!r},
                                "BOT_PROXY_PORT": {str(occupied_port)!r},
                                "PROXIES_DIR": {str(proxies_dir)!r},
                                "XRAY_EXE_PATH": {str(fake_xray)!r},
                                "LLM_PROXY": "",
                            }})

                            popen_calls = []
                            orig_popen = proxy_manager.subprocess.Popen
                            orig_reach = proxy_manager._can_reach_google
                            try:
                                with OfflineGuard():
                                    proxy_manager._ACTIVE_PROXY_URL = None
                                    proxy_manager._XRAY_PROC = None
                                    proxy_manager._can_reach_google = lambda url, timeout_sec=None: False
                                    proxy_manager.subprocess.Popen = lambda *a, **kw: popen_calls.append(a)
                                    try:
                                        proxy_manager.ensure_llm_proxy(cfg=cfg)
                                        raise AssertionError("Expected RuntimeError when port is occupied")
                                    except RuntimeError as exc:
                                        assert "already occupied" in str(exc).lower()
                                        assert len(popen_calls) == 0
                            finally:
                                proxy_manager.subprocess.Popen = orig_popen
                                proxy_manager._can_reach_google = orig_reach
                                proxy_manager._XRAY_PROC = None
                                proxy_manager._ACTIVE_PROXY_URL = None

                            print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                            """
                        )
                        self.assertTrue(res["ok"])
            finally:
                srv.close()

    def test_child_alive_required_and_dead_child_not_reused_both_bots(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            proxies_dir = Path(tmp) / "proxies"
            proxies_dir.mkdir()
            (proxies_dir / "node1.json").write_text(
                json.dumps({"inbounds": [{"protocol": "http", "port": 1080}], "outbounds": []}),
                encoding="utf-8",
            )
            fake_xray = Path(tmp) / "xray.exe"
            fake_xray.write_text("dummy", encoding="utf-8")

            # Use a free port by probing ephemeral port and closing it immediately.
            probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            probe.bind(("127.0.0.1", 0))
            free_port = probe.getsockname()[1]
            probe.close()

            for runner, bot_name in ((swing_code, "swing"), (intraday_code, "intraday")):
                with self.subTest(bot=bot_name):
                    res = runner(
                        f"""
                        import json, sys
                        from pathlib import Path
                        sys.path.insert(0, {str(TESTS_DIR)!r})
                        from harness.kill_switch import OfflineGuard
                        from config import load_config
                        import proxy_manager

                        cfg = load_config(overrides={{
                            "TRADING_MODE": "TEST",
                            "TEST_ROOT_DIR": {str(tmp)!r},
                            "BOT_PROXY_PORT": {str(free_port)!r},
                            "PROXIES_DIR": {str(proxies_dir)!r},
                            "XRAY_EXE_PATH": {str(fake_xray)!r},
                            "LLM_PROXY": "",
                        }})

                        class DeadProc:
                            def poll(self): return 1
                            def terminate(self): pass
                            def wait(self, timeout=None): pass
                            def kill(self): pass

                        class FlakyProc:
                            def __init__(self):
                                self.alive = True
                            def poll(self): return None if self.alive else 1
                            def terminate(self): self.alive = False
                            def wait(self, timeout=None): pass
                            def kill(self): self.alive = False

                        orig_popen = proxy_manager.subprocess.Popen
                        orig_reach = proxy_manager._can_reach_google
                        orig_sleep = proxy_manager.time.sleep
                        try:
                            with OfflineGuard():
                                proxy_manager.time.sleep = lambda s: None
                                # Even if another process makes _can_reach_google return True, dead child must fail!
                                proxy_manager._can_reach_google = lambda url, timeout_sec=None: True
                                proxy_manager.subprocess.Popen = lambda *a, **kw: DeadProc()
                                proxy_manager._ACTIVE_PROXY_URL = None
                                proxy_manager._XRAY_PROC = None
                                try:
                                    proxy_manager.ensure_llm_proxy(cfg=cfg)
                                    raise AssertionError("Dead child must not be treated as success")
                                except RuntimeError:
                                    pass
                                assert proxy_manager._ACTIVE_PROXY_URL is None

                                # Now test live child succeeds, writes per-bot temp config (NOT in proxies_dir),
                                # and if that child later dies, cached _ACTIVE_PROXY_URL is NOT reused!
                                proc_live = FlakyProc()
                                proxy_manager.subprocess.Popen = lambda *a, **kw: proc_live
                                url = proxy_manager.ensure_llm_proxy(cfg=cfg)
                                assert url == "http://127.0.0.1:{free_port}"
                                expected_cfg_path = proxy_manager.get_temp_xray_config_path(cfg)
                                assert expected_cfg_path.exists()
                                assert not (Path({str(proxies_dir)!r}) / "_active_xray.json").exists()
                                written = json.loads(expected_cfg_path.read_text(encoding="utf-8"))
                                assert written["inbounds"][0]["port"] == {free_port}

                                # Kill our child; subsequent ensure_llm_proxy must NOT reuse cached URL blindly.
                                proc_live.alive = False
                                popen_restarts = []
                                def restart_popen(*a, **kw):
                                    popen_restarts.append(a)
                                    p2 = FlakyProc()
                                    return p2
                                proxy_manager.subprocess.Popen = restart_popen
                                url2 = proxy_manager.ensure_llm_proxy(cfg=cfg)
                                assert url2 == "http://127.0.0.1:{free_port}"
                                assert len(popen_restarts) == 1
                        finally:
                            proxy_manager.stop_proxy()
                            proxy_manager.subprocess.Popen = orig_popen
                            proxy_manager._can_reach_google = orig_reach
                            proxy_manager.time.sleep = orig_sleep

                        print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                        """
                    )
                    self.assertTrue(res["ok"])

    def test_both_bots_separate_xray_configs_no_collision(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            proxies_dir = Path(tmp) / "proxies"
            proxies_dir.mkdir()
            (proxies_dir / "node1.json").write_text(
                json.dumps({"inbounds": [{"protocol": "http", "port": 1080}], "outbounds": []}),
                encoding="utf-8",
            )
            fake_xray = Path(tmp) / "xray.exe"
            fake_xray.write_text("dummy", encoding="utf-8")

            for runner, expected_port, fname in (
                (swing_code, 18088, "swing_active_xray.json"),
                (intraday_code, 18098, "intraday_active_xray.json"),
            ):
                res = runner(
                    f"""
                    import json, sys
                    sys.path.insert(0, {str(TESTS_DIR)!r})
                    from harness.kill_switch import OfflineGuard
                    from config import load_config
                    import proxy_manager

                    cfg = load_config(overrides={{
                        "TRADING_MODE": "TEST",
                        "TEST_ROOT_DIR": {str(tmp)!r},
                        "PROXIES_DIR": {str(proxies_dir)!r},
                        "XRAY_EXE_PATH": {str(fake_xray)!r},
                        "LLM_PROXY": "",
                    }})
                    assert cfg.bot_proxy_port == {expected_port}

                    class LiveProc:
                        def poll(self): return None
                        def terminate(self): pass
                        def wait(self, timeout=None): pass

                    orig_popen = proxy_manager.subprocess.Popen
                    orig_reach = proxy_manager._can_reach_google
                    orig_sleep = proxy_manager.time.sleep
                    try:
                        with OfflineGuard():
                            proxy_manager._ACTIVE_PROXY_URL = None
                            proxy_manager._XRAY_PROC = None
                            proxy_manager.subprocess.Popen = lambda *a, **kw: LiveProc()
                            proxy_manager._can_reach_google = lambda url, timeout_sec=None: True
                            proxy_manager.time.sleep = lambda s: None
                            url = proxy_manager.ensure_llm_proxy(cfg=cfg)
                            assert url == "http://127.0.0.1:{expected_port}"
                    finally:
                        proxy_manager.stop_proxy()
                        proxy_manager.subprocess.Popen = orig_popen
                        proxy_manager._can_reach_google = orig_reach
                        proxy_manager.time.sleep = orig_sleep

                    print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                    """
                )
                self.assertTrue(res["ok"])

            sw_cfg = json.loads((Path(tmp) / "temp_db" / "swing_active_xray.json").read_text(encoding="utf-8"))
            in_cfg = json.loads((Path(tmp) / "temp_db" / "intraday_active_xray.json").read_text(encoding="utf-8"))
            self.assertEqual(sw_cfg["inbounds"][0]["port"], 18088)
            self.assertEqual(in_cfg["inbounds"][0]["port"], 18098)


class TestStage04FileLocks(unittest.TestCase):
    def _spawn_lock_holder(self, bot_dir: Path, module_name: str, db_path: Path, test_root: Path) -> subprocess.Popen:
        holder_script = textwrap.dedent(
            f"""
            import sys
            sys.path.insert(0, {str(bot_dir)!r})
            from config import load_config
            from {module_name} import BotFileLock, get_lock_path

            cfg = load_config(overrides={{
                "TRADING_MODE": "TEST",
                "TEST_ROOT_DIR": {str(test_root)!r},
                "DATABASE_PATH": {str(db_path)!r},
            }})
            lock = BotFileLock(get_lock_path(cfg))
            assert lock.acquire(), "Holder failed to acquire initial lock"
            print("LOCK_HELD", flush=True)
            sys.stdin.read()
            """
        )
        env = os.environ.copy()
        env["TRADING_MODE"] = "TEST"
        proc = subprocess.Popen(
            [PYTHON_EXE, "-c", holder_script],
            cwd=str(bot_dir),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        ready = proc.stdout.readline().strip()
        if ready != "LOCK_HELD":
            stderr_out = proc.stderr.read()
            proc.kill()
            proc.wait(timeout=5)
            self.fail(f"Lock holder failed to start (stdout={ready!r}): {stderr_out}")
        return proc

    def test_lock_contention_second_instance_exits_cleanly_and_crash_releases_both_bots(self):
        cases = (
            (SWING_DIR, "run_bot", "swing"),
            (INTRADAY_DIR, "run_intraday", "intraday"),
        )
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        for bot_dir, entry_mod, bot_name in cases:
            with self.subTest(bot=bot_name):
                with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
                    db_path = Path(tmp) / "temp_db" / f"{bot_name}_lock_test.db"
                    holder = self._spawn_lock_holder(bot_dir, entry_mod, db_path, Path(tmp))
                    try:
                        # Second instance must exit cleanly (rc=0) without creating/touching DB.
                        env = os.environ.copy()
                        env["TRADING_MODE"] = "TEST"
                        env["TEST_ROOT_DIR"] = tmp
                        env["DATABASE_PATH"] = str(db_path)
                        proc2 = subprocess.run(
                            [PYTHON_EXE, str(bot_dir / f"{entry_mod}.py")],
                            cwd=str(bot_dir),
                            env=env,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            timeout=30,
                        )
                        self.assertEqual(proc2.returncode, 0, proc2.stderr)
                        self.assertIn("already running", proc2.stdout.lower())
                        self.assertFalse(db_path.exists(), "Second instance must not touch DB while locked")
                    finally:
                        # Simulate OS crash (SIGKILL / TerminateProcess) — no clean unlock!
                        holder.kill()
                        holder.wait(timeout=10)
                        for pipe in (holder.stdin, holder.stdout, holder.stderr):
                            if pipe is not None:
                                pipe.close()

                    # Immediately after crash, a new process must acquire the OS lock cleanly.
                    reacquire = textwrap.dedent(
                        f"""
                        import json, sys
                        sys.path.insert(0, {str(bot_dir)!r})
                        from config import load_config
                        from {entry_mod} import BotFileLock, get_lock_path

                        cfg = load_config(overrides={{
                            "TRADING_MODE": "TEST",
                            "TEST_ROOT_DIR": {tmp!r},
                            "DATABASE_PATH": {str(db_path)!r},
                        }})
                        lock = BotFileLock(get_lock_path(cfg))
                        acquired = lock.acquire()
                        lock.release()
                        print("RESULT_JSON:" + json.dumps({{"acquired": acquired}}))
                        """
                    )
                    env3 = os.environ.copy()
                    env3["TRADING_MODE"] = "TEST"
                    proc3 = subprocess.run(
                        [PYTHON_EXE, "-c", reacquire],
                        cwd=str(bot_dir),
                        env=env3,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=30,
                    )
                    self.assertEqual(proc3.returncode, 0, proc3.stderr)
                    payload = json.loads(proc3.stdout.strip().splitlines()[-1].split("RESULT_JSON:", 1)[1])
                    self.assertTrue(payload["acquired"])

    def test_scheduler_lock_contention_exits_cleanly(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            db_path = Path(tmp) / "temp_db" / "sched_lock_test.db"
            holder_script = textwrap.dedent(
                f"""
                import sys
                sys.path.insert(0, {str(INTRADAY_DIR)!r})
                from config import load_config
                from run_intraday import BotFileLock
                from scheduler_15m import get_scheduler_lock_path

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": {tmp!r},
                    "DATABASE_PATH": {str(db_path)!r},
                }})
                lock = BotFileLock(get_scheduler_lock_path(cfg))
                assert lock.acquire()
                print("SCHED_LOCK_HELD", flush=True)
                sys.stdin.read()
                """
            )
            env = os.environ.copy()
            env["TRADING_MODE"] = "TEST"
            holder = subprocess.Popen(
                [PYTHON_EXE, "-c", holder_script],
                cwd=str(INTRADAY_DIR),
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            try:
                self.assertEqual(holder.stdout.readline().strip(), "SCHED_LOCK_HELD")
                env2 = os.environ.copy()
                env2["TRADING_MODE"] = "TEST"
                env2["TEST_ROOT_DIR"] = tmp
                env2["DATABASE_PATH"] = str(db_path)
                proc2 = subprocess.run(
                    [PYTHON_EXE, str(INTRADAY_DIR / "scheduler_15m.py")],
                    cwd=str(INTRADAY_DIR),
                    env=env2,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=30,
                )
                self.assertEqual(proc2.returncode, 0, proc2.stderr)
                self.assertIn("already running", proc2.stdout.lower())
            finally:
                holder.kill()
                holder.wait(timeout=10)
                for pipe in (holder.stdin, holder.stdout, holder.stderr):
                    if pipe is not None:
                        pipe.close()

            # Verify scheduler lock is automatically released after holder crash.
            reacquire_sched = textwrap.dedent(
                f"""
                import json, sys
                sys.path.insert(0, {str(INTRADAY_DIR)!r})
                from config import load_config
                from run_intraday import BotFileLock
                from scheduler_15m import get_scheduler_lock_path

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": {tmp!r},
                    "DATABASE_PATH": {str(db_path)!r},
                }})
                lock = BotFileLock(get_scheduler_lock_path(cfg))
                acquired = lock.acquire()
                lock.release()
                print("RESULT_JSON:" + json.dumps({{"acquired": acquired}}))
                """
            )
            env3 = os.environ.copy()
            env3["TRADING_MODE"] = "TEST"
            proc3 = subprocess.run(
                [PYTHON_EXE, "-c", reacquire_sched],
                cwd=str(INTRADAY_DIR),
                env=env3,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            self.assertEqual(proc3.returncode, 0, proc3.stderr)
            payload = json.loads(proc3.stdout.strip().splitlines()[-1].split("RESULT_JSON:", 1)[1])
            self.assertTrue(payload["acquired"])


class TestStage04SchedulerAndReflection(unittest.TestCase):
    def test_scheduler_uses_absolute_paths_cwd_and_timeout(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as unrelated_cwd:
            # 1) Verify exact subprocess.run arguments from an unrelated working directory.
            res = intraday_code(
                f"""
                import json, sys, types as pytypes
                from pathlib import Path
                from config import load_config
                import scheduler_15m

                cfg = load_config(overrides={{"TRADING_MODE": "TEST"}})
                seen = {{}}
                def fake_run(cmd, **kw):
                    seen["cmd"] = cmd
                    seen["kw"] = kw
                    return pytypes.SimpleNamespace(returncode=0)

                orig_run = scheduler_15m.subprocess.run
                scheduler_15m.subprocess.run = fake_run
                try:
                    rc = scheduler_15m.run_once(cfg)
                finally:
                    scheduler_15m.subprocess.run = orig_run

                assert rc == 0
                assert Path(seen["cmd"][0]).is_absolute()
                assert Path(seen["cmd"][1]) == (Path({str(INTRADAY_DIR)!r}) / "run_intraday.py").resolve()
                assert seen["kw"]["cwd"] == str(Path({str(INTRADAY_DIR)!r}).resolve())
                assert seen["kw"]["timeout"] == 600.0
                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """,
                cwd=Path(unrelated_cwd),
            )
            self.assertTrue(res["ok"])

            # 2) Real hung fake child process terminated by scheduler timeout.
            fake_bot_dir = Path(unrelated_cwd) / "fake_intraday_bot"
            fake_bot_dir.mkdir()
            (fake_bot_dir / "run_intraday.py").write_text(
                "import time\ntime.sleep(30)\n",
                encoding="utf-8",
            )
            res_hung = intraday_code(
                f"""
                import io, json, time
                from contextlib import redirect_stdout
                from dataclasses import replace
                from pathlib import Path
                from config import load_config
                import scheduler_15m

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": {str(unrelated_cwd)!r},
                    "SCHEDULER_CHILD_TIMEOUT_SEC": "0.5",
                }})
                cfg = replace(cfg, base_dir=Path({str(fake_bot_dir)!r}).resolve())

                buf = io.StringIO()
                t0 = time.monotonic()
                with redirect_stdout(buf):
                    rc = scheduler_15m.run_once(cfg)
                elapsed = time.monotonic() - t0
                assert rc is None
                assert elapsed < 5.0, f"Hung child took too long: {{elapsed}}"
                assert "timed out" in buf.getvalue().lower()
                print("RESULT_JSON:" + json.dumps({{"ok": True, "elapsed": elapsed}}))
                """,
                cwd=Path(unrelated_cwd),
            )
            self.assertTrue(res_hung["ok"])

    def test_reflection_failure_logged_and_cycle_continues_both_bots(self):
        TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(TEMP_DB_ROOT)) as tmp:
            # 1) Swing: 2 pending closed trades; trade #1 reflection raises, trade #2 succeeds,
            # and full cycle finishes (Agents 1/2/4 + report written).
            sw_res = swing_code(
                f"""
                import io, json, sys
                from contextlib import redirect_stdout
                from pathlib import Path
                import pandas as pd
                sys.path.insert(0, {str(TESTS_DIR)!r})
                from harness.kill_switch import OfflineGuard
                from config import load_config
                import paper_db, run_bot

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": {str(tmp)!r},
                    "SYMBOLS": "BTC/USDT",
                }})
                paper_db.init_db(cfg=cfg)
                t1 = paper_db.open_paper_trade("BTC/USDT", 100.0, 100.0, 90.0, 120.0, "r1", {{"price": 100.0}}, None, cfg=cfg)
                paper_db.close_paper_trade(t1, 105.0, "TAKE_PROFIT", cfg=cfg)
                t2 = paper_db.open_paper_trade("ETH/USDT", 200.0, 100.0, 180.0, 240.0, "r2", {{"price": 200.0}}, None, cfg=cfg)
                paper_db.close_paper_trade(t2, 210.0, "TAKE_PROFIT", cfg=cfg)

                fake_df = pd.DataFrame([
                    {{"timestamp": i * 86400000, "open": 100, "high": 102, "low": 98, "close": 101, "volume": 100}}
                    for i in range(60)
                ])
                run_bot.fetch_ohlcv_df = lambda sym, timeframe, limit, cfg=None: fake_df
                run_bot.fetch_fear_and_greed = lambda cfg=None: {{"value": 50, "classification": "Neutral"}}
                run_bot.fetch_crypto_news = lambda max_per_feed=5, cfg=None: [{{"title": "News"}}]
                run_bot.get_embedding = lambda text, cfg=None: [0.1, 0.2]

                ref_calls = []
                def fake_agent(system_role, user_prompt, schema, models=None, cfg=None):
                    name = schema.__name__
                    if name == "ReflectionOutput":
                        ref_calls.append(user_prompt)
                        if len(ref_calls) == 1:
                            raise RuntimeError("simulated 503 reflection failure")
                        return schema(mistake_or_success_factor="Wait for trend", lesson_fa="ok"), "fake-m3"
                    if name == "NewsVerificationOutput":
                        return schema(overall_sentiment="neutral", macro_risk_alert=False, key_events=[]), "fake-m1"
                    if name == "MarketStructureOutput":
                        return schema(market_bias="neutral", volatility_state="normal", assets=[], summary_en="ok", summary_fa="ok"), "fake-m2"
                    if name == "TradeDecisionOutput":
                        return schema(action="HOLD", target_symbol=None, confidence=50, reasoning_en="hold", reasoning_fa="hold"), "fake-m4"
                    raise AssertionError(name)

                run_bot.call_agent_json = fake_agent
                buf = io.StringIO()
                with OfflineGuard():
                    with redirect_stdout(buf):
                        run_bot._run_cycle(cfg)

                out = buf.getvalue()
                assert "WARNING: Skipping Trade" in out
                assert "simulated 503 reflection failure" in out
                assert cfg.report_path.exists()
                report = json.loads(cfg.report_path.read_text(encoding="utf-8"))
                assert len(report["new_lessons"]) == 1
                assert report["new_lessons"][0]["trade_id"] == t2
                assert report["agent4_decision"]["action"] == "HOLD"
                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """
            )
            self.assertTrue(sw_res["ok"])

            # 2) Intraday: reflection failure logged, cycle still evaluates Gatekeeper -> Agents 1/2/4 -> report written.
            in_res = intraday_code(
                f"""
                import io, json, sys
                from contextlib import redirect_stdout
                from pathlib import Path
                sys.path.insert(0, {str(TESTS_DIR)!r})
                from harness.kill_switch import OfflineGuard
                from config import load_config
                import paper_db, run_intraday

                cfg = load_config(overrides={{
                    "TRADING_MODE": "TEST",
                    "TEST_ROOT_DIR": {str(tmp)!r},
                    "SYMBOLS": "BTC/USDT",
                }})
                paper_db.init_db(cfg=cfg)
                t1 = paper_db.open_paper_trade("BTC/USDT", 100.0, 100.0, 98.0, 104.0, "r1", {{"price": 100.0}}, None, cfg=cfg)
                paper_db.close_paper_trade(t1, 102.0, "TAKE_PROFIT", cfg=cfg)

                run_intraday.fetch_intraday_snapshot = lambda syms, cfg=None: {{
                    "BTC/USDT": {{
                        "price": 100.0,
                        "m15": {{"rsi14": 25.0, "vol_ratio": 2.0, "change_4bars_pct": 0.5, "ema_cross_up": True}},
                        "h1": {{"rsi14": 45.0, "atr14": 1.0, "change_4bars_pct": 0.5, "trend": "bullish"}},
                        "h4": {{}},
                    }}
                }}
                run_intraday.fetch_cached_news_and_fng = lambda cfg=None: ({{"value": 50}}, [{{"title": "News"}}], True)
                run_intraday.get_embedding = lambda text, cfg=None: [0.1, 0.2]

                def fake_agent(system_role, user_prompt, schema, models=None, cfg=None):
                    name = schema.__name__
                    if name == "ReflectionOutput":
                        raise RuntimeError("simulated intraday reflection crash")
                    if name == "NewsSummary":
                        return schema(sentiment="neutral", macro_risk_alert=False, key_headline_en="News", summary_fa="ok"), "fake-m1"
                    if name == "IntradaySetup":
                        return schema(setup_quality="moderate", bias="neutral", best_candidate="BTC/USDT", note_en="ok", note_fa="ok"), "fake-m2"
                    if name == "TradeDecisionOutput":
                        return schema(action="HOLD", target_symbol=None, confidence=50, reasoning_en="hold", reasoning_fa="hold"), "fake-m4"
                    raise AssertionError(name)

                run_intraday.call_agent_json = fake_agent
                buf = io.StringIO()
                with OfflineGuard():
                    with redirect_stdout(buf):
                        run_intraday._run_cycle(cfg)

                out = buf.getvalue()
                assert "WARNING: Skipping Trade" in out
                assert "simulated intraday reflection crash" in out
                assert cfg.report_path.exists()
                report = json.loads(cfg.report_path.read_text(encoding="utf-8"))
                assert report["agent4_decision"]["action"] == "HOLD"
                print("RESULT_JSON:" + json.dumps({{"ok": True}}))
                """
            )
            self.assertTrue(in_res["ok"])


if __name__ == "__main__":
    unittest.main()
