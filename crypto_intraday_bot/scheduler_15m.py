from datetime import datetime
from pathlib import Path
import subprocess
import sys
import time

from config import BotConfig, get_config
from crypto_core.locking import BotFileLock
from crypto_core.paths import get_scheduler_lock_path


def run_once(cfg: BotConfig) -> int | None:
    python_exe = str(Path(sys.executable).resolve())
    script_path = str((cfg.base_dir / "run_intraday.py").resolve())
    work_dir = str(cfg.base_dir.resolve())
    try:
        proc = subprocess.run(
            [python_exe, script_path],
            cwd=work_dir,
            timeout=cfg.scheduler_child_timeout_sec,
            check=False,
        )
        if proc.returncode != 0:
            print(f"[Scheduler] WARNING: run_intraday.py exited with code {proc.returncode}.")
        return proc.returncode
    except subprocess.TimeoutExpired:
        print(
            f"[Scheduler] ERROR: run_intraday.py timed out after {cfg.scheduler_child_timeout_sec}s "
            "and was terminated. Continuing to next cycle."
        )
        return None
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"[Scheduler] ERROR launching run_intraday.py: {exc}. Continuing to next cycle.")
        return None


def main() -> None:
    cfg = get_config()
    lock = BotFileLock(get_scheduler_lock_path(cfg))
    if not lock.acquire():
        print(f"[Lock] Another intraday scheduler is already running (lock: {lock.lock_path}). Exiting cleanly.")
        return
    try:
        print(cfg.format_effective_config())
        while True:
            print(
                f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] "
                f"Running intraday check (every {cfg.scheduler_interval_minutes} min)..."
            )
            run_once(cfg)
            print(f"Sleeping {cfg.scheduler_interval_minutes} minutes...")
            time.sleep(cfg.scheduler_interval_minutes * 60)
    finally:
        lock.release()


if __name__ == "__main__":
    main()
