from datetime import datetime, timezone
from config import BotConfig, get_config
from paper_db import (
    close_paper_trade,
    get_open_trades,
    get_total_equity,
    get_wallet_balance,
    open_paper_trade,
)


def check_and_close_triggered_trades(
    market_snapshot: dict[str, dict],
    cfg: BotConfig | None = None,
) -> list[dict]:
    """بررسی خودکار حد ضرر، حد سود و پایان مدت نگهداری برای معاملات باز"""
    cfg = cfg or get_config()
    closed_events = []
    now = datetime.now(timezone.utc)

    for tr in get_open_trades(cfg=cfg):
        sym = tr["symbol"]
        if sym not in market_snapshot:
            continue

        current_price = float(market_snapshot[sym]["price"])
        opened_dt = datetime.fromisoformat(tr["opened_at"])
        days_open = (now - opened_dt).total_seconds() / 86400.0

        trigger = None
        if current_price <= tr["stop_loss"]:
            trigger = "STOP_LOSS"
        elif current_price >= tr["take_profit"]:
            trigger = "TAKE_PROFIT"
        elif days_open >= (cfg.max_hold_hours / 24.0):
            # برچسب قدیمی برای حفظ سازگاری گزارش‌ها تغییر نمی‌کند
            trigger = "TIME_EXIT_14D"

        if trigger:
            res = close_paper_trade(
                tr["id"],
                exit_price=current_price,
                close_reason=trigger,
                cfg=cfg,
            )
            closed_events.append(res)

    return closed_events


def calculate_swing_levels(
    entry_price: float,
    atr14: float,
    cfg: BotConfig | None = None,
) -> tuple[float, float, float]:
    """محاسبه دقیق حد ضرر و حد سود بر اساس ATR (بدون دخالت LLM)"""
    cfg = cfg or get_config()
    # فاصله حد ضرر بین SL_MIN_PCT تا SL_MAX_PCT بسته به نوسان ارز
    sl_dist = max(
        entry_price * cfg.sl_min_pct,
        min(entry_price * cfg.sl_max_pct, atr14 * cfg.sl_atr_multiplier),
    )
    stop_loss = round(entry_price - sl_dist, 4)
    take_profit = round(entry_price + (sl_dist * cfg.rr_multiplier), 4)
    sl_pct = sl_dist / entry_price
    return stop_loss, take_profit, sl_pct


def execute_buy_with_risk_guard(
    symbol: str,
    confidence: int,
    reason: str,
    market_snapshot: dict[str, dict],
    embedding: list[float] | None,
    cfg: BotConfig | None = None,
) -> tuple[bool, str]:
    """فیلتر سخت‌گیرانه قوانین ریسک قبل از خرید با پول فیک"""
    cfg = cfg or get_config()
    if confidence < cfg.min_confidence_to_buy:
        return False, f"Blocked by risk rule: confidence {confidence} < {cfg.min_confidence_to_buy}"

    if symbol not in market_snapshot:
        return False, f"Blocked: invalid symbol {symbol}"

    open_trades = get_open_trades(cfg=cfg)
    if len(open_trades) >= cfg.max_open_positions:
        return False, f"Blocked: max open positions ({cfg.max_open_positions}) reached"

    if any(t["symbol"] == symbol for t in open_trades):
        return False, f"Blocked: position already open for {symbol}"

    current_prices = {s: d["price"] for s, d in market_snapshot.items()}
    total_equity = get_total_equity(current_prices, cfg=cfg)
    cash = get_wallet_balance(cfg=cfg)

    entry_price = float(market_snapshot[symbol]["price"])
    atr14 = float(market_snapshot[symbol]["atr14"])
    stop_loss, take_profit, sl_pct = calculate_swing_levels(entry_price, atr14, cfg=cfg)

    # محاسبه حجم بر اساس ریسک مجاز هر معامله
    risk_budget = total_equity * cfg.risk_per_trade_pct
    ideal_alloc = risk_budget / sl_pct
    max_alloc = min(cash * 0.95, total_equity * cfg.max_position_pct)
    allocated_usdt = round(min(ideal_alloc, max_alloc), 2)

    if allocated_usdt < cfg.min_trade_usdt:
        return False, f"Blocked: insufficient cash (${cash:.2f}) for minimum trade"

    trade_id = open_paper_trade(
        symbol=symbol,
        entry_price=entry_price,
        allocated_usdt=allocated_usdt,
        stop_loss=stop_loss,
        take_profit=take_profit,
        entry_reason=reason,
        market_snapshot=market_snapshot[symbol],
        embedding=embedding,
        cfg=cfg,
    )
    return True, (
        f"Executed Paper BUY #{trade_id} {symbol}: ${allocated_usdt} @ ${entry_price} "
        f"| SL=${stop_loss} | TP=${take_profit}"
    )
