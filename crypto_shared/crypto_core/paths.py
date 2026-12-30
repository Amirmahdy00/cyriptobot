"""Safe path resolution and PAPER/TEST isolation checks."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

_WINDOWS_CANONICAL_ROOT = Path("D:\\")
_WINDOWS_CANONICAL_PRIMARY_DIR = Path(r"D:\crypto_ai_bot")
_WINDOWS_CANONICAL_TEST_ROOT = Path(r"D:\crypto_tests")
_WINDOWS_CANONICAL_PROXIES_DIR = Path(r"D:\crypto_proxies")


def is_canonical_windows_layout() -> bool:
    """Return True when running on the canonical D:\\ Windows workspace layout."""
    return (
        not os.environ.get("CRYPTO_WORKSPACE_ROOT", "").strip()
        and _WINDOWS_CANONICAL_PRIMARY_DIR.exists()
    )


def resolve_workspace_root() -> Path:
    """Resolve the workspace root directory containing both bot folders and crypto_shared."""
    override = os.environ.get("CRYPTO_WORKSPACE_ROOT", "").strip()
    if override:
        return Path(override).resolve()
    if _WINDOWS_CANONICAL_PRIMARY_DIR.exists():
        return _WINDOWS_CANONICAL_ROOT.resolve()
    return Path(__file__).resolve().parents[2]


def resolve_default_test_root() -> Path:
    """Resolve the default disposable TEST root directory."""
    if is_canonical_windows_layout():
        return _WINDOWS_CANONICAL_TEST_ROOT.resolve()
    return (Path(tempfile.gettempdir()) / "crypto_tests").resolve()


def resolve_default_proxies_dir() -> Path:
    """Resolve the default proxies directory."""
    if is_canonical_windows_layout():
        return _WINDOWS_CANONICAL_PROXIES_DIR.resolve()
    return (resolve_workspace_root() / "crypto_proxies").resolve()


def validate_test_root_dir(
    test_root_dir: Path,
    base_dir: Path,
    other_bot_dir: Path,
    error_cls: type[Exception] = ValueError,
) -> None:
    resolved = test_root_dir.resolve()
    resolved_base = base_dir.resolve()
    resolved_other = other_bot_dir.resolve()

    if resolved == Path(resolved.anchor):
        raise error_cls(
            f"SAFETY BLOCK: TEST_ROOT_DIR ({resolved}) must not be a filesystem drive root."
        )
    if resolved_base.is_relative_to(resolved) or resolved_other.is_relative_to(resolved):
        raise error_cls(
            f"SAFETY BLOCK: TEST_ROOT_DIR ({resolved}) must not equal or contain a bot folder."
        )
    if resolved.is_relative_to(resolved_base) or resolved.is_relative_to(resolved_other):
        raise error_cls(
            f"SAFETY BLOCK: TEST_ROOT_DIR ({resolved}) must not be inside a bot folder."
        )


def assert_safe_database_path(
    database_path: Path,
    trading_mode: str,
    base_dir: Path,
    other_bot_dir: Path,
    test_root_dir: Path,
    error_cls: type[Exception] = ValueError,
) -> None:
    main_paper_db = (base_dir / "bot_data.db").resolve()
    resolved_db = database_path.resolve()
    resolved_test_root = test_root_dir.resolve()
    resolved_base = base_dir.resolve()
    resolved_other = other_bot_dir.resolve()

    if resolved_db.is_relative_to(resolved_other):
        raise error_cls(
            f"SAFETY BLOCK: DATABASE_PATH ({resolved_db}) must not be inside the other bot's folder ({resolved_other})."
        )

    if trading_mode == "TEST":
        if resolved_db == main_paper_db:
            raise error_cls(
                f"SAFETY BLOCK: TEST mode cannot connect to main PAPER database ({main_paper_db})."
            )
        if resolved_db.is_relative_to(resolved_base):
            raise error_cls(
                f"SAFETY BLOCK: In TEST mode, DATABASE_PATH ({resolved_db}) must not be inside the bot folder ({resolved_base})."
            )
        if not resolved_db.is_relative_to(resolved_test_root):
            raise error_cls(
                f"SAFETY BLOCK: In TEST mode, DATABASE_PATH ({resolved_db}) must be inside {resolved_test_root}."
            )
    elif trading_mode == "PAPER":
        if resolved_db.is_relative_to(resolved_test_root):
            raise error_cls(
                f"CONFIG ERROR: PAPER mode cannot use TEST directory database ({resolved_db})."
            )


def resolve_database_path(
    raw_db: str,
    trading_mode: str,
    bot_type: str,
    base_dir: Path,
    test_root_dir: Path,
) -> Path:
    cleaned = raw_db.strip()
    if cleaned:
        p = Path(cleaned)
        database_path = p if p.is_absolute() else (base_dir / p)
        return database_path.resolve()
    if trading_mode == "TEST":
        return (test_root_dir / "temp_db" / f"{bot_type}_test.db").resolve()
    return (base_dir / "bot_data.db").resolve()


def resolve_report_path(trading_mode: str, bot_type: str, base_dir: Path, test_root_dir: Path) -> Path:
    if trading_mode == "TEST":
        return (test_root_dir / "reports" / f"{bot_type}_last_run_report.json").resolve()
    return (base_dir / "last_run_report.json").resolve()


def resolve_news_cache_path(trading_mode: str, bot_type: str, base_dir: Path, test_root_dir: Path) -> Path:
    if trading_mode == "TEST":
        return (test_root_dir / "temp_db" / f"{bot_type}_news_cache.json").resolve()
    return (base_dir / "news_cache.json").resolve()


def get_temp_xray_config_path(cfg) -> Path:
    """Return per-bot temp Xray config path (isolated under test_root_dir in TEST mode)."""
    if cfg.trading_mode == "TEST":
        return (cfg.test_root_dir / "temp_db" / f"{cfg.bot_type}_active_xray.json").resolve()
    return (cfg.base_dir / "_active_xray.json").resolve()


def get_bot_lock_path(cfg) -> Path:
    """Return per-bot OS lock path (isolated next to database_path in TEST mode)."""
    if cfg.trading_mode == "TEST":
        return cfg.database_path.with_suffix(".lock").resolve()
    return (cfg.base_dir / f".{cfg.bot_type}.lock").resolve()


def get_scheduler_lock_path(cfg) -> Path:
    """Return scheduler OS lock path (isolated next to database_path in TEST mode)."""
    if cfg.trading_mode == "TEST":
        return cfg.database_path.with_name(f"{cfg.database_path.stem}_scheduler.lock").resolve()
    return (cfg.base_dir / ".scheduler_15m.lock").resolve()
