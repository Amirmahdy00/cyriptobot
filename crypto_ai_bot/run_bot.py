import json
import sys
from config import BotConfig, get_config
from crypto_core.atomic_io import atomic_write_json
from crypto_core.locking import BotFileLock
from crypto_core.paths import get_bot_lock_path as get_lock_path
from typing import Literal
from pydantic import BaseModel, Field

from llm_client import call_agent_json, get_embedding
from market_data import (
    calculate_indicators,
    fetch_crypto_news,
    fetch_fear_and_greed,
    fetch_ohlcv_df,
)
from paper_db import (
    close_paper_trade,
    get_closed_trades_needing_reflection,
    get_open_trades,
    get_total_equity,
    get_wallet_balance,
    init_db,
    log_decision,
    search_similar_memories,
    update_trade_lesson,
)
from risk_engine import check_and_close_triggered_trades, execute_buy_with_risk_guard

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


# --- قراردادهای خروجی JSON هر ایجنت ---
class VerifiedEvent(BaseModel):
    asset: str
    impact: Literal["positive", "negative", "neutral", "volatility_risk"]
    credibility: Literal["high", "medium", "low_rumor"]
    summary_en: str
    summary_fa: str


class NewsVerificationOutput(BaseModel):
    overall_sentiment: Literal["bullish", "cautiously_bullish", "neutral", "cautiously_bearish", "bearish"]
    macro_risk_alert: bool
    key_events: list[VerifiedEvent]


class AssetStructure(BaseModel):
    symbol: str
    regime: Literal["uptrend", "downtrend", "oversold_bounce_watch", "overbought_risk", "range"]
    note_en: str


class MarketStructureOutput(BaseModel):
    market_bias: Literal["bullish", "neutral", "bearish"]
    volatility_state: Literal["low", "normal", "high"]
    assets: list[AssetStructure]
    summary_en: str
    summary_fa: str


class ReflectionOutput(BaseModel):
    mistake_or_success_factor: str = Field(description="Concise English lesson for future trades")
    lesson_fa: str = Field(description="Concise Persian lesson")


class TradeDecisionOutput(BaseModel):
    action: Literal["BUY", "CLOSE", "HOLD"]
    target_symbol: str | None = Field(description="One of BTC/USDT, ETH/USDT, SOL/USDT if BUY or CLOSE, else null")
    confidence: int = Field(ge=0, le=100)
    reasoning_en: str
    reasoning_fa: str


def run_reflection_loop(cfg: BotConfig):
    """ایجنت ۳ (بخش بازبینی): یادگیری از معاملات بسته‌شده (خطای بازبینی نباید چرخه را متوقف کند)"""
    try:
        pending = get_closed_trades_needing_reflection(cfg=cfg)
    except Exception as exc:
        print(f"\n[Reflection] WARNING: Could not query closed trades for reflection: {exc}")
        return []
    if not pending:
        return []

    print(f"\n[Reflection] Reviewing {len(pending)} closed trade(s) to extract lessons...")
    lessons_added = []
    for tr in pending:
        try:
            system_role = (
                "You are Agent 3 (Post-Trade Reflection Coach) for a 1-2 week crypto swing bot. "
                "Analyze why this trade won or lost based on entry reason, market snapshot, and PnL. "
                "Produce a short, actionable rule for future similar setups."
            )
            prompt = json.dumps(
                {
                    "symbol": tr["symbol"],
                    "entry_price": tr["entry_price"],
                    "exit_price": tr["exit_price"],
                    "pnl_pct": tr["pnl_pct"],
                    "close_reason": tr["close_reason"],
                    "entry_reason": tr["entry_reason"],
                    "snapshot": tr["market_snapshot_json"],
                },
                ensure_ascii=False,
            )
            ref_out, model_used = call_agent_json(
                system_role=system_role,
                user_prompt=prompt,
                schema=ReflectionOutput,
                models=cfg.agent3_models,
                cfg=cfg,
            )
            lesson_full = f"[{tr['symbol']} PnL {tr['pnl_pct']}%] {ref_out.mistake_or_success_factor}"
            vec = get_embedding(
                f"{tr['snapshot'] if 'snapshot' in tr else tr['market_snapshot_json']} | {lesson_full}",
                cfg=cfg,
            )
            update_trade_lesson(tr["id"], lesson_full, vec, cfg=cfg)
            lessons_added.append({"trade_id": tr["id"], "model": model_used, "lesson": lesson_full, "lesson_fa": ref_out.lesson_fa})
            print(f"   - Saved lesson for Trade #{tr['id']} ({model_used}): {lesson_full}")
        except Exception as exc:
            print(
                f"   [Reflection] WARNING: Skipping Trade #{tr.get('id')} ({tr.get('symbol')}) "
                f"due to reflection failure: {exc}"
            )

    return lessons_added


def main():
    cfg = get_config()
    lock = BotFileLock(get_lock_path(cfg))
    if not lock.acquire():
        print(f"[Lock] Another {cfg.bot_type} instance is already running (lock: {lock.lock_path}). Exiting cleanly.")
        return
    try:
        _run_cycle(cfg)
    finally:
        lock.release()


def _run_cycle(cfg: BotConfig):
    print(f"=== Multi-Agent Crypto Trader [{cfg.bot_type.upper()} | {cfg.trading_mode} | {cfg.strategy_version}] ===")
    print(cfg.format_effective_config())
    print(f"DB: {cfg.database_path}\n")
    init_db(initial_balance_usdt=cfg.initial_balance_usdt, cfg=cfg)

    # 1. دریافت داده‌های بازار و اندیکاتورها (بدون توکن)
    market_snapshot = {}
    print("1) Fetching live market data & Python indicators...")
    for sym in cfg.symbols:
        df = fetch_ohlcv_df(sym, timeframe=cfg.analysis_timeframe, limit=100, cfg=cfg)
        stats = calculate_indicators(df)
        market_snapshot[sym] = stats
        print(f"   - {sym}: ${stats['price']} | RSI={stats['rsi14']} | 7d={stats['change_7d_pct']}% | {stats['trend_ema']}")

    fng = fetch_fear_and_greed(cfg=cfg)
    news_items = fetch_crypto_news(max_per_feed=5, cfg=cfg)
    print(f"   - Fear & Greed: {fng} | Raw news: {len(news_items)}")

    # 2. چک خودکار حد ضرر، حد سود و انقضای ۱۴ روزه برای معاملات باز
    auto_closed = check_and_close_triggered_trades(market_snapshot, cfg=cfg)
    if auto_closed:
        print("\n2) Risk Engine auto-closed position(s):")
        for c in auto_closed:
            print(f"   - Trade #{c['trade_id']} {c['symbol']} closed ({c['close_reason']}): PnL ${c['pnl_usdt']} ({c['pnl_pct']}%)")

    # 3. حلقه بازبینی و ذخیره درس معاملات بسته‌شده
    new_lessons = run_reflection_loop(cfg=cfg)

    current_prices = {s: d["price"] for s, d in market_snapshot.items()}
    cash = get_wallet_balance(cfg=cfg)
    equity = get_total_equity(current_prices, cfg=cfg)
    open_trades = get_open_trades(cfg=cfg)
    print(f"\n3) Portfolio: Cash=${cash:.2f} | Total Equity=${equity:.2f} | Open Positions={len(open_trades)}")

    # 4. ایجنت ۱: صحت‌سنج و فیلتر اخبار
    print("\n4) Running Agent 1 (News Verifier)...")
    news_out, m1 = call_agent_json(
        system_role=(
            "You are Agent 1 (News Verifier) for a 1-2 week crypto swing bot. "
            "Filter ads, hype, and weak rumors. Return up to 5 verified high-impact events."
        ),
        user_prompt=json.dumps({"fear_and_greed": fng, "news": news_items}, ensure_ascii=False),
        schema=NewsVerificationOutput,
        models=cfg.agent1_models,
        cfg=cfg,
    )
    print(f"   - [{m1}] Sentiment={news_out.overall_sentiment} | MacroAlert={news_out.macro_risk_alert}")

    # 5. ایجنت ۲: تحلیلگر بی‌طرف ساختار بازار
    print("5) Running Agent 2 (Market Structure Analyst)...")
    analyst_out, m2 = call_agent_json(
        system_role=(
            "You are Agent 2 (Neutral Market Structure Analyst) for a 1-2 week swing horizon. "
            "Describe trend, momentum, oversold/overbought zones, and risks objectively based on data. "
            "Do NOT give buy/sell orders."
        ),
        user_prompt=json.dumps(
            {
                "indicators": market_snapshot,
                "fear_and_greed": fng,
                "verified_news": news_out.model_dump(),
            },
            ensure_ascii=False,
        ),
        schema=MarketStructureOutput,
        models=cfg.agent2_models,
        cfg=cfg,
    )
    print(f"   - [{m2}] Bias={analyst_out.market_bias} | Volatility={analyst_out.volatility_state}")

    # 6. ایجنت ۳ (بخش یادآوری حافظه): Embedding و جستجو در معاملات قبلی
    print("6) Querying Local Memory (Embedding Search)...")
    state_text = json.dumps(
        {
            "bias": analyst_out.market_bias,
            "fng": fng,
            "indicators": {s: {"rsi": d["rsi14"], "trend": d["trend_ema"], "7d": d["change_7d_pct"]} for s, d in market_snapshot.items()},
            "news_sentiment": news_out.overall_sentiment,
        }
    )
    query_vec = get_embedding(state_text, cfg=cfg)
    memories = search_similar_memories(query_vec, top_k=3, cfg=cfg)
    print(f"   - Found {len(memories)} relevant past trade memory(ies).")

    # 7. ایجنت ۴: تصمیم‌گیر و استراتژیست نهایی
    print("7) Running Agent 4 (Decision Strategist)...")
    decision, m4 = call_agent_json(
        system_role=(
            "You are Agent 4 (Swing Strategist) for a 1-2 week spot crypto portfolio (LONG only, no leverage). "
            "Be patient and selective: choose HOLD when trend is bearish and macro risk is unclear, "
            "or BUY only when reward/risk is compelling. Never exceed open position limits; use CLOSE only if "
            "an open trade's thesis has clearly broken."
        ),
        user_prompt=json.dumps(
            {
                "cash_usdt": cash,
                "total_equity_usdt": equity,
                "open_trades": [
                    {"id": t["id"], "symbol": t["symbol"], "entry": t["entry_price"], "sl": t["stop_loss"], "tp": t["take_profit"]}
                    for t in open_trades
                ],
                "market_structure": analyst_out.model_dump(),
                "verified_news": news_out.model_dump(),
                "past_memories": memories if memories else "No closed trades yet (first cycle).",
            },
            ensure_ascii=False,
        ),
        schema=TradeDecisionOutput,
        models=cfg.agent4_models,
        cfg=cfg,
    )

    print(f"\n   [DECISION by {m4}] Action={decision.action} | Target={decision.target_symbol} | Confidence={decision.confidence}%")
    print(f"   Reason: {decision.reasoning_en}")

    log_decision(decision.action, decision.target_symbol, decision.confidence, decision.reasoning_en, m4, cfg=cfg)

    # 8. اجرای امن در کیف‌پول پول فیک توسط موتور ریسک پایتون
    execution_msg = "No trade executed (HOLD)."
    if decision.action == "BUY" and decision.target_symbol:
        ok, execution_msg = execute_buy_with_risk_guard(
            symbol=decision.target_symbol,
            confidence=decision.confidence,
            reason=decision.reasoning_en,
            market_snapshot=market_snapshot,
            embedding=query_vec,
            cfg=cfg,
        )
    elif decision.action == "CLOSE" and decision.target_symbol:
        matching = [t for t in open_trades if t["symbol"] == decision.target_symbol]
        if matching:
            tr = matching[0]
            res = close_paper_trade(
                tr["id"],
                exit_price=current_prices[tr["symbol"]],
                close_reason="AI_EARLY_EXIT",
                cfg=cfg,
            )
            execution_msg = f"Closed Trade #{res['trade_id']} {res['symbol']}: PnL ${res['pnl_usdt']} ({res['pnl_pct']}%)"
            run_reflection_loop(cfg=cfg)
        else:
            execution_msg = f"Ignored CLOSE: no open trade for {decision.target_symbol}"

    print(f"   [EXECUTION] {execution_msg}")

    # ذخیره گزارش کامل به فارسی و انگلیسی
    full_report = {
        "cash_usdt": get_wallet_balance(cfg=cfg),
        "total_equity_usdt": get_total_equity(current_prices, cfg=cfg),
        "open_trades": get_open_trades(cfg=cfg),
        "auto_closed": auto_closed,
        "new_lessons": new_lessons,
        "agent1_news": {"model": m1, **news_out.model_dump()},
        "agent2_analyst": {"model": m2, **analyst_out.model_dump()},
        "memories_used": memories,
        "agent4_decision": {"model": m4, **decision.model_dump()},
        "execution": execution_msg,
    }
    atomic_write_json(cfg.report_path, full_report, indent=2, ensure_ascii=False)

    print(f"\nFull Persian/English report saved to: {cfg.report_path}")
    print("=== Cycle Complete! ===")


if __name__ == "__main__":
    main()