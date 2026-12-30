r"""Stage 1.1 offline tests — Domain contracts, UTC/finite validation, state machines, and versioning."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import unittest

from pydantic import ValidationError

from crypto_core.domain import (
    BindingConstraint,
    BotType,
    Candle,
    CostModel,
    CycleRecord,
    ExitEvent,
    ExitReason,
    IntentStatus,
    InvalidStateTransitionError,
    OrderIntent,
    Position,
    PositionStatus,
    RiskVerdict,
    Snapshot,
    Timeframe,
    TimeframeFeatures,
    TradeAction,
    TradeDecision,
    TradingMode,
    TradingSymbol,
    VersionStamp,
)

UTC = timezone.utc
T0 = datetime(2026, 6, 1, 0, 0, 0, tzinfo=UTC)
T1 = datetime(2026, 6, 1, 0, 15, 0, tzinfo=UTC)
T2 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)


def _versions(model_id: str | None = "gemini-3.5-flash-lite") -> VersionStamp:
    return VersionStamp(
        strategy_version="intraday_v1.0.0",
        prompt_version="v1.0.0",
        risk_version="v1.0.0",
        execution_version="v1.0.0",
        memory_schema_version="v1.0.0",
        snapshot_schema_version="1.0.0",
        model_id=model_id,
    )


def _sample_candle() -> Candle:
    return Candle(
        source="kucoin",
        symbol=TradingSymbol.BTC_USDT,
        timeframe=Timeframe.M15,
        open_time=T0,
        close_time=T1,
        open=65000.0,
        high=65500.0,
        low=64800.0,
        close=65250.0,
        volume=123.45,
    )


def _sample_snapshot() -> Snapshot:
    return Snapshot(
        snapshot_id="snap-btc-20260601T0015",
        bot_type=BotType.INTRADAY,
        symbol=TradingSymbol.BTC_USDT,
        timeframe=Timeframe.M15,
        as_of_bar_close=T1,
        price=65250.0,
        features={
            Timeframe.M15: TimeframeFeatures(
                bar_count=300,
                ema9=65100.0,
                ema21=64900.0,
                ema50=64500.0,
                rsi14=54.2,
                atr14=320.0,
                vol_ratio=1.45,
                change_4bars_pct=0.8,
                ema_cross_up=True,
                trend="bullish",
            )
        },
        data_quality_flags=(),
        eligible_for_entry=True,
        source="kucoin",
        content_hash="abc123def456",
        schema_version="1.0.0",
        created_at=T1,
    )


def _sample_open_position() -> Position:
    return Position(
        position_id="pos-001",
        bot_type=BotType.INTRADAY,
        symbol=TradingSymbol.BTC_USDT,
        status=PositionStatus.OPEN,
        allocation_usdt=350.0,
        quantity=0.0053559,
        entry_reference_price=65250.0,
        entry_fill_price=65282.625,
        entry_fee_usdt=0.35,
        entry_slippage_rate=0.0005,
        stop_loss=64000.0,
        take_profit=67800.0,
        planned_risk_usdt=7.25,
        hold_deadline_at=T1 + timedelta(hours=48),
        replay_watermark_at=T1,
        data_source="kucoin",
        entry_snapshot_id="snap-btc-20260601T0015",
        entry_intent_id="intent-001",
        entry_reason="EMA cross + volume expansion",
        opened_at=T1,
        versions=_versions(),
    )


class TestStage11RoundTripAndNormalization(unittest.TestCase):
    def test_all_contracts_roundtrip_losslessly_and_normalize_utc(self):
        tehran_tz = timezone(timedelta(hours=3, minutes=30))
        t1_local = T1.astimezone(tehran_tz)

        candle = _sample_candle()
        snap = _sample_snapshot()
        decision = TradeDecision(
            decision_id="dec-001",
            cycle_id="cyc-001",
            bot_type=BotType.INTRADAY,
            action=TradeAction.BUY,
            symbol=TradingSymbol.BTC_USDT,
            confidence=76,
            reason_codes=("TREND_ALIGNMENT", "VOL_BREAKOUT"),
            reasoning_en="Clean 15m/1h upward alignment.",
            reasoning_fa="هم‌راستایی صعودی در تایم‌فریم ۱۵ دقیقه و ۱ ساعت.",
            as_of_bar_close=t1_local,
            snapshot_id=snap.snapshot_id,
            versions=_versions(),
            created_at=t1_local,
        )
        self.assertEqual(decision.as_of_bar_close.tzinfo, UTC)
        self.assertEqual(decision.as_of_bar_close, T1)

        cost_model = CostModel(
            buy_fee_rate=0.001,
            sell_fee_rate=0.001,
            entry_slippage_rate=0.0005,
            exit_slippage_rate=0.0005,
            sl_slippage_rate=0.001,
            stress_slippage_rate=0.003,
        )
        verdict = RiskVerdict(
            approved=True,
            symbol=TradingSymbol.BTC_USDT,
            allocation_usdt=350.0,
            quantity=0.0053559,
            reference_price=65250.0,
            expected_buy_fill=65282.625,
            stop_loss=64000.0,
            take_profit=67800.0,
            stop_loss_fraction=0.021,
            planned_risk_usdt=7.35,
            net_reward_to_risk=1.85,
            break_even_win_rate=0.35,
            binding_constraint=BindingConstraint.MAX_POSITION_PCT,
            atr_clamped=False,
            risk_version="v1.0.0",
        )
        intent = OrderIntent(
            intent_id="intent-001",
            idempotency_key="intraday:2026-06-01T00:15:00+00:00:BTC/USDT:BUY",
            cycle_id="cyc-001",
            bot_type=BotType.INTRADAY,
            action=TradeAction.BUY,
            symbol=TradingSymbol.BTC_USDT,
            status=IntentStatus.CREATED,
            allocation_usdt=350.0,
            reference_price=65250.0,
            as_of_bar_close=T1,
            snapshot_id=snap.snapshot_id,
            decision_id=decision.decision_id,
            versions=_versions(),
            created_at=T1,
            updated_at=T1,
        )
        pos_open = _sample_open_position()
        exit_ev = ExitEvent(
            exit_event_id="exit-001",
            position_id=pos_open.position_id,
            bot_type=BotType.INTRADAY,
            symbol=TradingSymbol.BTC_USDT,
            reason=ExitReason.TAKE_PROFIT,
            exit_time=T2,
            exit_reference_price=67800.0,
            exit_fill_price=67766.1,
            exit_fee_usdt=0.3629,
            exit_slippage_rate=0.0005,
            net_proceeds_usdt=362.5855,
            net_pnl_usdt=12.5855,
            pnl_pct=3.5959,
            r_multiple=1.7359,
            replay_watermark_at=T2,
            data_source="kucoin",
            versions=_versions(model_id=None),
        )
        pos_closed = pos_open.close_with_event(exit_ev)
        cycle = CycleRecord(
            cycle_id="cyc-001",
            bot_type=BotType.INTRADAY,
            trading_mode=TradingMode.TEST,
            started_at=T1,
            completed_at=T2,
            as_of_bar_close=T1,
            snapshot_ids={TradingSymbol.BTC_USDT: snap.snapshot_id},
            exits_processed=1,
            decision_id=decision.decision_id,
            outcome="BUY_FILLED",
            versions=_versions(),
        )

        for model_cls, obj in (
            (Candle, candle),
            (Snapshot, snap),
            (TradeDecision, decision),
            (CostModel, cost_model),
            (RiskVerdict, verdict),
            (OrderIntent, intent),
            (Position, pos_open),
            (ExitEvent, exit_ev),
            (Position, pos_closed),
            (CycleRecord, cycle),
        ):
            with self.subTest(model=model_cls.__name__):
                as_json = obj.model_dump_json()
                reloaded_json = model_cls.model_validate_json(as_json)
                self.assertEqual(reloaded_json, obj)
                reloaded_dict = model_cls.model_validate(obj.model_dump(mode="json"))
                self.assertEqual(reloaded_dict, obj)


class TestStage11ValidationRejections(unittest.TestCase):
    def test_unknown_symbol_rejected(self):
        for bad_sym in ("DOGE/USDT", "BTCUSDT", "XRP/USD"):
            with self.assertRaises(ValidationError):
                Candle(
                    source="kucoin",
                    symbol=bad_sym,
                    timeframe=Timeframe.M15,
                    open_time=T0,
                    close_time=T1,
                    open=1.0,
                    high=1.1,
                    low=0.9,
                    close=1.05,
                    volume=10.0,
                )
            with self.assertRaises(ValidationError):
                TradeDecision(
                    decision_id="d1",
                    cycle_id="c1",
                    bot_type=BotType.SWING,
                    action=TradeAction.BUY,
                    symbol=bad_sym,
                    confidence=80,
                    reason_codes=("SETUP",),
                    reasoning_en="ok",
                    reasoning_fa="ok",
                    as_of_bar_close=T1,
                    versions=_versions(),
                    created_at=T1,
                )

    def test_out_of_range_confidence_rejected(self):
        for bad_conf in (-1, 101):
            with self.assertRaises(ValidationError):
                TradeDecision(
                    decision_id="d1",
                    cycle_id="c1",
                    bot_type=BotType.SWING,
                    action=TradeAction.HOLD,
                    symbol=None,
                    confidence=bad_conf,
                    reason_codes=("WAIT",),
                    reasoning_en="wait",
                    reasoning_fa="صبر",
                    as_of_bar_close=T1,
                    versions=_versions(),
                    created_at=T1,
                )

    def test_missing_symbol_on_buy_and_close_rejected_while_hold_allows_none(self):
        for action in (TradeAction.BUY, TradeAction.CLOSE):
            with self.assertRaises(ValidationError):
                TradeDecision(
                    decision_id="d1",
                    cycle_id="c1",
                    bot_type=BotType.INTRADAY,
                    action=action,
                    symbol=None,
                    confidence=80,
                    reason_codes=("SIGNAL",),
                    reasoning_en="Missing symbol",
                    reasoning_fa="بدون نماد",
                    as_of_bar_close=T1,
                    versions=_versions(),
                    created_at=T1,
                )

        hold = TradeDecision(
            decision_id="d-hold",
            cycle_id="c1",
            bot_type=BotType.INTRADAY,
            action=TradeAction.HOLD,
            symbol=None,
            confidence=0,
            reason_codes=("GATE_QUIET",),
            reasoning_en="Quiet market",
            reasoning_fa="بازار آرام",
            as_of_bar_close=T1,
            versions=_versions(model_id=None),
            created_at=T1,
        )
        self.assertIsNone(hold.symbol)

    def test_naive_timestamps_rejected(self):
        naive_dt = datetime(2026, 6, 1, 0, 15, 0)
        naive_str = "2026-06-01T00:15:00"
        for bad_ts in (naive_dt, naive_str):
            with self.assertRaises(ValidationError):
                Candle(
                    source="kucoin",
                    symbol=TradingSymbol.BTC_USDT,
                    timeframe=Timeframe.M15,
                    open_time=T0,
                    close_time=bad_ts,
                    open=100.0,
                    high=102.0,
                    low=99.0,
                    close=101.0,
                    volume=10.0,
                )
            with self.assertRaises(ValidationError):
                TradeDecision(
                    decision_id="d1",
                    cycle_id="c1",
                    bot_type=BotType.SWING,
                    action=TradeAction.HOLD,
                    symbol=None,
                    confidence=50,
                    reason_codes=("HOLD",),
                    reasoning_en="hold",
                    reasoning_fa="صبر",
                    as_of_bar_close=bad_ts,
                    versions=_versions(),
                    created_at=T1,
                )

    def test_nan_and_inf_rejected(self):
        for bad_num in (math.nan, float("inf"), float("-inf")):
            with self.assertRaises(ValidationError):
                Candle(
                    source="kucoin",
                    symbol=TradingSymbol.ETH_USDT,
                    timeframe=Timeframe.H1,
                    open_time=T0,
                    close_time=T1,
                    open=100.0,
                    high=102.0,
                    low=99.0,
                    close=bad_num,
                    volume=10.0,
                )
            with self.assertRaises(ValidationError):
                TimeframeFeatures(bar_count=100, rsi14=bad_num)
            with self.assertRaises(ValidationError):
                CostModel(
                    buy_fee_rate=0.001,
                    sell_fee_rate=0.001,
                    entry_slippage_rate=0.0005,
                    exit_slippage_rate=0.0005,
                    sl_slippage_rate=0.001,
                    stress_slippage_rate=bad_num,
                )

    def test_live_mode_ohlc_and_naming_strictness(self):
        with self.assertRaises(ValidationError):
            CycleRecord(
                cycle_id="c1",
                bot_type=BotType.SWING,
                trading_mode="LIVE",
                started_at=T0,
                as_of_bar_close=T1,
                outcome="BLOCKED",
                versions=_versions(),
            )

        # Bad OHLC: high < low, open > high, close_time <= open_time
        with self.assertRaises(ValidationError):
            Candle(
                source="kucoin",
                symbol=TradingSymbol.SOL_USDT,
                timeframe=Timeframe.D1,
                open_time=T0,
                close_time=T1,
                open=100.0,
                high=95.0,
                low=98.0,
                close=97.0,
                volume=10.0,
            )
        with self.assertRaises(ValidationError):
            Candle(
                source="kucoin",
                symbol=TradingSymbol.SOL_USDT,
                timeframe=Timeframe.D1,
                open_time=T1,
                close_time=T0,
                open=100.0,
                high=102.0,
                low=98.0,
                close=101.0,
                volume=10.0,
            )

        # Unified naming: extra `market_snapshot` key is rejected (extra='forbid')
        snap = _sample_snapshot()
        with self.assertRaises(ValidationError):
            Snapshot.model_validate({**snap.model_dump(), "market_snapshot": {}})

        # Immutable
        with self.assertRaises(ValidationError):
            snap.price = 1.0  # type: ignore[misc]


class TestStage11StateMachinesAndDocs(unittest.TestCase):
    def test_position_one_way_open_to_closed(self):
        pos_open = _sample_open_position()
        exit_ev = ExitEvent(
            exit_event_id="exit-sl",
            position_id=pos_open.position_id,
            bot_type=BotType.INTRADAY,
            symbol=TradingSymbol.BTC_USDT,
            reason=ExitReason.STOP_LOSS,
            exit_time=T2,
            exit_reference_price=64000.0,
            exit_fill_price=63936.0,
            exit_fee_usdt=0.3424,
            exit_slippage_rate=0.001,
            net_proceeds_usdt=342.0928,
            net_pnl_usdt=-7.9072,
            pnl_pct=-2.2592,
            r_multiple=-1.0906,
            replay_watermark_at=T2,
            data_source="kucoin",
            versions=_versions(model_id=None),
        )
        pos_closed = pos_open.close_with_event(exit_ev)
        self.assertEqual(pos_closed.status, PositionStatus.CLOSED)
        self.assertEqual(pos_closed.close_reason, ExitReason.STOP_LOSS)

        # Terminal CLOSED cannot transition again.
        with self.assertRaises(InvalidStateTransitionError):
            pos_closed.close_with_event(exit_ev)

        # Mismatched symbol / position_id rejected.
        bad_ev = exit_ev.model_copy(update={"position_id": "pos-other"})
        with self.assertRaises(ValueError):
            pos_open.close_with_event(bad_ev)

    def test_order_intent_one_way_transitions(self):
        base = OrderIntent(
            intent_id="int-1",
            idempotency_key="k1",
            cycle_id="c1",
            bot_type=BotType.SWING,
            action=TradeAction.BUY,
            symbol=TradingSymbol.ETH_USDT,
            status=IntentStatus.CREATED,
            allocation_usdt=250.0,
            reference_price=3000.0,
            as_of_bar_close=T1,
            snapshot_id="snap-1",
            decision_id="dec-1",
            versions=_versions(),
            created_at=T1,
            updated_at=T1,
        )

        filled = base.transition(IntentStatus.FILLED, updated_at=T2)
        self.assertEqual(filled.status, IntentStatus.FILLED)

        rejected = base.transition(
            IntentStatus.REJECTED,
            updated_at=T2,
            rejection_code="RISK_LOW_RR",
        )
        self.assertEqual(rejected.status, IntentStatus.REJECTED)
        self.assertEqual(rejected.rejection_code, "RISK_LOW_RR")

        expired = base.transition(IntentStatus.EXPIRED, updated_at=T2)
        self.assertEqual(expired.status, IntentStatus.EXPIRED)

        # Terminal states cannot transition further.
        for terminal in (filled, rejected, expired):
            for nxt in (IntentStatus.CREATED, IntentStatus.FILLED, IntentStatus.REJECTED, IntentStatus.EXPIRED):
                with self.assertRaises(InvalidStateTransitionError):
                    terminal.transition(nxt, updated_at=T2 + timedelta(minutes=1), rejection_code="X")

        # REJECTED requires rejection_code.
        with self.assertRaises(ValidationError):
            OrderIntent.model_validate({**base.model_dump(), "status": IntentStatus.REJECTED, "rejection_code": None})

    def test_contracts_doc_exists_and_no_legacy_market_snapshot_naming(self):
        doc_path = Path(__file__).resolve().parent.parent / "CONTRACTS.md"
        self.assertTrue(doc_path.exists())
        doc_text = doc_path.read_text(encoding="utf-8")
        for heading in ("Candle", "Snapshot", "TradeDecision", "OrderIntent", "Position", "ExitEvent", "CostModel", "RiskVerdict", "CycleRecord"):
            self.assertIn(heading, doc_text)

        domain_dir = Path(__file__).resolve().parent.parent / "crypto_core" / "domain"
        for py_file in domain_dir.glob("*.py"):
            src = py_file.read_text(encoding="utf-8")
            self.assertNotIn("market_snapshot", src, py_file.name)


if __name__ == "__main__":
    unittest.main()
