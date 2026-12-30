r"""Fresh temporary database helper for Stage 0.3 tests.

Every TempDB creates a brand-new SQLite file strictly under
`TEMP_DB_ROOT` (canonical `D:\crypto_tests\temp_db\` on the Owner's Windows PC,
or `<tempdir>/crypto_tests/temp_db` in CI/Linux) and removes it (plus any
-wal/-shm/journal sidecars) when the context exits. Tests must never point at
the real PAPER databases.
"""

from __future__ import annotations

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from crypto_core.paths import resolve_default_test_root

TEMP_DB_ROOT = resolve_default_test_root() / "temp_db"


@contextmanager
def TempDB(prefix: str = "temp"):
    r"""Yield a fresh DB file path under TEMP_DB_ROOT, cleaned up on exit."""
    TEMP_DB_ROOT.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(dir=str(TEMP_DB_ROOT), prefix=prefix + "_", suffix=".db")
    os.close(fd)
    os.unlink(path)  # let SQLite create the file itself on first connect
    path_obj = Path(path)
    try:
        yield path_obj
    finally:
        for sidecar in ("", "-wal", "-shm", "-journal"):
            candidate = Path(str(path_obj) + sidecar)
            if candidate.exists():
                candidate.unlink(missing_ok=True)


def cfg_overrides(db_path, test_root_dir=None, **extra):
    """Build env overrides for `load_config` in TEST mode pointing at a temp DB."""
    overrides = {
        "TRADING_MODE": "TEST",
        "TEST_ROOT_DIR": str(TEMP_DB_ROOT if test_root_dir is None else test_root_dir),
        "DATABASE_PATH": str(db_path),
    }
    overrides.update({k: str(v) for k, v in extra.items()})
    return overrides
