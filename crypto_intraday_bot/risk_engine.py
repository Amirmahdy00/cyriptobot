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
    snapshot: dict[str, dict],
    cfg: BotConfig | None = None,
) -> list[dict]:
    cfg = cfg or get_config()
    closed = []
    now = datetime.now(timezone.utc)
    for tr in get_open_trades(cfg=cfg):
        sym = tr["symbol"]
        if sym not in snapshot:
            continue
        price = float(snapshot[sym]["price"])
        hours_open = (now - datetime.fromisoformat(tr["opened_at"])).total_seconds() / 3600.0

        trigger = None
        if price <= tr["stop_loss"]:
            trigger = "STOP_LOSS"
        elif price >= tr["take_profit"]:
            trigger = "TAKE_PROFIT"
        elif hours_open >= cfg.max_hold_hours:
            # برچسب قدیمی برای حفظ سازگاری گزارش‌ها تغییر نمی‌کند
            trigger = "TIME_EXIT_48H"

        if trigger:
            closed.append(
                close_paper_trade(
                    tr["id"],
                    exit_price=price,
                    close_reason=trigger,
                    cfg=cfg,
                )
            )
    return closed


def calculate_intraday_levels(
    entry_price: float,
    atr14_1h: float,
    cfg: BotConfig | None = None,
) -> tuple[float, float, float]:
    cfg = cfg or get_config()
    # حد ضرر بین SL_MIN_PCT تا SL_MAX_PCT متناسب با ATR تایم‌فریم ۱ ساعته
    sl_dist = max(
        entry_price * cfg.sl_min_pct,
        min(entry_price * cfg.sl_max_pct, atr14_1h * cfg.sl_atr_multiplier),
    )
    stop_loss = round(entry_price - sl_dist, 4)
    take_profit = round(entry_price + (sl_dist * cfg.rr_multiplier), 4)
    return stop_loss, take_profit, (sl_dist / entry_price)


def execute_buy_with_risk_guard(
    symbol: str,
    confidence: int,
    reason: str,
    snapshot: dict[str, dict],
    embedding: list[float] | None,
    cfg: BotConfig | None = None,
) -> tuple[bool, str]:
    cfg = cfg or get_config()
    if confidence < cfg.min_confidence_to_buy:
        return False, f"Blocked: confidence {confidence} < {cfg.min_confidence_to_buy}"
    if symbol not in snapshot:
        return False, f"Blocked: invalid symbol {symbol}"

    open_trades = get_open_trades(cfg=cfg)
    if len(open_trades) >= cfg.max_open_positions:
        return False, f"Blocked: max {cfg.max_open_positions} open trades reached"
    if any(t["symbol"] == symbol for t in open_trades):
        return False, f"Blocked: {symbol} already open"

    current_prices = {s: d["price"] for s, d in snapshot.items()}
    total_equity = get_total_equity(current_prices, cfg=cfg)
    cash = get_wallet_balance(cfg=cfg)

    entry_price = float(snapshot[symbol]["price"])
    atr14_1h = float(snapshot[symbol]["h1"]["atr14"])
    stop_loss, take_profit, sl_pct = calculate_intraday_levels(entry_price, atr14_1h, cfg=cfg)

    risk_budget = total_equity * cfg.risk_per_trade_pct
    ideal_alloc = risk_budget / sl_pct
    max_alloc = min(cash * 0.95, total_equity * cfg.max_position_pct)
    allocated_usdt = round(min(ideal_alloc, max_alloc), 2)

    if allocated_usdt < cfg.min_trade_usdt:
        return False, f"Blocked: insufficient cash (${cash:.2f})"

    tid = open_paper_trade(
        symbol=symbol,
        entry_price=entry_price,
        allocated_usdt=allocated_usdt,
        stop_loss=stop_loss,
        take_profit=take_profit,
        entry_reason=reason,
        market_snapshot=snapshot[symbol],
        embedding=embedding,
        cfg=cfg,
    )
    return True, f"Paper BUY #{tid} {symbol}: ${allocated_usdt} @ ${entry_price} | SL=${stop_loss} | TP=${take_profit}"
