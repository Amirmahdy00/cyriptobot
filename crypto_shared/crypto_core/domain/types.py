"""Shared domain primitives, enums, UTC/finite validators, and versioning."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
import math
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict


class InvalidStateTransitionError(ValueError):
    """Raised when an invalid state-machine transition is attempted."""


class BotType(StrEnum):
    SWING = "swing"
    INTRADAY = "intraday"


class TradingMode(StrEnum):
    PAPER = "PAPER"
    TEST = "TEST"


class TradingSymbol(StrEnum):
    BTC_USDT = "BTC/USDT"
    ETH_USDT = "ETH/USDT"
    SOL_USDT = "SOL/USDT"


class Timeframe(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"


TIMEFRAME_SECONDS: dict[Timeframe, int] = {
    Timeframe.M1: 60,
    Timeframe.M5: 300,
    Timeframe.M15: 900,
    Timeframe.H1: 3600,
    Timeframe.H4: 14400,
    Timeframe.D1: 86400,
}


class TradeAction(StrEnum):
    BUY = "BUY"
    CLOSE = "CLOSE"
    HOLD = "HOLD"


class OrderSide(StrEnum):
    LONG = "LONG"


class PositionStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class IntentStatus(StrEnum):
    CREATED = "CREATED"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class ExitReason(StrEnum):
    STOP_LOSS = "STOP_LOSS"
    TAKE_PROFIT = "TAKE_PROFIT"
    TIME_EXIT = "TIME_EXIT"
    AI_EARLY_EXIT = "AI_EARLY_EXIT"
    MANUAL = "MANUAL"


class BindingConstraint(StrEnum):
    PER_TRADE_RISK = "PER_TRADE_RISK"
    PORTFOLIO_RISK_BUDGET = "PORTFOLIO_RISK_BUDGET"
    MAX_POSITION_PCT = "MAX_POSITION_PCT"
    CASH_CAP = "CASH_CAP"
    NONE = "NONE"


def _validate_utc_datetime(value: object) -> datetime:
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValueError("Timestamp string cannot be empty")
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid ISO timestamp: {value!r}") from exc
    elif isinstance(value, datetime):
        dt = value
    else:
        raise TypeError(f"Expected datetime or ISO-8601 string, got {type(value).__name__}")

    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"Naive timestamps are forbidden; UTC timezone required: {value!r}")
    return dt.astimezone(timezone.utc)


def _validate_finite(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError(f"Value must be finite (NaN/inf rejected): {value!r}")
    return value


def _validate_positive(value: float) -> float:
    _validate_finite(value)
    if value <= 0.0:
        raise ValueError(f"Value must be > 0, got {value!r}")
    return value


def _validate_non_negative(value: float) -> float:
    _validate_finite(value)
    if value < 0.0:
        raise ValueError(f"Value must be >= 0, got {value!r}")
    return value


def _validate_unit_rate(value: float) -> float:
    _validate_finite(value)
    if not (0.0 <= value <= 1.0):
        raise ValueError(f"Rate must be in [0.0, 1.0], got {value!r}")
    return value


def _validate_non_empty_str(value: str) -> str:
    if not value:
        raise ValueError("String value cannot be empty")
    return value


UtcDatetime = Annotated[datetime, BeforeValidator(_validate_utc_datetime)]
FiniteFloat = Annotated[float, AfterValidator(_validate_finite)]
PositiveFloat = Annotated[float, AfterValidator(_validate_positive)]
NonNegativeFloat = Annotated[float, AfterValidator(_validate_non_negative)]
UnitRate = Annotated[float, AfterValidator(_validate_unit_rate)]
NonEmptyStr = Annotated[str, AfterValidator(_validate_non_empty_str)]


class ContractBaseModel(BaseModel):
    """Immutable, strictly validated base model for all domain contracts."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        str_strip_whitespace=True,
    )


class VersionStamp(ContractBaseModel):
    """Required version metadata attached to domain records (Invariant 15)."""

    strategy_version: NonEmptyStr
    prompt_version: NonEmptyStr
    risk_version: NonEmptyStr
    execution_version: NonEmptyStr
    memory_schema_version: NonEmptyStr
    snapshot_schema_version: NonEmptyStr = "1.0.0"
    model_id: NonEmptyStr | None = None
