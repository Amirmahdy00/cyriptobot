"""Trading lifecycle domain contracts and one-way state machines."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from crypto_core.domain.types import (
    BindingConstraint,
    BotType,
    ContractBaseModel,
    ExitReason,
    FiniteFloat,
    IntentStatus,
    InvalidStateTransitionError,
    NonEmptyStr,
    NonNegativeFloat,
    OrderSide,
    PositionStatus,
    PositiveFloat,
    TradeAction,
    TradingMode,
    TradingSymbol,
    UnitRate,
    UtcDatetime,
    VersionStamp,
    _validate_utc_datetime,
)

_ALLOWED_INTENT_TRANSITIONS: dict[IntentStatus, frozenset[IntentStatus]] = {
    IntentStatus.CREATED: frozenset({IntentStatus.FILLED, IntentStatus.REJECTED, IntentStatus.EXPIRED}),
    IntentStatus.FILLED: frozenset(),
    IntentStatus.REJECTED: frozenset(),
    IntentStatus.EXPIRED: frozenset(),
}

_ALLOWED_POSITION_TRANSITIONS: dict[PositionStatus, frozenset[PositionStatus]] = {
    PositionStatus.OPEN: frozenset({PositionStatus.CLOSED}),
    PositionStatus.CLOSED: frozenset(),
}


class TradeDecision(ContractBaseModel):
    """Structured Agent 4 or system trading decision."""

    decision_id: NonEmptyStr
    cycle_id: NonEmptyStr
    bot_type: BotType
    action: TradeAction
    symbol: TradingSymbol | None = None
    confidence: int = Field(ge=0, le=100)
    reason_codes: tuple[NonEmptyStr, ...]
    reasoning_en: NonEmptyStr
    reasoning_fa: NonEmptyStr
    as_of_bar_close: UtcDatetime
    snapshot_id: NonEmptyStr | None = None
    versions: VersionStamp
    created_at: UtcDatetime

    @model_validator(mode="after")
    def _validate_decision(self) -> "TradeDecision":
        if not self.reason_codes:
            raise ValueError("reason_codes must contain at least one reason code")
        if self.action in (TradeAction.BUY, TradeAction.CLOSE) and self.symbol is None:
            raise ValueError(f"symbol is required when action is {self.action.value}")
        return self


class CostModel(ContractBaseModel):
    """Configured fee and slippage rates used for deterministic fill pricing."""

    buy_fee_rate: UnitRate = Field(le=0.05)
    sell_fee_rate: UnitRate = Field(le=0.05)
    entry_slippage_rate: UnitRate = Field(le=0.05)
    exit_slippage_rate: UnitRate = Field(le=0.05)
    sl_slippage_rate: UnitRate = Field(le=0.05)
    stress_slippage_rate: UnitRate = Field(le=0.05)
    cost_model_version: NonEmptyStr = "1.0.0"


class RiskVerdict(ContractBaseModel):
    """Deterministic risk-engine gate and sizing decision."""

    approved: bool
    symbol: TradingSymbol
    allocation_usdt: NonNegativeFloat
    quantity: NonNegativeFloat
    reference_price: PositiveFloat
    expected_buy_fill: PositiveFloat
    stop_loss: PositiveFloat
    take_profit: PositiveFloat
    stop_loss_fraction: UnitRate
    planned_risk_usdt: NonNegativeFloat
    net_reward_to_risk: NonNegativeFloat
    break_even_win_rate: UnitRate
    binding_constraint: BindingConstraint
    atr_clamped: bool = False
    rejection_code: NonEmptyStr | None = None
    rejection_reason: str | None = None
    risk_version: NonEmptyStr

    @model_validator(mode="after")
    def _validate_verdict(self) -> "RiskVerdict":
        if self.approved:
            if self.allocation_usdt <= 0.0 or self.quantity <= 0.0:
                raise ValueError("Approved RiskVerdict must have positive allocation_usdt and quantity")
            if self.stop_loss >= self.expected_buy_fill or self.take_profit <= self.expected_buy_fill:
                raise ValueError("Approved RiskVerdict requires stop_loss < expected_buy_fill < take_profit")
            if self.rejection_code is not None:
                raise ValueError("Approved RiskVerdict cannot set rejection_code")
        else:
            if self.rejection_code is None:
                raise ValueError("Rejected RiskVerdict must specify rejection_code")
            if self.allocation_usdt != 0.0 or self.quantity != 0.0:
                raise ValueError("Rejected RiskVerdict must have zero allocation_usdt and quantity")
        return self


class OrderIntent(ContractBaseModel):
    """Idempotent execution intent with one-way CREATED -> FILLED|REJECTED|EXPIRED state machine."""

    intent_id: NonEmptyStr
    idempotency_key: NonEmptyStr
    cycle_id: NonEmptyStr
    bot_type: BotType
    action: Literal[TradeAction.BUY, TradeAction.CLOSE]
    symbol: TradingSymbol
    side: OrderSide = OrderSide.LONG
    status: IntentStatus = IntentStatus.CREATED
    allocation_usdt: NonNegativeFloat
    reference_price: PositiveFloat
    as_of_bar_close: UtcDatetime
    snapshot_id: NonEmptyStr
    decision_id: NonEmptyStr
    rejection_code: NonEmptyStr | None = None
    versions: VersionStamp
    created_at: UtcDatetime
    updated_at: UtcDatetime

    @model_validator(mode="after")
    def _validate_intent(self) -> "OrderIntent":
        if self.updated_at < self.created_at:
            raise ValueError("OrderIntent updated_at cannot precede created_at")
        if self.status == IntentStatus.REJECTED and self.rejection_code is None:
            raise ValueError("REJECTED OrderIntent requires rejection_code")
        if self.status != IntentStatus.REJECTED and self.rejection_code is not None:
            raise ValueError("Only REJECTED OrderIntent may set rejection_code")
        return self

    def transition(
        self,
        new_status: IntentStatus,
        *,
        updated_at: datetime,
        rejection_code: str | None = None,
    ) -> "OrderIntent":
        allowed = _ALLOWED_INTENT_TRANSITIONS[self.status]
        if new_status not in allowed:
            raise InvalidStateTransitionError(
                f"Invalid OrderIntent transition: {self.status.value} -> {new_status.value}"
            )
        ts = _validate_utc_datetime(updated_at)
        if ts < self.updated_at:
            raise ValueError("Transition updated_at cannot precede previous updated_at")
        return self.model_copy(
            update={
                "status": new_status,
                "updated_at": ts,
                "rejection_code": rejection_code if new_status == IntentStatus.REJECTED else None,
            }
        )


class ExitEvent(ContractBaseModel):
    """Canonical exit execution record produced by replay, AI close, or manual intervention."""

    exit_event_id: NonEmptyStr
    position_id: NonEmptyStr
    bot_type: BotType
    symbol: TradingSymbol
    reason: ExitReason
    exit_time: UtcDatetime
    exit_reference_price: PositiveFloat
    exit_fill_price: PositiveFloat
    exit_fee_usdt: NonNegativeFloat
    exit_slippage_rate: UnitRate
    net_proceeds_usdt: NonNegativeFloat
    net_pnl_usdt: FiniteFloat
    pnl_pct: FiniteFloat
    r_multiple: FiniteFloat
    replay_watermark_at: UtcDatetime
    data_source: NonEmptyStr
    versions: VersionStamp


class Position(ContractBaseModel):
    """Paper position record with one-way OPEN -> CLOSED state machine."""

    position_id: NonEmptyStr
    bot_type: BotType
    symbol: TradingSymbol
    side: OrderSide = OrderSide.LONG
    status: PositionStatus = PositionStatus.OPEN
    allocation_usdt: PositiveFloat
    quantity: PositiveFloat
    entry_reference_price: PositiveFloat
    entry_fill_price: PositiveFloat
    entry_fee_usdt: NonNegativeFloat
    entry_slippage_rate: UnitRate
    stop_loss: PositiveFloat
    take_profit: PositiveFloat
    planned_risk_usdt: PositiveFloat
    hold_deadline_at: UtcDatetime
    replay_watermark_at: UtcDatetime
    data_source: NonEmptyStr
    entry_snapshot_id: NonEmptyStr
    entry_intent_id: NonEmptyStr
    entry_reason: NonEmptyStr
    opened_at: UtcDatetime

    closed_at: UtcDatetime | None = None
    close_reason: ExitReason | None = None
    exit_reference_price: PositiveFloat | None = None
    exit_fill_price: PositiveFloat | None = None
    exit_fee_usdt: NonNegativeFloat | None = None
    exit_slippage_rate: UnitRate | None = None
    net_pnl_usdt: FiniteFloat | None = None
    pnl_pct: FiniteFloat | None = None
    r_multiple: FiniteFloat | None = None
    versions: VersionStamp

    @model_validator(mode="after")
    def _validate_position(self) -> "Position":
        if self.stop_loss >= self.entry_fill_price or self.take_profit <= self.entry_fill_price:
            raise ValueError("Position requires stop_loss < entry_fill_price < take_profit")
        if self.hold_deadline_at <= self.opened_at:
            raise ValueError("hold_deadline_at must be strictly after opened_at")
        if self.replay_watermark_at < self.opened_at:
            raise ValueError("replay_watermark_at cannot precede opened_at")

        if self.status == PositionStatus.OPEN:
            closed_fields = (
                self.closed_at,
                self.close_reason,
                self.exit_reference_price,
                self.exit_fill_price,
                self.exit_fee_usdt,
                self.exit_slippage_rate,
                self.net_pnl_usdt,
                self.pnl_pct,
                self.r_multiple,
            )
            if any(v is not None for v in closed_fields):
                raise ValueError("OPEN position cannot carry closed exit fields")
        else:
            required_closed = (
                self.closed_at,
                self.close_reason,
                self.exit_reference_price,
                self.exit_fill_price,
                self.exit_fee_usdt,
                self.exit_slippage_rate,
                self.net_pnl_usdt,
                self.pnl_pct,
                self.r_multiple,
            )
            if any(v is None for v in required_closed):
                raise ValueError("CLOSED position must populate all exit and PnL fields")
            if self.closed_at < self.opened_at:
                raise ValueError("closed_at cannot precede opened_at")
        return self

    def close_with_event(self, event: ExitEvent) -> "Position":
        if PositionStatus.CLOSED not in _ALLOWED_POSITION_TRANSITIONS[self.status]:
            raise InvalidStateTransitionError(
                f"Invalid Position transition: {self.status.value} -> CLOSED"
            )
        if event.position_id != self.position_id:
            raise ValueError("ExitEvent position_id does not match Position position_id")
        if event.bot_type != self.bot_type or event.symbol != self.symbol:
            raise ValueError("ExitEvent bot_type/symbol does not match Position")
        if event.exit_time < self.opened_at:
            raise ValueError("ExitEvent exit_time cannot precede position opened_at")
        if event.replay_watermark_at < self.replay_watermark_at:
            raise ValueError("ExitEvent replay_watermark_at cannot move backwards")
        return Position.model_validate(
            {
                **self.model_dump(),
                "status": PositionStatus.CLOSED,
                "closed_at": event.exit_time,
                "close_reason": event.reason,
                "exit_reference_price": event.exit_reference_price,
                "exit_fill_price": event.exit_fill_price,
                "exit_fee_usdt": event.exit_fee_usdt,
                "exit_slippage_rate": event.exit_slippage_rate,
                "net_pnl_usdt": event.net_pnl_usdt,
                "pnl_pct": event.pnl_pct,
                "r_multiple": event.r_multiple,
                "replay_watermark_at": event.replay_watermark_at,
            }
        )


class CycleRecord(ContractBaseModel):
    """Top-level audit record for a single bot execution cycle."""

    cycle_id: NonEmptyStr
    bot_type: BotType
    trading_mode: TradingMode
    started_at: UtcDatetime
    completed_at: UtcDatetime | None = None
    as_of_bar_close: UtcDatetime
    snapshot_ids: dict[TradingSymbol, NonEmptyStr] = Field(default_factory=dict)
    exits_processed: int = Field(default=0, ge=0)
    decision_id: NonEmptyStr | None = None
    outcome: NonEmptyStr
    versions: VersionStamp

    @model_validator(mode="after")
    def _validate_cycle(self) -> "CycleRecord":
        if self.completed_at is not None and self.completed_at < self.started_at:
            raise ValueError("CycleRecord completed_at cannot precede started_at")
        return self
