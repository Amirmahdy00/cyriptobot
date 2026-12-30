# Domain Contracts Specification (`crypto_core.domain`)

**Stage:** `1.1` — Domain Contracts and Versioning  
**Status:** Canonical specification for all shared modules, persistence (Stage `1.2`), market data (Stage `1.3`), snapshots (Stage `1.4`), costs/risk/execution (Phase `2`), and AI agents/memory (Phases `5–6`).

---

## 1. Global Contract Rules

1. **UTC Everywhere (Invariant 10):** Every timestamp (`UtcDatetime`) must be timezone-aware (`datetime` with `tzinfo` / `utcoffset`, or ISO-8601 string with explicit offset/`Z`). Naive `datetime` objects and offset-less strings are rejected. All accepted timestamps normalize to UTC (`+00:00`).
2. **Strict Numeric Hygiene:** All floating-point fields reject `NaN`, `inf`, and `-inf` (`allow_inf_nan=False` plus finite validators).
3. **Immutability & Strict Fields:** All contracts inherit `ContractBaseModel` (`frozen=True`, `extra="forbid"`). Unknown fields fail loudly.
4. **Unified Naming:** Canonical name is `snapshot` / `snapshot_id` / `entry_snapshot_id`—never `market_snapshot`.
5. **Versioning (Invariant 15):** Every decision, order intent, position, exit event, and cycle record carries a `VersionStamp` (`strategy_version`, `prompt_version`, `risk_version`, `execution_version`, `memory_schema_version`, `snapshot_schema_version`, optional `model_id`). `Snapshot` carries `schema_version` and `content_hash`. `CostModel` carries `cost_model_version`, and `RiskVerdict` carries `risk_version`.
6. **Lossless Serialization:** Every contract round-trips losslessly through JSON (`model_validate_json(obj.model_dump_json()) == obj`).
7. **Allowed Pairs & Modes:**
   - `TradingSymbol`: `BTC/USDT`, `ETH/USDT`, `SOL/USDT`.
   - `TradingMode`: `PAPER`, `TEST` (`LIVE` is absent and rejected).
   - `Timeframe`: `1m`, `5m`, `15m`, `1h`, `4h`, `1d`.

---

## 2. Canonical Entities

| Entity | Module | Key Fields & Invariants |
|---|---|---|
| `Candle` | `market.py` | `source`, `symbol`, `timeframe`, `open_time`, `close_time`, `open`, `high`, `low`, `close`, `volume`. Requires `close_time > open_time`, `high >= low`, `open`/`close` within `[low, high]`, positive prices, non-negative volume. |
| `TimeframeFeatures` | `market.py` | `bar_count` plus deterministic indicator fields (`ema9`, `ema20`, `ema21`, `ema50`, `rsi14`, `atr14`, `vol_ratio`, `change_4bars_pct`, `change_7d_pct`, `change_14d_pct`, `ema_cross_up`, `trend`). |
| `Snapshot` | `market.py` | `snapshot_id`, `bot_type`, `symbol`, `timeframe`, `as_of_bar_close`, `price`, non-empty `features: dict[Timeframe, TimeframeFeatures]`, `data_quality_flags`, `eligible_for_entry`, `source`, `content_hash`, `schema_version`, `created_at`. |
| `TradeDecision` | `trading.py` | `decision_id`, `cycle_id`, `bot_type`, `action` (`BUY`/`CLOSE`/`HOLD`), `symbol` (restricted to the 3 pairs; required for `BUY` and `CLOSE`), `confidence` (`0..100`), non-empty `reason_codes`, `reasoning_en`, `reasoning_fa`, `as_of_bar_close`, `snapshot_id`, `versions`, `created_at`. |
| `CostModel` | `trading.py` | `buy_fee_rate`, `sell_fee_rate`, `entry_slippage_rate`, `exit_slippage_rate`, `sl_slippage_rate`, `stress_slippage_rate` (each in `[0.0, 0.05]`), `cost_model_version`. |
| `RiskVerdict` | `trading.py` | `approved`, `symbol`, `allocation_usdt`, `quantity`, `reference_price`, `expected_buy_fill`, `stop_loss`, `take_profit`, `stop_loss_fraction`, `planned_risk_usdt`, `net_reward_to_risk`, `break_even_win_rate`, `binding_constraint`, `atr_clamped`, `rejection_code`, `rejection_reason`, `risk_version`. |
| `OrderIntent` | `trading.py` | `intent_id`, `idempotency_key`, `cycle_id`, `bot_type`, `action` (`BUY`/`CLOSE`), `symbol`, `side` (`LONG`), `status`, `allocation_usdt`, `reference_price`, `as_of_bar_close`, `snapshot_id`, `decision_id`, `rejection_code`, `versions`, `created_at`, `updated_at`. |
| `Position` | `trading.py` | `position_id`, `bot_type`, `symbol`, `side` (`LONG`), `status`, `allocation_usdt`, `quantity`, `entry_reference_price`, `entry_fill_price`, `entry_fee_usdt`, `entry_slippage_rate`, `stop_loss`, `take_profit`, `planned_risk_usdt`, `hold_deadline_at`, `replay_watermark_at`, `data_source`, `entry_snapshot_id`, `entry_intent_id`, `entry_reason`, `opened_at`, close & PnL/R fields, `versions`. |
| `ExitEvent` | `trading.py` | `exit_event_id`, `position_id`, `bot_type`, `symbol`, `reason` (`STOP_LOSS`, `TAKE_PROFIT`, `TIME_EXIT`, `AI_EARLY_EXIT`, `MANUAL`), `exit_time`, `exit_reference_price`, `exit_fill_price`, `exit_fee_usdt`, `exit_slippage_rate`, `net_proceeds_usdt`, `net_pnl_usdt`, `pnl_pct`, `r_multiple`, `replay_watermark_at`, `data_source`, `versions`. |
| `CycleRecord` | `trading.py` | `cycle_id`, `bot_type`, `trading_mode`, `started_at`, `completed_at`, `as_of_bar_close`, `snapshot_ids`, `exits_processed`, `decision_id`, `outcome`, `versions`. |

---

## 3. State Machines (One-Way Transitions)

- **`Position.status`:**
  - `OPEN -> CLOSED` (via `Position.close_with_event(exit_event)`).
  - `CLOSED` is terminal; any further transition raises `InvalidStateTransitionError`.
- **`OrderIntent.status`:**
  - `CREATED -> FILLED | REJECTED | EXPIRED` (via `OrderIntent.transition(...)`).
  - `FILLED`, `REJECTED`, and `EXPIRED` are terminal; any further transition raises `InvalidStateTransitionError`.
