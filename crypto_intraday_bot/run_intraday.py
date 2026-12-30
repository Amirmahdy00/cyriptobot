import json
import sys
from typing import Literal
from pydantic import BaseModel, Field

from config import BotConfig, get_config
from crypto_core.atomic_io import atomic_write_json
from crypto_core.locking import BotFileLock
from crypto_core.paths import get_bot_lock_path as get_lock_path
from llm_client import call_agent_json, get_embedding
from market_data import (
    evaluate_gatekeeper,
    fetch_cached_news_and_fng,
    fetch_intraday_snapshot,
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


class NewsSummary(BaseModel):
    sentiment: Literal["bullish", "neutral", "bearish"]
    macro_risk_alert: bool
    key_headline_en: str
    summary_fa: str


class IntradaySetup(BaseModel):
    setup_quality: Literal["strong", "moderate", "weak_no_trade"]
    bias: Literal["bullish", "neutral", "bearish"]
    best_candidate: str | None = Field(description="BTC/USDT, ETH/USDT, SOL/USDT or null")
    note_en: str
    note_fa: str


class ReflectionOutput(BaseModel):
    lesson_en: str
    lesson_fa: str


class TradeDecisionOutput(BaseModel):
    action: Literal["BUY", "CLOSE", "HOLD"]
    target_symbol: str | None
    confidence: int = Field(ge=0, le=100)
    reasoning_en: str
    reasoning_fa: str


def run_reflection_loop(cfg: BotConfig):
    try:
        pending = get_closed_trades_needing_reflection(cfg=cfg)
    except Exception as exc:
        print(f"\n[Reflection] WARNING: Could not query closed intraday trades: {exc}")
        return []
    if not pending:
        return []
    print(f"\n[Reflection] Reviewing {len(pending)} closed intraday trade(s)...")
    out = []
    for tr in pending:
        try:
            prompt = json.dumps(
                {
                    "symbol": tr["symbol"],
                    "pnl_pct": tr["pnl_pct"],
                    "close_reason": tr["close_reason"],
                    "entry_reason": tr["entry_reason"],
                    "snapshot": tr["market_snapshot_json"],
                },
                ensure_ascii=False,
            )
            ref, model_used = call_agent_json(
                system_role="You are Agent 3 (Intraday Post-Trade Coach). Summarize why this 15m/1h trade won or lost in 1 crisp rule.",
                user_prompt=prompt,
                schema=ReflectionOutput,
                models=cfg.agent3_models,
                cfg=cfg,
            )
            lesson = f"[{tr['symbol']} {tr['pnl_pct']}%] {ref.lesson_en}"
            vec = get_embedding(f"{tr['market_snapshot_json']} | {lesson}", cfg=cfg)
            update_trade_lesson(tr["id"], lesson, vec, cfg=cfg)
            out.append({"trade_id": tr["id"], "model": model_used, "lesson": lesson, "lesson_fa": ref.lesson_fa})
            print(f"   - Lesson saved for #{tr['id']} ({model_used}): {lesson}")
        except Exception as exc:
            print(
                f"   [Reflection] WARNING: Skipping Trade #{tr.get('id')} ({tr.get('symbol')}) "
                f"due to reflection failure: {exc}"
            )
    return out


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
    force_run = "--force" in sys.argv
    print(f"=== Fast Intraday Trader [{cfg.bot_type.upper()} | {cfg.trading_mode} | {cfg.strategy_version}] ===")
    print(cfg.format_effective_config())
    print(f"DB: {cfg.database_path}\n")
    init_db(initial_balance_usdt=cfg.initial_balance_usdt, cfg=cfg)

    # 1. دریافت قیمت و اندیکاتورهای 15m/1h/4h بدون مصرف توکن
    snapshot = fetch_intraday_snapshot(cfg.symbols, cfg=cfg)
    for sym, d in snapshot.items():
        print(f"   - {sym}: ${d['price']} | 15m RSI={d['m15']['rsi14']} Vol={d['m15']['vol_ratio']}x | 1h trend={d['h1']['trend']}")

    # 2. چک خودکار حد ضرر/سود/۴۸ ساعت
    auto_closed = check_and_close_triggered_trades(snapshot, cfg=cfg)
    if auto_closed:
        for c in auto_closed:
            print(f"   [Auto-Closed] #{c['trade_id']} {c['symbol']} ({c['close_reason']}): PnL=${c['pnl_usdt']} ({c['pnl_pct']}%)")

    run_reflection_loop(cfg=cfg)

    open_trades = get_open_trades(cfg=cfg)
    current_prices = {s: d["price"] for s, d in snapshot.items()}
    cash = get_wallet_balance(cfg=cfg)
    equity = get_total_equity(current_prices, cfg=cfg)
    print(f"\nPortfolio: Cash=${cash:.2f} | Equity=${equity:.2f} | Open={len(open_trades)}")

    # 3. دروازه‌بان پایتون: اگر بازار آرام است و معامله باز نداریم، هیچ ایجنتی صدا زده نمی‌شود!
    should_wake_ai, reasons = evaluate_gatekeeper(snapshot, open_trades)
    if not should_wake_ai and not force_run:
        print("\n[GATEKEEPER SKIP] Market is quiet -> 0 LLM tokens used.")
        log_decision("HOLD", None, 0, "Gatekeeper: market quiet (0 tokens)", "gatekeeper_python", cfg=cfg)
        return

    print(f"\n[GATEKEEPER TRIGGERED] Reasons: {reasons if reasons else ['--force test']}")

    # 4. دریافت اخبار کش‌شده (طبق NEWS_CACHE_TTL_SECONDS) و ایجنت ۱
    fng, news_items, from_cache = fetch_cached_news_and_fng(cfg=cfg)
    print(f"News source: {'cache' if from_cache else 'fresh RSS'} ({len(news_items)} headlines) | FnG={fng}")

    news_out, m1 = call_agent_json(
        system_role="You are Agent 1 (Intraday News Scanner). Summarize urgent market-moving crypto/macro risk concisely.",
        user_prompt=json.dumps({"fng": fng, "news": news_items}, ensure_ascii=False),
        schema=NewsSummary,
        models=cfg.agent1_models,
        cfg=cfg,
    )
    print(f"   - Agent 1 [{m1}]: Sentiment={news_out.sentiment} | MacroRisk={news_out.macro_risk_alert}")

    # 5. ایجنت ۲ (تحلیلگر سریع + فیلتر دوم قبل از مدل قوی)
    analyst_out, m2 = call_agent_json(
        system_role=(
            "You are Agent 2 (Intraday 15m/1h Market Analyst). Evaluate if there is a clean high-probability "
            "long setup (or exit warning for open trades). Mark setup_quality='weak_no_trade' if noisy/unclear."
        ),
        user_prompt=json.dumps(
            {"snapshot": snapshot, "news": news_out.model_dump(), "open_trades": len(open_trades)},
            ensure_ascii=False,
        ),
        schema=IntradaySetup,
        models=cfg.agent2_models,
        cfg=cfg,
    )
    print(f"   - Agent 2 [{m2}]: Quality={analyst_out.setup_quality} | Bias={analyst_out.bias} | Candidate={analyst_out.best_candidate}")

    # اگر معامله باز نداریم و ایجنت ۲ هم گفت موقعیت ضعیف است -> صرفه‌جویی در مصرف ایجنت ۴!
    if analyst_out.setup_quality == "weak_no_trade" and not open_trades and not force_run:
        print("\n[SAVED QUOTA] Agent 2 saw weak setup -> Skipping Agent 4 (HOLD).")
        log_decision("HOLD", None, 40, analyst_out.note_en, m2, cfg=cfg)
        return

    # 6. حافظه محلی (Embedding)
    state_summary = json.dumps({"bias": analyst_out.bias, "fng": fng, "snapshot": snapshot})
    query_vec = get_embedding(state_summary, cfg=cfg)
    memories = search_similar_memories(query_vec, top_k=3, cfg=cfg)

    # 7. ایجنت ۴ (تصمیم‌گیر نهایی)
    round_trip_fee_pct = (cfg.buy_fee_rate + cfg.sell_fee_rate) * 100
    decision, m4 = call_agent_json(
        system_role=(
            f"You are Agent 4 (Fast Spot Intraday Strategist, LONG only, {round_trip_fee_pct:g}% round-trip fee). "
            "Only BUY when 15m/1h risk-reward clearly exceeds fees; otherwise HOLD. "
            "Use CLOSE only to cut an open trade whose thesis broke."
        ),
        user_prompt=json.dumps(
            {
                "cash_usdt": cash,
                "equity_usdt": equity,
                "open_trades": open_trades,
                "analyst": analyst_out.model_dump(),
                "news": news_out.model_dump(),
                "past_memories": memories if memories else "No closed trades yet.",
            },
            ensure_ascii=False,
        ),
        schema=TradeDecisionOutput,
        models=cfg.agent4_models,
        cfg=cfg,
    )

    print(f"\n   [DECISION by {m4}] {decision.action} | {decision.target_symbol} | Confidence={decision.confidence}%")
    print(f"   Reason: {decision.reasoning_en}")
    log_decision(decision.action, decision.target_symbol, decision.confidence, decision.reasoning_en, m4, cfg=cfg)

    execution_msg = "No trade executed (HOLD)."
    if decision.action == "BUY" and decision.target_symbol:
        _, execution_msg = execute_buy_with_risk_guard(
            symbol=decision.target_symbol,
            confidence=decision.confidence,
            reason=decision.reasoning_en,
            snapshot=snapshot,
            embedding=query_vec,
            cfg=cfg,
        )
    elif decision.action == "CLOSE" and decision.target_symbol:
        match = [t for t in open_trades if t["symbol"] == decision.target_symbol]
        if match:
            res = close_paper_trade(
                match[0]["id"],
                current_prices[match[0]["symbol"]],
                "AI_EARLY_EXIT",
                cfg=cfg,
            )
            execution_msg = f"Closed #{res['trade_id']} {res['symbol']}: PnL=${res['pnl_usdt']} ({res['pnl_pct']}%)"
            run_reflection_loop(cfg=cfg)

    print(f"   [EXECUTION] {execution_msg}")

    atomic_write_json(
        cfg.report_path,
        {
            "cash_usdt": get_wallet_balance(cfg=cfg),
            "equity_usdt": get_total_equity(current_prices, cfg=cfg),
            "open_trades": get_open_trades(cfg=cfg),
            "gatekeeper_reasons": reasons,
            "agent1_news": {"model": m1, **news_out.model_dump()},
            "agent2_analyst": {"model": m2, **analyst_out.model_dump()},
            "memories": memories,
            "agent4_decision": {"model": m4, **decision.model_dump()},
            "execution": execution_msg,
        },
        indent=2,
        ensure_ascii=False,
    )
    print(f"Report saved to: {cfg.report_path}")


if __name__ == "__main__":
    main()
