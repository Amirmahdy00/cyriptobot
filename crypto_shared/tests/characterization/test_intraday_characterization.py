"""Intraday characterization tests — CURRENT production behavior, pinned.

Known bugs (labeled in each test):
  * (iloc[-1]) _calc_tf_stats reads the LAST candle (close.iloc[-1],
    ema*.iloc[-1], rsi14.iloc[-1], atr14.iloc[-1]), which may be unclosed;
    Section 2.1 requires closed candles only.
  * (EMA50 warm-up) fetch_intraday_snapshot uses limit=80 bars, giving weak
    warm-up for EMA50.
  * (N1) RISK_PER_TRADE_PCT=0.015 never binds: even at SL_MAX_PCT=0.035,
    1.5% / 3.5% = 42.86% > MAX_POSITION_PCT=35%, so every trade is capped at
    35% of equity.
  * (zero slippage) entry/exit/SL slippage rates are declared, not enforced.
  * (N14) evaluate_gatekeeper wakes all agents whenever open_trades is
    non-empty, wakes on overbought (RSI 15m >= 68) with no open position,
    and re-fires on persistent conditions.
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

from harness.subprocess_runner import intraday_code
from harness.temp_db import TEMP_DB_ROOT, TempDB

OVERRIDES = {
    "TRADING_MODE": "TEST",
    "TEST_ROOT_DIR": str(TEMP_DB_ROOT),
    "INITIAL_BALANCE_USDT": "1000.0",
    "MAX_OPEN_POSITIONS": "2",
    "MAX_POSITION_PCT": "0.35",
    "RISK_PER_TRADE_PCT": "0.015",
    "MAX_PORTFOLIO_RISK_PCT": "0.03",
    "MIN_TRADE_USDT": "20.0",
    "MAX_HOLD_HOURS": "48",
    "SL_MIN_PCT": "0.012",
    "SL_MAX_PCT": "0.035",
    "SL_ATR_MULTIPLIER": "1.6",
    "RR_MULTIPLIER": "2.0",
    "MIN_CONFIDENCE_TO_BUY": "68",
    "BUY_FEE_RATE": "0.001",
    "SELL_FEE_RATE": "0.001",
}


def intraday_run(code: str, db_path: Path | None = None, **extra):
    overrides = dict(OVERRIDES)
    if db_path is not None:
        overrides["DATABASE_PATH"] = str(db_path)
    overrides.update({k: str(v) for k, v in extra.items()})
    header = (
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS_DIR)!r})\n"
        f"OVERRIDES = {overrides!r}\n"
    )
    env_overrides = {
        k: v for k, v in overrides.items() if k in ("TRADING_MODE", "TEST_ROOT_DIR", "DATABASE_PATH")
    }
    return intraday_code(header + code, **env_overrides)


class TestIntradayCharacterization(unittest.TestCase):
    maxDiff = None

    def test_indicators_15m_1h_4h_record_current_values(self):
        # BUG LABEL (iloc[-1]): _calc_tf_stats reads the last candle (iloc[-1]),
        # which may be unclosed.
        # BUG LABEL (EMA50 warm-up): fetch_intraday_snapshot fetches limit=80
        # bars, giving weak EMA50 warm-up; fixtures have 200 bars here.
        code = r"""
from config import load_config, reset_config_cache
from harness.fixtures import (
    INTRADAY_OHLCV_15M,
    INTRADAY_OHLCV_1H,
    INTRADAY_OHLCV_4H,
    load_ohlcv_df,
)
import market_data

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)

fixture_map = {
    "15m": load_ohlcv_df(INTRADAY_OHLCV_15M),
    "1h": load_ohlcv_df(INTRADAY_OHLCV_1H),
    "4h": load_ohlcv_df(INTRADAY_OHLCV_4H),
}

orig_fetch = market_data.fetch_ohlcv_df
try:
    market_data.fetch_ohlcv_df = lambda sym, tf, limit=80, cfg=None: fixture_map[tf]
    snap = market_data.fetch_intraday_snapshot(["BTC/USDT"], cfg=cfg)
finally:
    market_data.fetch_ohlcv_df = orig_fetch

expected_m15 = {
    "price": 99.5159,
    "ema9": 99.5705,
    "ema21": 99.6829,
    "ema50": 99.9686,
    "rsi14": 41.81,
    "atr14": 0.7979,
    "atr_pct": 0.8,
    "vol_ratio": 1.16,
    "change_4bars_pct": 0.09,
    "ema_cross_up": False,
    "ema_cross_down": False,
    "trend": "bearish",
}
expected_h1 = {
    "price": 98.5299,
    "ema9": 98.871,
    "ema21": 99.1638,
    "ema50": 99.5245,
    "rsi14": 25.25,
    "atr14": 0.7941,
    "atr_pct": 0.81,
    "vol_ratio": 1.16,
    "change_4bars_pct": -0.42,
    "ema_cross_up": False,
    "ema_cross_down": False,
    "trend": "bearish",
}
expected_h4 = {
    "price": 98.8052,
    "ema9": 98.8826,
    "ema21": 99.0056,
    "ema50": 99.2208,
    "rsi14": 40.02,
    "atr14": 0.7925,
    "atr_pct": 0.8,
    "vol_ratio": 1.16,
    "change_4bars_pct": -0.13,
    "ema_cross_up": False,
    "ema_cross_down": False,
    "trend": "bearish",
}

btc = snap["BTC/USDT"]
assert btc["price"] == btc["m15"]["price"] == 99.5159
assert btc["m15"] == expected_m15, btc["m15"]
assert btc["h1"] == expected_h1, btc["h1"]
assert btc["h4"] == expected_h4, btc["h4"]
print("RESULT_JSON:" + json.dumps({"btc": btc}))
"""
        res = intraday_run(code)
        self.assertEqual(res["btc"]["m15"]["price"], 99.5159)
        self.assertEqual(res["btc"]["h1"]["rsi14"], 25.25)
        self.assertEqual(res["btc"]["h4"]["ema50"], 99.2208)

    def test_levels_and_sizing_n1_cap_always_binds(self):
        # BUG LABEL (N1): RISK_PER_TRADE_PCT=0.015 implies 42.86% allocation even
        # at SL_MAX_PCT=0.035 (15.0 / 0.035 = 428.57), so MAX_POSITION_PCT=0.35
        # ($350.00) ALWAYS binds first.
        # BUG LABEL (zero slippage): entry/exit/SL slippage rates are declared
        # in config, not enforced.
        code = r"""
from config import load_config, reset_config_cache
import paper_db
import risk_engine

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

# Mid-range ATR: 1.25 * 1.6 = 2.0 (2.0% in [1.2%, 3.5%])
sl_mid, tp_mid, pct_mid = risk_engine.calculate_intraday_levels(100.0, 1.25, cfg=cfg)
assert (sl_mid, tp_mid) == (98.0, 104.0), (sl_mid, tp_mid)
assert abs(pct_mid - 0.02) < 1e-9

# Min clamp: 0.2 * 1.6 = 0.32 -> clamped to 1.2%
sl_min, tp_min, pct_min = risk_engine.calculate_intraday_levels(100.0, 0.2, cfg=cfg)
assert (sl_min, tp_min) == (98.8, 102.4), (sl_min, tp_min)
assert abs(pct_min - 0.012) < 1e-9

# Max clamp: 3.0 * 1.6 = 4.8 -> clamped to 3.5% (widest allowed stop)
sl_max, tp_max, pct_max = risk_engine.calculate_intraday_levels(100.0, 3.0, cfg=cfg)
assert (sl_max, tp_max) == (96.5, 107.0), (sl_max, tp_max)
assert abs(pct_max - 0.035) < 1e-9

snap = {
    "BTC/USDT": {"price": 100.0, "h1": {"atr14": 3.0}},
    "ETH/USDT": {"price": 100.0, "h1": {"atr14": 1.25}},
    "SOL/USDT": {"price": 100.0, "h1": {"atr14": 1.25}},
}

# Confidence below 68 blocked
ok_low, msg_low = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 67, "test", snap, None, cfg=cfg)
assert not ok_low and "confidence 67 < 68" in msg_low, msg_low

# Widest SL (3.5%): ideal_alloc = 15/0.035 = 428.57, capped to 350.00 by 35% cap (N1)
ok1, msg1 = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 68, "test", snap, None, cfg=cfg)
assert ok1, msg1
tr1 = paper_db.get_open_trades(cfg=cfg)[0]
assert tr1["entry_cost_usdt"] == 350.0, tr1["entry_cost_usdt"]
assert tr1["stop_loss"] == 96.5 and tr1["take_profit"] == 107.0

# Duplicate symbol blocked
ok_dup, msg_dup = risk_engine.execute_buy_with_risk_guard("BTC/USDT", 90, "test", snap, None, cfg=cfg)
assert not ok_dup and "already open" in msg_dup, msg_dup

# 2nd symbol allowed (max_open_positions=2); 3rd blocked
ok2, msg2 = risk_engine.execute_buy_with_risk_guard("ETH/USDT", 80, "test", snap, None, cfg=cfg)
assert ok2, msg2
ok3, msg3 = risk_engine.execute_buy_with_risk_guard("SOL/USDT", 90, "test", snap, None, cfg=cfg)
assert not ok3 and "max 2 open trades" in msg3, msg3

print("RESULT_JSON:" + json.dumps({
    "btc_alloc": tr1["entry_cost_usdt"],
    "btc_sl": tr1["stop_loss"],
    "btc_tp": tr1["take_profit"],
    "open_count": len(paper_db.get_open_trades(cfg=cfg)),
}))
"""
        with TempDB(prefix="intra_lvl") as db_path:
            res = intraday_run(code, db_path=db_path)
        self.assertEqual(res["btc_alloc"], 350.0)
        self.assertEqual(res["btc_sl"], 96.5)
        self.assertEqual(res["btc_tp"], 107.0)
        self.assertEqual(res["open_count"], 2)

    def test_accounting_0_1_pct_fee_zero_slippage(self):
        # 0.1% buy_fee_rate / 0.1% sell_fee_rate are applied; 0 slippage applied.
        # BUG LABEL (zero slippage): entry/exit/SL slippage rates are declared
        # in config, not enforced.
        code = r"""
from config import load_config, reset_config_cache
import paper_db

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

tid = paper_db.open_paper_trade(
    symbol="BTC/USDT",
    entry_price=100.0,
    allocated_usdt=350.0,
    stop_loss=96.5,
    take_profit=107.0,
    entry_reason="test",
    market_snapshot={"price": 100.0, "h1": {"atr14": 3.0}},
    embedding=[0.1, 0.2],
    cfg=cfg,
)
wallet_after_entry = paper_db.get_wallet_balance(cfg=cfg)
assert abs(wallet_after_entry - 650.0) < 1e-6, wallet_after_entry

tr = paper_db.get_open_trades(cfg=cfg)[0]
assert abs(tr["fees_paid_usdt"] - 0.35) < 1e-6, tr["fees_paid_usdt"]
assert abs(tr["qty"] - 3.4965) < 1e-6, tr["qty"]

# Equity at entry price deducts sell_fee_rate (0.1%) -> 650 + 3.4965*100*0.999 = 999.30
eq_at_entry = paper_db.get_total_equity({"BTC/USDT": 100.0}, cfg=cfg)
assert abs(eq_at_entry - 999.3) < 1e-6, eq_at_entry

closed = paper_db.close_paper_trade(tid, exit_price=110.0, close_reason="TAKE_PROFIT", cfg=cfg)
# gross = 3.4965 * 110 = 384.615; exit_fee = 0.3846; net = 384.2304
assert abs(closed["fees_paid_usdt"] - 0.7346) < 1e-6, closed
assert abs(closed["pnl_usdt"] - 34.23) < 1e-6, closed
assert abs(closed["pnl_pct"] - 9.78) < 1e-6, closed

wallet_after_exit = paper_db.get_wallet_balance(cfg=cfg)
assert abs(wallet_after_exit - 1034.2304) < 1e-6, wallet_after_exit

print("RESULT_JSON:" + json.dumps({
    "entry_fee": tr["fees_paid_usdt"],
    "qty": tr["qty"],
    "eq_at_entry": eq_at_entry,
    "closed": closed,
    "wallet_after_exit": wallet_after_exit,
}))
"""
        with TempDB(prefix="intra_acct") as db_path:
            res = intraday_run(code, db_path=db_path)
        self.assertEqual(res["entry_fee"], 0.35)
        self.assertEqual(res["eq_at_entry"], 999.3)
        self.assertEqual(res["closed"]["pnl_usdt"], 34.23)
        self.assertEqual(res["wallet_after_exit"], 1034.2304)

    def test_gatekeeper_current_triggers_and_n14_bugs(self):
        # BUG LABEL (N14):
        #   1. Wakes all agents whenever open_trades is non-empty, even on a
        #      completely quiet market.
        #   2. Wakes on overbought (RSI 15m >= 68) even with NO open position.
        #   3. Re-fires identically on persistent conditions (no cooldown).
        code = r"""
from copy import deepcopy
import market_data

quiet_snap = {
    "BTC/USDT": {
        "price": 100.0,
        "m15": {"rsi14": 50.0, "vol_ratio": 1.0, "change_4bars_pct": 0.2, "ema_cross_up": False},
        "h1": {"rsi14": 50.0, "change_4bars_pct": 0.5},
        "h4": {"rsi14": 50.0},
    }
}

# 1) Quiet market, no open trades -> skipped
wake_q, reasons_q = market_data.evaluate_gatekeeper(quiet_snap, [])
assert not wake_q and reasons_q == [], (wake_q, reasons_q)

# 2) Quiet market, 1 open trade -> wakes (N14)
wake_open, reasons_open = market_data.evaluate_gatekeeper(quiet_snap, [{"id": 1, "symbol": "BTC/USDT"}])
assert wake_open and "1 open trade(s) active" in reasons_open[0], (wake_open, reasons_open)

# 3) Overbought RSI 15m >= 68 with NO open trade -> wakes (N14)
ob_snap = deepcopy(quiet_snap)
ob_snap["BTC/USDT"]["m15"]["rsi14"] = 68.0
wake_ob, reasons_ob = market_data.evaluate_gatekeeper(ob_snap, [])
assert wake_ob and any("overbought/hot" in r for r in reasons_ob), (wake_ob, reasons_ob)

# 4) Persistent condition re-fires on repeated calls (N14)
wake_ob_2, reasons_ob_2 = market_data.evaluate_gatekeeper(ob_snap, [])
assert wake_ob_2 and reasons_ob_2 == reasons_ob

# 5) Other triggers: oversold, volume spike, sharp move, bullish EMA cross
os_snap = deepcopy(quiet_snap)
os_snap["BTC/USDT"]["m15"]["rsi14"] = 34.0
wake_os, reasons_os = market_data.evaluate_gatekeeper(os_snap, [])
assert wake_os and any("oversold" in r for r in reasons_os)

vol_snap = deepcopy(quiet_snap)
vol_snap["BTC/USDT"]["m15"]["vol_ratio"] = 1.8
wake_vol, reasons_vol = market_data.evaluate_gatekeeper(vol_snap, [])
assert wake_vol and any("volume spike" in r for r in reasons_vol)

move_snap = deepcopy(quiet_snap)
move_snap["BTC/USDT"]["h1"]["change_4bars_pct"] = -2.5
wake_mv, reasons_mv = market_data.evaluate_gatekeeper(move_snap, [])
assert wake_mv and any("sharp move" in r for r in reasons_mv)

cross_snap = deepcopy(quiet_snap)
cross_snap["BTC/USDT"]["m15"]["ema_cross_up"] = True
wake_cr, reasons_cr = market_data.evaluate_gatekeeper(cross_snap, [])
assert wake_cr and any("bullish cross" in r for r in reasons_cr)

print("RESULT_JSON:" + json.dumps({
    "quiet_wake": wake_q,
    "open_trade_wake": wake_open,
    "overbought_no_pos_wake": wake_ob,
    "persistent_refire": wake_ob_2,
}))
"""
        res = intraday_run(code)
        self.assertFalse(res["quiet_wake"])
        self.assertTrue(res["open_trade_wake"])
        self.assertTrue(res["overbought_no_pos_wake"])
        self.assertTrue(res["persistent_refire"])

    def test_memory_embedding_overwrite_and_no_symbol_filter(self):
        # BUG LABEL (embedding overwrite): update_trade_lesson overwrites
        # entry embedding_json on the trade row.
        # BUG LABEL (missing symbol filter): search_similar_memories returns
        # closed trades of ANY symbol.
        code = r"""
from config import load_config, reset_config_cache
import paper_db

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

tid1 = paper_db.open_paper_trade(
    symbol="BTC/USDT", entry_price=100.0, allocated_usdt=100.0,
    stop_loss=98.0, take_profit=104.0, entry_reason="test",
    market_snapshot={"price": 100.0}, embedding=[1.0, 0.0], cfg=cfg,
)
paper_db.close_paper_trade(tid1, exit_price=104.0, close_reason="TAKE_PROFIT", cfg=cfg)
paper_db.update_trade_lesson(tid1, "btc lesson", embedding=[0.9, 0.1], cfg=cfg)

with paper_db.get_conn(cfg) as conn:
    row = conn.execute("SELECT embedding_json FROM trades WHERE id = ?", (tid1,)).fetchone()
    assert row["embedding_json"] == json.dumps([0.9, 0.1]), row

tid2 = paper_db.open_paper_trade(
    symbol="SOL/USDT", entry_price=100.0, allocated_usdt=100.0,
    stop_loss=98.0, take_profit=104.0, entry_reason="test",
    market_snapshot={"price": 100.0}, embedding=[0.0, 1.0], cfg=cfg,
)
paper_db.close_paper_trade(tid2, exit_price=98.0, close_reason="STOP_LOSS", cfg=cfg)
paper_db.update_trade_lesson(tid2, "sol lesson", embedding=[0.0, 1.0], cfg=cfg)

results = paper_db.search_similar_memories([0.9, 0.1], top_k=5, cfg=cfg)
symbols_found = {r["symbol"] for r in results}
assert symbols_found == {"BTC/USDT", "SOL/USDT"}, results

print("RESULT_JSON:" + json.dumps({"symbols_found": sorted(symbols_found), "count": len(results)}))
"""
        with TempDB(prefix="intra_mem") as db_path:
            res = intraday_run(code, db_path=db_path)
        self.assertEqual(res["symbols_found"], ["BTC/USDT", "SOL/USDT"])
        self.assertEqual(res["count"], 2)

    def test_unclosed_connections_and_time_exit_label(self):
        # BUG LABEL (unclosed connections): `with get_conn(cfg) as conn:` does
        # not close the connection on context exit.
        # Legacy time-exit label is "TIME_EXIT_48H".
        code = r"""
from datetime import datetime, timedelta, timezone
from config import load_config, reset_config_cache
import paper_db
import risk_engine

reset_config_cache()
cfg = load_config(overrides=OVERRIDES)
paper_db.init_db(cfg=cfg)

conn = paper_db.get_conn(cfg)
with conn:
    conn.execute("SELECT 1")
assert conn.execute("SELECT 1").fetchone()[0] == 1
conn.close()
conn.close()

tid = paper_db.open_paper_trade(
    symbol="BTC/USDT", entry_price=100.0, allocated_usdt=100.0,
    stop_loss=98.0, take_profit=104.0, entry_reason="test",
    market_snapshot={"price": 100.0, "h1": {"atr14": 1.25}}, embedding=None, cfg=cfg,
)
old_ts = (datetime.now(timezone.utc) - timedelta(hours=50)).isoformat()
with paper_db.get_conn(cfg) as conn2:
    conn2.execute("UPDATE trades SET opened_at = ? WHERE id = ?", (old_ts, tid))
    conn2.commit()
conn2.close()

closed = risk_engine.check_and_close_triggered_trades(
    {"BTC/USDT": {"price": 100.0, "h1": {"atr14": 1.25}}}, cfg=cfg
)
assert len(closed) == 1
assert closed[0]["close_reason"] == "TIME_EXIT_48H", closed[0]["close_reason"]

print("RESULT_JSON:" + json.dumps({"close_reason": closed[0]["close_reason"]}))
"""
        with TempDB(prefix="intra_time") as db_path:
            res = intraday_run(code, db_path=db_path)
        self.assertEqual(res["close_reason"], "TIME_EXIT_48H")


if __name__ == "__main__":
    unittest.main()
