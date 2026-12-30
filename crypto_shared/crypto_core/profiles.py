"""Bot profile definitions supplying identity and default parameters."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from crypto_core.paths import resolve_workspace_root

_WORKSPACE_ROOT = resolve_workspace_root()
_SWING_DIR = (_WORKSPACE_ROOT / "crypto_ai_bot").resolve()
_INTRADAY_DIR = (_WORKSPACE_ROOT / "crypto_intraday_bot").resolve()


@dataclass(frozen=True)
class BotProfile:
    bot_type: str
    default_base_dir: Path
    other_bot_dir: Path
    unenforced_fields: tuple[str, ...]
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
    bot_proxy_port: int
    has_scheduler_settings: bool = False


SWING_PROFILE = BotProfile(
    bot_type="swing",
    default_base_dir=_SWING_DIR,
    other_bot_dir=_INTRADAY_DIR,
    unenforced_fields=(
        "max_portfolio_risk_pct",
        "entry_slippage_rate",
        "exit_slippage_rate",
        "sl_slippage_rate",
        "stress_slippage_rate",
        "buy_fee_rate",
        "sell_fee_rate",
    ),
    strategy_version="swing_v1.0.0",
    prompt_version="v1.0.0",
    risk_version="v1.0.0",
    execution_version="v1.0.0",
    memory_schema_version="v1.0.0",
    symbols=("BTC/USDT", "ETH/USDT", "SOL/USDT"),
    analysis_timeframe="1d",
    replay_timeframe="15m",
    initial_balance_usdt=1000.0,
    max_open_positions=2,
    risk_per_trade_pct=0.02,
    max_portfolio_risk_pct=0.02,
    max_position_pct=0.35,
    sl_min_pct=0.04,
    sl_max_pct=0.12,
    sl_atr_multiplier=1.8,
    rr_multiplier=2.2,
    min_confidence_to_buy=65,
    max_hold_hours=336,
    min_trade_usdt=20.0,
    buy_fee_rate=0.001,
    sell_fee_rate=0.001,
    entry_slippage_rate=0.0005,
    exit_slippage_rate=0.0005,
    sl_slippage_rate=0.001,
    stress_slippage_rate=0.003,
    market_data_timeout_sec=10.0,
    news_timeout_sec=10.0,
    llm_timeout_sec=45.0,
    proxy_check_timeout_sec=6.0,
    sqlite_busy_timeout_ms=5000,
    news_cache_ttl_sec=5400,
    scheduler_interval_minutes=15,
    scheduler_child_timeout_sec=600.0,
    agent1_models=("gemini-3.5-flash-lite", "gemma-4-31b-it", "gemini-3.6-flash"),
    agent2_models=("gemini-3.5-flash-lite", "gemini-3.6-flash", "gemma-4-31b-it"),
    agent3_models=("gemini-3.5-flash-lite", "gemma-4-31b-it", "gemini-3.8-flash"),
    agent4_models=("gemini-4-hydrogen", "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"),
    embedding_models=("gemini-embedding-001", "gemini-embedding-2"),
    bot_proxy_port=18088,
    has_scheduler_settings=False,
)

INTRADAY_PROFILE = BotProfile(
    bot_type="intraday",
    default_base_dir=_INTRADAY_DIR,
    other_bot_dir=_SWING_DIR,
    unenforced_fields=(
        "max_portfolio_risk_pct",
        "entry_slippage_rate",
        "exit_slippage_rate",
        "sl_slippage_rate",
        "stress_slippage_rate",
    ),
    strategy_version="intraday_v1.0.0",
    prompt_version="v1.0.0",
    risk_version="v1.0.0",
    execution_version="v1.0.0",
    memory_schema_version="v1.0.0",
    symbols=("BTC/USDT", "ETH/USDT", "SOL/USDT"),
    analysis_timeframe="15m",
    replay_timeframe="5m",
    initial_balance_usdt=1000.0,
    max_open_positions=2,
    risk_per_trade_pct=0.015,
    max_portfolio_risk_pct=0.03,
    max_position_pct=0.35,
    sl_min_pct=0.012,
    sl_max_pct=0.035,
    sl_atr_multiplier=1.6,
    rr_multiplier=2.0,
    min_confidence_to_buy=68,
    max_hold_hours=48,
    min_trade_usdt=20.0,
    buy_fee_rate=0.001,
    sell_fee_rate=0.001,
    entry_slippage_rate=0.0005,
    exit_slippage_rate=0.0005,
    sl_slippage_rate=0.001,
    stress_slippage_rate=0.003,
    market_data_timeout_sec=10.0,
    news_timeout_sec=10.0,
    llm_timeout_sec=45.0,
    proxy_check_timeout_sec=6.0,
    sqlite_busy_timeout_ms=5000,
    news_cache_ttl_sec=5400,
    scheduler_interval_minutes=15,
    scheduler_child_timeout_sec=600.0,
    agent1_models=("gemma-4-31b-it", "gemma-4-26b-a4b-it", "gemini-3.5-flash-lite"),
    agent2_models=("gemma-4-31b-it", "gemini-3.5-flash-lite", "gemini-3.6-flash"),
    agent3_models=("gemini-3.5-flash-lite", "gemma-4-31b-it", "gemini-3.6-flash"),
    agent4_models=("gemini-4-hydrogen", "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemma-4-31b-it"),
    embedding_models=("gemini-embedding-001", "gemini-embedding-2"),
    bot_proxy_port=18098,
    has_scheduler_settings=True,
)
