"""Shared configuration loader, validator, and profile-scoped singleton cache."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
import math
import os
from pathlib import Path
from dotenv import dotenv_values

from crypto_core.paths import (
    assert_safe_database_path,
    resolve_database_path,
    resolve_default_proxies_dir,
    resolve_default_test_root,
    resolve_news_cache_path,
    resolve_report_path,
    validate_test_root_dir,
)
from crypto_core.profiles import BotProfile

ALLOWED_TRADING_MODES = ("PAPER", "TEST")
_CACHED_CONFIGS: dict[str, BotConfig] = {}
_INTERNAL_SUMMARY_FIELDS = frozenset({"expected_bot_type", "other_bot_dir", "unenforced_fields"})


class ConfigValidationError(ValueError):
    """Raised when configuration values are invalid or unsafe."""


def _read_dotenv_file(env_path: Path) -> dict[str, str]:
    """Read a .env file into a plain dict without mutating os.environ."""
    if not env_path.exists():
        return {}
    return {k: v for k, v in dotenv_values(env_path).items() if v is not None}


def _get_str(env: dict[str, str], key: str, default: str) -> str:
    val = env.get(key)
    if val is None or val.strip() == "":
        return default
    return val.strip()


def _get_int(env: dict[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as e:
        raise ConfigValidationError(f"Invalid integer for {key}: {raw!r}") from e


def _get_float(env: dict[str, str], key: str, default: float) -> float:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        val = float(raw.strip())
    except ValueError as e:
        raise ConfigValidationError(f"Invalid float for {key}: {raw!r}") from e
    if not math.isfinite(val):
        raise ConfigValidationError(
            f"{key} must be a finite number (inf, -inf, and NaN are not allowed): {raw!r}"
        )
    return val


def _get_csv_tuple(env: dict[str, str], key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    items = tuple(x.strip() for x in raw.split(",") if x.strip())
    if not items:
        raise ConfigValidationError(f"{key} cannot be empty")
    return items


def _mask_llm_proxy(value: str) -> str:
    """Never reveal the proxy URL or any credential it may embed."""
    if not value:
        return "<unset>"
    if "@" in value:
        return "<set> (credentials masked)"
    return "<set> (masked)"


@dataclass(frozen=True)
class BotConfig:
    bot_type: str
    trading_mode: str
    base_dir: Path
    database_path: Path
    test_root_dir: Path
    report_path: Path
    news_cache_path: Path

    strategy_version: str
    prompt_version: str
    risk_version: str
    execution_version: str
    memory_schema_version: str

    symbols: tuple[str, ...]
    analysis_timeframe: str
    replay_timeframe: str

    initial_balance_usdt: float
    max_open_positions: int
    risk_per_trade_pct: float
    max_portfolio_risk_pct: float
    max_position_pct: float
    sl_min_pct: float
    sl_max_pct: float
    sl_atr_multiplier: float
    rr_multiplier: float
    min_confidence_to_buy: int
    max_hold_hours: int
    min_trade_usdt: float

    buy_fee_rate: float
    sell_fee_rate: float
    entry_slippage_rate: float
    exit_slippage_rate: float
    sl_slippage_rate: float
    stress_slippage_rate: float

    market_data_timeout_sec: float
    news_timeout_sec: float
    llm_timeout_sec: float
    proxy_check_timeout_sec: float
    sqlite_busy_timeout_ms: int
    news_cache_ttl_sec: int
    scheduler_interval_minutes: int
    scheduler_child_timeout_sec: float

    agent1_models: tuple[str, ...]
    agent2_models: tuple[str, ...]
    agent3_models: tuple[str, ...]
    agent4_models: tuple[str, ...]
    embedding_models: tuple[str, ...]

    gemini_api_key: str
    llm_proxy: str
    proxies_dir: Path
    xray_exe_path: Path
    bot_proxy_port: int

    expected_bot_type: str = field(repr=False)
    other_bot_dir: Path = field(repr=False)
    unenforced_fields: tuple[str, ...] = field(default=(), repr=False)

    def _validate_test_root_dir(self) -> None:
        validate_test_root_dir(
            self.test_root_dir,
            self.base_dir,
            self.other_bot_dir,
            error_cls=ConfigValidationError,
        )

    def assert_safe_database_path(self) -> None:
        assert_safe_database_path(
            self.database_path,
            self.trading_mode,
            self.base_dir,
            self.other_bot_dir,
            self.test_root_dir,
            error_cls=ConfigValidationError,
        )

    def validate(self) -> None:
        if self.bot_type != self.expected_bot_type:
            raise ConfigValidationError(
                f"BOT_TYPE mismatch: expected '{self.expected_bot_type}', got '{self.bot_type}'."
            )

        if self.trading_mode == "LIVE":
            raise ConfigValidationError(
                "SAFETY BLOCK: TRADING_MODE='LIVE' is strictly disabled in this system. Allowed modes: PAPER, TEST."
            )
        if self.trading_mode not in ALLOWED_TRADING_MODES:
            raise ConfigValidationError(
                f"Invalid TRADING_MODE={self.trading_mode!r}. Allowed modes: {ALLOWED_TRADING_MODES}."
            )

        for float_name in (
            "initial_balance_usdt",
            "risk_per_trade_pct",
            "max_portfolio_risk_pct",
            "max_position_pct",
            "sl_min_pct",
            "sl_max_pct",
            "sl_atr_multiplier",
            "rr_multiplier",
            "min_trade_usdt",
            "buy_fee_rate",
            "sell_fee_rate",
            "entry_slippage_rate",
            "exit_slippage_rate",
            "sl_slippage_rate",
            "stress_slippage_rate",
            "market_data_timeout_sec",
            "news_timeout_sec",
            "llm_timeout_sec",
            "proxy_check_timeout_sec",
            "scheduler_child_timeout_sec",
        ):
            if not math.isfinite(getattr(self, float_name)):
                raise ConfigValidationError(
                    f"{float_name.upper()} must be a finite number (inf, -inf, and NaN are not allowed)."
                )

        self._validate_test_root_dir()
        self.assert_safe_database_path()

        for ver_name, ver_val in [
            ("STRATEGY_VERSION", self.strategy_version),
            ("PROMPT_VERSION", self.prompt_version),
            ("RISK_VERSION", self.risk_version),
            ("EXECUTION_VERSION", self.execution_version),
            ("MEMORY_SCHEMA_VERSION", self.memory_schema_version),
        ]:
            if not ver_val:
                raise ConfigValidationError(f"{ver_name} cannot be empty.")

        for sym in self.symbols:
            if "/" not in sym or len(sym) < 5:
                raise ConfigValidationError(f"Invalid trading symbol format: {sym!r} (expected e.g. 'BTC/USDT').")

        if self.initial_balance_usdt <= 0:
            raise ConfigValidationError("INITIAL_BALANCE_USDT must be > 0.")
        if self.min_trade_usdt <= 0:
            raise ConfigValidationError("MIN_TRADE_USDT must be > 0.")
        if self.max_open_positions < 1:
            raise ConfigValidationError("MAX_OPEN_POSITIONS must be >= 1.")
        if not (0 < self.risk_per_trade_pct <= 0.10):
            raise ConfigValidationError("RISK_PER_TRADE_PCT must be between 0 (exclusive) and 0.10.")
        if not (self.risk_per_trade_pct <= self.max_portfolio_risk_pct <= 0.25):
            raise ConfigValidationError(
                "MAX_PORTFOLIO_RISK_PCT must be >= RISK_PER_TRADE_PCT and <= 0.25."
            )
        if not (0 < self.max_position_pct <= 1.0):
            raise ConfigValidationError("MAX_POSITION_PCT must be between 0 (exclusive) and 1.0.")
        if not (0 < self.sl_min_pct < self.sl_max_pct <= 0.50):
            raise ConfigValidationError("Must satisfy: 0 < SL_MIN_PCT < SL_MAX_PCT <= 0.50.")
        if not (self.sl_atr_multiplier > 0):
            raise ConfigValidationError("SL_ATR_MULTIPLIER must be a finite number > 0.")
        if self.rr_multiplier < 0.5:
            raise ConfigValidationError("RR_MULTIPLIER must be >= 0.5.")
        if not (0 <= self.min_confidence_to_buy <= 100):
            raise ConfigValidationError("MIN_CONFIDENCE_TO_BUY must be between 0 and 100.")
        if self.max_hold_hours <= 0:
            raise ConfigValidationError("MAX_HOLD_HOURS must be > 0.")

        for rate_name, rate_val in [
            ("BUY_FEE_RATE", self.buy_fee_rate),
            ("SELL_FEE_RATE", self.sell_fee_rate),
            ("ENTRY_SLIPPAGE_RATE", self.entry_slippage_rate),
            ("EXIT_SLIPPAGE_RATE", self.exit_slippage_rate),
            ("SL_SLIPPAGE_RATE", self.sl_slippage_rate),
            ("STRESS_SLIPPAGE_RATE", self.stress_slippage_rate),
        ]:
            if not (0.0 <= rate_val <= 0.05):
                raise ConfigValidationError(f"{rate_name} must be between 0.0 and 0.05 (5%), got {rate_val}.")

        for t_name, t_val in [
            ("MARKET_DATA_TIMEOUT_SEC", self.market_data_timeout_sec),
            ("NEWS_TIMEOUT_SEC", self.news_timeout_sec),
            ("LLM_TIMEOUT_SEC", self.llm_timeout_sec),
            ("PROXY_CHECK_TIMEOUT_SEC", self.proxy_check_timeout_sec),
            ("SQLITE_BUSY_TIMEOUT_MS", self.sqlite_busy_timeout_ms),
            ("SCHEDULER_CHILD_TIMEOUT_SEC", self.scheduler_child_timeout_sec),
        ]:
            if t_val <= 0:
                raise ConfigValidationError(f"{t_name} must be > 0.")

        if self.news_cache_ttl_sec <= 0:
            raise ConfigValidationError("NEWS_CACHE_TTL_SECONDS must be > 0.")
        if self.scheduler_interval_minutes <= 0:
            raise ConfigValidationError("SCHEDULER_INTERVAL_MINUTES must be > 0.")

        if not (1024 <= self.bot_proxy_port <= 65535):
            raise ConfigValidationError("BOT_PROXY_PORT must be between 1024 and 65535.")

    def safe_summary(self) -> dict[str, str]:
        """Return the effective configuration with secrets masked and unenforced fields labeled."""
        summary: dict[str, str] = {}
        for f in fields(self):
            name = f.name
            if name in _INTERNAL_SUMMARY_FIELDS:
                continue
            value = getattr(self, name)
            if name == "gemini_api_key":
                rendered = "<set>" if value else "<unset>"
            elif name == "llm_proxy":
                rendered = _mask_llm_proxy(value)
            elif isinstance(value, tuple):
                rendered = ", ".join(str(x) for x in value)
            else:
                rendered = str(value)
            if name in self.unenforced_fields:
                rendered = f"{rendered} (declared, not enforced)"
            summary[name] = rendered
        return summary

    def format_effective_config(self) -> str:
        lines = [f"=== Effective Configuration [{self.bot_type} | {self.trading_mode}] ==="]
        for name, rendered in self.safe_summary().items():
            lines.append(f"{name}: {rendered}")
        lines.append(
            'Note: "(declared, not enforced)" means the value is read and validated '
            "but does not yet change runtime behavior at this stage."
        )
        return "\n".join(lines)


def load_config(
    profile: BotProfile,
    overrides: dict[str, str | None] | None = None,
    env_file: str | Path | None = None,
    base_dir: Path | None = None,
) -> BotConfig:
    resolved_base_dir = (base_dir or profile.default_base_dir).resolve()
    env = dict(os.environ)
    removed: set[str] = set()
    if overrides:
        for k, v in overrides.items():
            if v is None:
                env.pop(k, None)
                removed.add(k)
            else:
                env[k] = str(v)

    # Decide the effective mode BEFORE touching any .env file: TEST must never read one.
    effective_mode = _get_str(env, "TRADING_MODE", "PAPER").upper()
    if effective_mode != "TEST":
        dotenv_path = Path(env_file) if env_file is not None else (resolved_base_dir / ".env")
        for k, v in _read_dotenv_file(dotenv_path).items():
            if k not in env and k not in removed:
                env[k] = v

    bot_type = _get_str(env, "BOT_TYPE", profile.bot_type).lower()
    trading_mode = _get_str(env, "TRADING_MODE", "PAPER").upper()
    test_root_dir = Path(_get_str(env, "TEST_ROOT_DIR", str(resolve_default_test_root()))).resolve()

    database_path = resolve_database_path(
        env.get("DATABASE_PATH", ""),
        trading_mode,
        profile.bot_type,
        resolved_base_dir,
        test_root_dir,
    )
    report_path = resolve_report_path(trading_mode, profile.bot_type, resolved_base_dir, test_root_dir)
    news_cache_path = resolve_news_cache_path(trading_mode, profile.bot_type, resolved_base_dir, test_root_dir)

    proxies_dir = Path(_get_str(env, "PROXIES_DIR", str(resolve_default_proxies_dir()))).resolve()
    xray_exe_path = Path(_get_str(env, "XRAY_EXE_PATH", str(proxies_dir / "xray.exe"))).resolve()

    cfg = BotConfig(
        bot_type=bot_type,
        trading_mode=trading_mode,
        base_dir=resolved_base_dir,
        database_path=database_path,
        test_root_dir=test_root_dir,
        report_path=report_path,
        news_cache_path=news_cache_path,
        strategy_version=_get_str(env, "STRATEGY_VERSION", profile.strategy_version),
        prompt_version=_get_str(env, "PROMPT_VERSION", profile.prompt_version),
        risk_version=_get_str(env, "RISK_VERSION", profile.risk_version),
        execution_version=_get_str(env, "EXECUTION_VERSION", profile.execution_version),
        memory_schema_version=_get_str(env, "MEMORY_SCHEMA_VERSION", profile.memory_schema_version),
        symbols=_get_csv_tuple(env, "SYMBOLS", profile.symbols),
        analysis_timeframe=_get_str(env, "ANALYSIS_TIMEFRAME", profile.analysis_timeframe),
        replay_timeframe=_get_str(env, "REPLAY_TIMEFRAME", profile.replay_timeframe),
        initial_balance_usdt=_get_float(env, "INITIAL_BALANCE_USDT", profile.initial_balance_usdt),
        max_open_positions=_get_int(env, "MAX_OPEN_POSITIONS", profile.max_open_positions),
        risk_per_trade_pct=_get_float(env, "RISK_PER_TRADE_PCT", profile.risk_per_trade_pct),
        max_portfolio_risk_pct=_get_float(env, "MAX_PORTFOLIO_RISK_PCT", profile.max_portfolio_risk_pct),
        max_position_pct=_get_float(env, "MAX_POSITION_PCT", profile.max_position_pct),
        sl_min_pct=_get_float(env, "SL_MIN_PCT", profile.sl_min_pct),
        sl_max_pct=_get_float(env, "SL_MAX_PCT", profile.sl_max_pct),
        sl_atr_multiplier=_get_float(env, "SL_ATR_MULTIPLIER", profile.sl_atr_multiplier),
        rr_multiplier=_get_float(env, "RR_MULTIPLIER", profile.rr_multiplier),
        min_confidence_to_buy=_get_int(env, "MIN_CONFIDENCE_TO_BUY", profile.min_confidence_to_buy),
        max_hold_hours=_get_int(env, "MAX_HOLD_HOURS", profile.max_hold_hours),
        min_trade_usdt=_get_float(env, "MIN_TRADE_USDT", profile.min_trade_usdt),
        buy_fee_rate=_get_float(env, "BUY_FEE_RATE", profile.buy_fee_rate),
        sell_fee_rate=_get_float(env, "SELL_FEE_RATE", profile.sell_fee_rate),
        entry_slippage_rate=_get_float(env, "ENTRY_SLIPPAGE_RATE", profile.entry_slippage_rate),
        exit_slippage_rate=_get_float(env, "EXIT_SLIPPAGE_RATE", profile.exit_slippage_rate),
        sl_slippage_rate=_get_float(env, "SL_SLIPPAGE_RATE", profile.sl_slippage_rate),
        stress_slippage_rate=_get_float(env, "STRESS_SLIPPAGE_RATE", profile.stress_slippage_rate),
        market_data_timeout_sec=_get_float(env, "MARKET_DATA_TIMEOUT_SEC", profile.market_data_timeout_sec),
        news_timeout_sec=_get_float(env, "NEWS_TIMEOUT_SEC", profile.news_timeout_sec),
        llm_timeout_sec=_get_float(env, "LLM_TIMEOUT_SEC", profile.llm_timeout_sec),
        proxy_check_timeout_sec=_get_float(env, "PROXY_CHECK_TIMEOUT_SEC", profile.proxy_check_timeout_sec),
        sqlite_busy_timeout_ms=_get_int(env, "SQLITE_BUSY_TIMEOUT_MS", profile.sqlite_busy_timeout_ms),
        news_cache_ttl_sec=_get_int(env, "NEWS_CACHE_TTL_SECONDS", profile.news_cache_ttl_sec),
        scheduler_interval_minutes=_get_int(env, "SCHEDULER_INTERVAL_MINUTES", profile.scheduler_interval_minutes),
        scheduler_child_timeout_sec=_get_float(env, "SCHEDULER_CHILD_TIMEOUT_SEC", profile.scheduler_child_timeout_sec),
        agent1_models=_get_csv_tuple(env, "AGENT1_MODELS", profile.agent1_models),
        agent2_models=_get_csv_tuple(env, "AGENT2_MODELS", profile.agent2_models),
        agent3_models=_get_csv_tuple(env, "AGENT3_MODELS", profile.agent3_models),
        agent4_models=_get_csv_tuple(env, "AGENT4_MODELS", profile.agent4_models),
        embedding_models=_get_csv_tuple(env, "EMBEDDING_MODELS", profile.embedding_models),
        gemini_api_key=_get_str(env, "GEMINI_API_KEY", ""),
        llm_proxy=_get_str(env, "LLM_PROXY", ""),
        proxies_dir=proxies_dir,
        xray_exe_path=xray_exe_path,
        bot_proxy_port=_get_int(env, "BOT_PROXY_PORT", profile.bot_proxy_port),
        expected_bot_type=profile.bot_type,
        other_bot_dir=profile.other_bot_dir,
        unenforced_fields=profile.unenforced_fields,
    )
    cfg.validate()
    return cfg


def get_config(profile: BotProfile, base_dir: Path | None = None) -> BotConfig:
    key = profile.bot_type
    if key not in _CACHED_CONFIGS:
        _CACHED_CONFIGS[key] = load_config(profile, base_dir=base_dir)
    return _CACHED_CONFIGS[key]


def reset_config_cache(profile: BotProfile | None = None) -> None:
    """Clear the cached config singleton for one profile (or all profiles)."""
    if profile is None:
        _CACHED_CONFIGS.clear()
    else:
        _CACHED_CONFIGS.pop(profile.bot_type, None)
