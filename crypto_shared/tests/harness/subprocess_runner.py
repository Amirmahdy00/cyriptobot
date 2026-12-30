"""Isolated subprocess runner for Swing and Intraday bots.

Both bots share module names (`config`, `market_data`, `risk_engine`, ...), so
each bot's code runs in its own `python -c` subprocess with cwd set to that
bot's directory. Production code is only imported inside those subprocesses;
the main test process never imports a bot package.

Returns the dict emitted by the child as `RESULT_JSON: {...}` on stdout.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

from harness.temp_db import TEMP_DB_ROOT

_WINDOWS_VENV_PY = Path(r"D:\crypto_ai_bot\venv\Scripts\python.exe")
PYTHON_EXE = str(_WINDOWS_VENV_PY) if _WINDOWS_VENV_PY.exists() else sys.executable


def _resolve_workspace_root() -> Path:
    env_root = os.environ.get("CRYPTO_WORKSPACE_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    if Path(r"D:\crypto_ai_bot").exists():
        return Path("D:\\").resolve()
    return Path(__file__).resolve().parents[3]


WORKSPACE_ROOT = _resolve_workspace_root()
SWING_DIR = (WORKSPACE_ROOT / "crypto_ai_bot").resolve()
INTRADAY_DIR = (WORKSPACE_ROOT / "crypto_intraday_bot").resolve()

_TEST_ROOT = str(TEMP_DB_ROOT)


def run_bot_code(
    bot_dir: Path,
    code: str,
    env_overrides: dict[str, str | None] | None = None,
    cwd: Path | None = None,
    timeout: int = 120,
) -> dict:
    """Execute `code` in an isolated subprocess for `bot_dir`.

    The child runs in TEST mode (never reads real `.env`, never touches real
    PAPER databases) with `bot_dir` first on sys.path and cwd=`bot_dir`.
    """
    preamble = textwrap.dedent(
        f"""
        import json, sys
        bot_dir = {str(bot_dir)!r}
        if bot_dir not in sys.path:
            sys.path.insert(0, bot_dir)
        """
    )
    full_script = preamble + "\n" + textwrap.dedent(code)
    env = os.environ.copy()
    env["TRADING_MODE"] = "TEST"
    env.setdefault("TEST_ROOT_DIR", _TEST_ROOT)
    shared_dir = str((WORKSPACE_ROOT / "crypto_shared").resolve())
    existing_pp = env.get("PYTHONPATH", "")
    if existing_pp:
        parts = existing_pp.split(os.pathsep)
        if shared_dir not in parts:
            env["PYTHONPATH"] = shared_dir + os.pathsep + existing_pp
    else:
        env["PYTHONPATH"] = shared_dir
    if env_overrides:
        for key, value in env_overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = str(value)

    proc = subprocess.run(
        [PYTHON_EXE, "-c", full_script],
        cwd=str(cwd or bot_dir),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Subprocess failed (bot={bot_dir.name}, rc={proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith("RESULT_JSON:"):
            return json.loads(line[len("RESULT_JSON:"):])
    return {"stdout": proc.stdout, "stderr": proc.stderr}


def swing_code(code: str, **overrides) -> dict:
    return run_bot_code(SWING_DIR, code, env_overrides=overrides)


def intraday_code(code: str, **overrides) -> dict:
    return run_bot_code(INTRADAY_DIR, code, env_overrides=overrides)
