"""Shared core package for Swing and Intraday crypto paper-trading bots."""

from crypto_core.atomic_io import atomic_write_json, atomic_write_text
from crypto_core.clock import ensure_utc, parse_utc_iso, utc_now, utc_now_iso
from crypto_core.config import BotConfig, ConfigValidationError, get_config, load_config, reset_config_cache
from crypto_core.locking import BotFileLock
from crypto_core.profiles import BotProfile, INTRADAY_PROFILE, SWING_PROFILE

__all__ = [
    "BotConfig",
    "BotFileLock",
    "BotProfile",
    "ConfigValidationError",
    "INTRADAY_PROFILE",
    "SWING_PROFILE",
    "atomic_write_json",
    "atomic_write_text",
    "ensure_utc",
    "get_config",
    "load_config",
    "parse_utc_iso",
    "reset_config_cache",
    "utc_now",
    "utc_now_iso",
]
