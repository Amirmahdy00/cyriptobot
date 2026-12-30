"""Thin Intraday configuration wrapper delegating to crypto_core."""

from __future__ import annotations

from pathlib import Path

from crypto_core.clock import ensure_utc, parse_utc_iso, utc_now, utc_now_iso
from crypto_core.config import (
    ALLOWED_TRADING_MODES,
    BotConfig,
    ConfigValidationError,
    get_config as _core_get_config,
    load_config as _core_load_config,
    reset_config_cache as _core_reset_config_cache,
)
from crypto_core.profiles import INTRADAY_PROFILE

BASE_DIR = Path(__file__).resolve().parent
OTHER_BOT_DIR = INTRADAY_PROFILE.other_bot_dir
EXPECTED_BOT_TYPE = INTRADAY_PROFILE.bot_type


def load_config(
    overrides: dict[str, str | None] | None = None,
    env_file: str | Path | None = None,
) -> BotConfig:
    return _core_load_config(INTRADAY_PROFILE, overrides=overrides, env_file=env_file, base_dir=BASE_DIR)


def get_config() -> BotConfig:
    return _core_get_config(INTRADAY_PROFILE, base_dir=BASE_DIR)


def reset_config_cache() -> None:
    _core_reset_config_cache(INTRADAY_PROFILE)


__all__ = [
    "ALLOWED_TRADING_MODES",
    "BASE_DIR",
    "BotConfig",
    "ConfigValidationError",
    "EXPECTED_BOT_TYPE",
    "OTHER_BOT_DIR",
    "ensure_utc",
    "get_config",
    "load_config",
    "parse_utc_iso",
    "reset_config_cache",
    "utc_now",
    "utc_now_iso",
]
