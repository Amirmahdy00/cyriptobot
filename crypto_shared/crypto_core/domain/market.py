"""Market data and canonical snapshot domain contracts."""

from __future__ import annotations

from pydantic import Field, model_validator

from crypto_core.domain.types import (
    BotType,
    ContractBaseModel,
    FiniteFloat,
    NonEmptyStr,
    NonNegativeFloat,
    PositiveFloat,
    Timeframe,
    TradingSymbol,
    UtcDatetime,
)


class Candle(ContractBaseModel):
    """Normalized closed OHLCV bar with UTC open and close timestamps."""

    source: NonEmptyStr
    symbol: TradingSymbol
    timeframe: Timeframe
    open_time: UtcDatetime
    close_time: UtcDatetime
    open: PositiveFloat
    high: PositiveFloat
    low: PositiveFloat
    close: PositiveFloat
    volume: NonNegativeFloat

    @model_validator(mode="after")
    def _validate_bar(self) -> "Candle":
        if self.close_time <= self.open_time:
            raise ValueError("Candle close_time must be strictly after open_time")
        if self.high < self.low:
            raise ValueError("Candle high cannot be less than low")
        if not (self.low <= self.open <= self.high):
            raise ValueError("Candle open must lie within [low, high]")
        if not (self.low <= self.close <= self.high):
            raise ValueError("Candle close must lie within [low, high]")
        return self


class TimeframeFeatures(ContractBaseModel):
    """Deterministic indicator features computed from closed bars for one timeframe."""

    bar_count: int = Field(ge=0)
    ema9: FiniteFloat | None = None
    ema20: FiniteFloat | None = None
    ema21: FiniteFloat | None = None
    ema50: FiniteFloat | None = None
    rsi14: FiniteFloat | None = None
    atr14: FiniteFloat | None = None
    vol_ratio: FiniteFloat | None = None
    change_4bars_pct: FiniteFloat | None = None
    change_7d_pct: FiniteFloat | None = None
    change_14d_pct: FiniteFloat | None = None
    ema_cross_up: bool | None = None
    trend: NonEmptyStr | None = None


class Snapshot(ContractBaseModel):
    """Immutable per-symbol market snapshot (replaces legacy `market_snapshot`)."""

    snapshot_id: NonEmptyStr
    bot_type: BotType
    symbol: TradingSymbol
    timeframe: Timeframe
    as_of_bar_close: UtcDatetime
    price: PositiveFloat
    features: dict[Timeframe, TimeframeFeatures]
    data_quality_flags: tuple[NonEmptyStr, ...] = ()
    eligible_for_entry: bool = True
    source: NonEmptyStr
    content_hash: NonEmptyStr
    schema_version: NonEmptyStr = "1.0.0"
    created_at: UtcDatetime

    @model_validator(mode="after")
    def _validate_features_present(self) -> "Snapshot":
        if not self.features:
            raise ValueError("Snapshot features must contain at least one timeframe")
        return self
