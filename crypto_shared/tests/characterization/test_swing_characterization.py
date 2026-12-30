"""Swing characterization tests — CURRENT production behavior, pinned.

Known bugs (labeled in each test):
  * (iloc[-1]) calculate_indicators reads the LAST candle, which may be
    unclosed; Section 2.1 requires closed candles only.
  * (EMA50 warm-up) EMA50 needs ~50+ bars to stabilize; short series lie.
  * (N2) Swing portfolio cap (MAX_PORTFOLIO_RISK_PCT) is declared but not
    enforced; only max_position_pct and max_open_positions bound sizing.
  * (Swing 0% fee) buy_fee_rate/sell_fee_rate are declared, not enforced:
    qty = allocated_usdt / entry_price and closes book gross proceeds.
  * (unexcused slippage) entry/exit/SL slippage rates are declared, not enforced.
  * (embedding overwrite) update_trade_lesson overwrites embedding_json.
  * (missing symbol filter) search_similar_memories ignores symbol.
  * (unclosed connections) `with get_conn(cfg)` commits but does not close.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent.parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from harness.subprocess_runner import swing_code
from harness.temp_db import TEMP_DB_ROOT, TempDB

OVERRIDES = {
    "TRADING_MODE": "TEST",
    "TEST_ROOT_DIR": str(TEMP_DB_ROOT),
    "INITIAL_BALANCE_USDT": "1000.0",
    "MAX_OPEN_POSITIONS": "1",
    "MAX_POSITION_PCT": "0.35",
    "RISK_PER_TRADE_PCT": "0.02",
    "MIN_TRADE_USDT": "20.0",
    "MAX_HOLD_HOURS": "336",
    "SL_MIN_PCT": "0.04",
    "SL_MAX_PCT": "0.12",
    "SL_ATR_MULTIPLIER": "1.8",
    "RR_MULTIPLIER": "2.2",
    "MIN_CONFIDENCE_TO_BUY": "65",
    "BUY_FEE_RATE": "0.001",
    "SELL_FEE_RATE": "0.001",
}

SYMBOL_SNAPSHOT = {
    "BTC/USDT": {"price": 100.0, "atr14": 3.0},
    "ETH/USDT": {"price": 100.0, "atr14": 3.0},
}


def swing_run(code: str, db_path: Path | None = None, **extra):
    overrides = dict(OVERRIDES)
    if db_path is not None:
        overrides["DATABASE_PATH"] = str(db_path)
    overrides.update({k: str(v) for k, v in extra.items()})
    header = (
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS_DIR)!r})\n"
        f"OVERRIDES = {overrides!r}\n"
        f"SYMBOL_SNAPSHOT = {SYMBOL_SNAPSHOT!r}\n"
    )
    env_overrides = {
        k: v for k, v in overrides.items() if k in ("TRADING_MODE", "TEST_ROOT_DIR", "DATABASE_PATH")
    }
    return swing_code(header + code, **env_overrides)


class TestSwingCharacterization(unittest.TestCase):
    maxDiff = None

    def test_indicators_record_current_values(self):
        # BUG LABEL (iloc[-1]): indicator values come from the last candle
        # (df.close.iloc[-1]), which may be unclosed. Closed-candle-only rule
        # is deferred to a later stage.
        # BUG LABEL (EMA50 warm-up): EMA50 needs >= 50 bars; the fixture uses
        # 140 bars so EMA50 is warm, but a shorter series would produce a
        # misleading trend_ema.
        code = r"""
from config import load_config, reset_config_cache
from harness.fixtures import SWING_OHLCV_1D, load_ohlcv_df
import market_data

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)

df = load_ohlcv_df(SWING_OHLCV_1D)
ind = market_data.calculate_indicators(df)

expected = {
    "exchange_source": "fixture",
    "price": 102.36,
    "ema20": 102.4,
    "ema50": 102.21,
    "rsi14": 49.63,
    "atr14": 0.82,
    "atr_percent": 0.8,
    "change_7d_pct": 0.03,
    "change_14d_pct": -0.04,
    "trend_ema": "bullish",
}
for key, value in expected.items():
    assert ind[key] == value, (key, ind[key], value)
assert set(ind) == set(expected), ind.keys()
print("RESULT_JSON:" + json.dumps({"indicators": ind}))
"""
        res = swing_run(code)
        self.assertEqual(res["indicators"]["price"], 102.36)
        self.assertEqual(res["indicators"]["ema50"], 102.21)
        self.assertEqual(res["indicators"]["trend_ema"], "bullish")

    def test_levels_and_sizing_record_current_values(self):
        # entry=100.0, atr14=3.0: sl_dist = max(4.0, min(12.0, 5.4)) = 5.4
        # SL=94.6, TP=111.88, sl_pct=0.054 (in [0.04, 0.12])
        code = r"""
from config import load_config, reset_config_cache
import paper_db
import risk_engine

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

sl, tp, sl_pct = risk_engine.calculate_swing_levels(100.0, 3.0, cfg=cfg)
assert sl == 94.6, sl
assert tp == 111.88, tp
assert abs(sl_pct - 0.054) < 1e-9, sl_pct

ok1, msg1 = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 65, "test", SYMBOL_SNAPSHOT, None, cfg=cfg)
assert ok1, msg1
open_tr = paper_db.get_open_trades(cfg=cfg)
assert len(open_tr) == 1
trade = open_tr[0]
assert abs(trade["qty"] - 3.5) < 1e-6, trade["qty"]   # 350 / 100 : NO fee deducted
# BUG LABEL (Swing 0% fee): buy_fee_rate (0.001) declared but not enforced,
# so qty = allocated_usdt / entry_price and no entry fee is recorded.
# BUG LABEL (N2): portfolio cap MAX_PORTFOLIO_RISK_PCT=0.02 is declared but
# not enforced anywhere; only max_position_pct (350.00) capped this allocation.

# max open positions blocks the second symbol
ok2, msg2 = risk_engine.execute_buy_with_risk_guard("ETH/USDT", 90, "test", SYMBOL_SNAPSHOT, None, cfg=cfg)
assert not ok2 and "max open positions (1)" in msg2, msg2

# confidence below the minimum is blocked
ok3, msg3 = risk_engine.execute_buy_with_risk_guard("ETH/USDT", 64, "test", SYMBOL_SNAPSHOT, None, cfg=cfg)
assert not ok3 and "confidence 64 < 65" in msg3, msg3

print("RESULT_JSON:" + json.dumps({
    "stop_loss": sl,
    "take_profit": tp,
    "sl_pct": sl_pct,
    "qty": trade["qty"],
}))
"""
        with TempDB(prefix="swing_lvl") as db_path:
            res = swing_run(code, db_path=db_path)
        self.assertEqual(res["stop_loss"], 94.6)
        self.assertEqual(res["take_profit"], 111.88)
        self.assertEqual(res["qty"], 3.5)

    def test_accounting_fees_omitted(self):
        # BUG LABEL (Swing 0% fee): Swing open_paper_trade / close_paper_trade
        # never apply buy_fee_rate or sell_fee_rate. Fees are declared but
        # not enforced until Stage 2.1/2.2.
        code = r"""
from config import load_config, reset_config_cache
import paper_db

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)

paper_db.init_db(cfg=cfg)
trade_id = paper_db.open_paper_trade(
    symbol="BTC/USDT", entry_price=100.0, allocated_usdt=350.0,
    stop_loss=94.6, take_profit=111.88, entry_reason="test",
    market_snapshot={"price": 100.0, "atr14": 3.0},
    embedding=[0.1, 0.2], cfg=cfg,
)
wallet_after_entry = paper_db.get_wallet_balance(cfg=cfg)
assert abs(wallet_after_entry - 650.0) < 1e-6, wallet_after_entry
# qty = 350 / 100 = 3.5 : no entry fee deducted from allocation
trades = paper_db.get_open_trades(cfg=cfg)
assert abs(trades[0]["qty"] - 3.5) < 1e-6

equity_before_close = paper_db.get_total_equity({"BTC/USDT": 110.0}, cfg=cfg)
assert abs(equity_before_close - 1035.0) < 1e-6, equity_before_close

closed = paper_db.close_paper_trade(trade_id, exit_price=110.0, close_reason="TAKE_PROFIT", cfg=cfg)
assert abs(closed["pnl_usdt"] - 35.0) < 1e-6, closed
# BUG LABEL (Swing omits buy/sell fees): close_paper_trade books gross proceeds
# (3.5 * 110 = 385) and returns NO fees_paid_usdt field at all.
assert "fees_paid_usdt" not in closed, closed.keys()
wallet_after_exit = paper_db.get_wallet_balance(cfg=cfg)
assert abs(wallet_after_exit - 1035.0) < 1e-6, wallet_after_exit

print("RESULT_JSON:" + json.dumps({
    "wallet_after_entry": wallet_after_entry,
    "pnl_usdt": closed["pnl_usdt"],
    "wallet_after_exit": wallet_after_exit,
}))
"""
        with TempDB(prefix="swing_acct") as db_path:
            res = swing_run(code, db_path=db_path)
        self.assertEqual(res["pnl_usdt"], 35.0)
        self.assertEqual(res["wallet_after_exit"], 1035.0)

    def test_memory_embedding_overwrite_and_no_symbol_filter(self):
        # BUG LABEL (embedding overwrite): update_trade_lesson(embedding=...)
        # overwrites embedding_json on the trade row.
        # BUG LABEL (missing symbol filter): search_similar_memories returns
        # closed trades of ANY symbol; there is no symbol filter.
        code = r"""
from config import load_config, reset_config_cache
import paper_db

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

trade_id = paper_db.open_paper_trade(
    symbol="BTC/USDT", entry_price=100.0, allocated_usdt=100.0,
    stop_loss=95.0, take_profit=110.0, entry_reason="test",
    market_snapshot={"price": 100.0}, embedding=[1.0, 0.0], cfg=cfg,
)
paper_db.close_paper_trade(trade_id, exit_price=110.0, close_reason="TAKE_PROFIT", cfg=cfg)

paper_db.update_trade_lesson(trade_id, "lesson one", embedding=[0.9, 0.1], cfg=cfg)
with paper_db.get_conn(cfg) as conn:
    row = conn.execute("SELECT embedding_json FROM trades WHERE id = ?", (trade_id,)).fetchone()
    assert row["embedding_json"] == json.dumps([0.9, 0.1]), row  # embedding overwritten

# second closed trade on a different symbol with a very different embedding
trade_id_2 = paper_db.open_paper_trade(
    symbol="ETH/USDT", entry_price=100.0, allocated_usdt=100.0,
    stop_loss=95.0, take_profit=110.0, entry_reason="test",
    market_snapshot={"price": 100.0}, embedding=[0.0, 1.0], cfg=cfg,
)
paper_db.close_paper_trade(trade_id_2, exit_price=110.0, close_reason="STOP_LOSS", cfg=cfg)
paper_db.update_trade_lesson(trade_id_2, "eth lesson", embedding=[0.0, 1.0], cfg=cfg)

# search without symbol filter: ETH trade is returned although query targets BTC-like memory
results = paper_db.search_similar_memories([0.9, 0.1], top_k=5, cfg=cfg)
ids_found = {r["trade_id"] for r in results}
assert trade_id in ids_found and trade_id_2 in ids_found, results  # no symbol filter
assert len(results) == 2

print("RESULT_JSON:" + json.dumps({
    "embedding_after_update": json.loads(row["embedding_json"]),
    "results": results,
}))
"""
        with TempDB(prefix="swing_mem") as db_path:
            res = swing_run(code, db_path=db_path)
        self.assertEqual(len(res["results"]), 2)

    def test_unclosed_connections(self):
        # BUG LABEL (unclosed connections): `with get_conn(cfg) as conn:`
        # commits on exit but does NOT close the connection; it stays usable
        # until the process ends or close() is called explicitly.
        code = r"""
from config import load_config, reset_config_cache
import paper_db

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

conn = paper_db.get_conn(cfg)
with conn:
    conn.execute("SELECT 1")
# The connection is still usable after the `with` block: not closed by the context manager.
assert conn.execute("SELECT 1").fetchone()[0] == 1
conn.close()
# Closing twice must not raise (idempotent cleanup in tests).
conn.close()
print("RESULT_JSON:" + json.dumps({"ok": True}))
"""
        with TempDB(prefix="swing_conn") as db_path:
            res = swing_run(code, db_path=db_path)
        self.assertTrue(res["ok"])

    def test_time_exit_label(self):
        # TIME_EXIT uses the legacy "TIME_EXIT_14D" label (336h = 14 days)
        # kept for report compatibility; check_and_close_triggered_trades
        # compares wall-clock days_open against max_hold_hours / 24.
        code = r"""
from datetime import datetime, timedelta, timezone
from config import load_config, reset_config_cache
import paper_db
import risk_engine

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

paper_db.open_paper_trade(
    symbol="BTC/USDT", entry_price=100.0, allocated_usdt=100.0,
    stop_loss=95.0, take_profit=110.0, entry_reason="test",
    market_snapshot={"price": 100.0, "atr14": 3.0}, embedding=None, cfg=cfg,
)
open_tr = paper_db.get_open_trades(cfg=cfg)
old_ts = (datetime.now(timezone.utc) - timedelta(hours=400)).isoformat()
with paper_db.get_conn(cfg) as conn:
    conn.execute("UPDATE trades SET opened_at = ? WHERE id = ?", (old_ts, open_tr[0]["id"]))
    conn.commit()

snap = {"BTC/USDT": {"price": 100.0, "atr14": 3.0}}
closed = risk_engine.check_and_close_triggered_trades(snap, cfg=cfg)
assert len(closed) == 1
assert closed[0]["close_reason"] == "TIME_EXIT_14D", closed[0]["close_reason"]
print("RESULT_JSON:" + json.dumps({"close_reason": closed[0]["close_reason"]}))
"""
        with TempDB(prefix="swing_time") as db_path:
            res = swing_run(code, db_path=db_path)
        self.assertEqual(res["close_reason"], "TIME_EXIT_14D")


if __name__ == "__main__":
    unittest.main()
