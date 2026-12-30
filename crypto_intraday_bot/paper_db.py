from datetime import datetime, timezone
import json
import math
import sqlite3

from config import BotConfig, get_config


def get_conn(cfg: BotConfig | None = None) -> sqlite3.Connection:
    cfg = cfg or get_config()
    cfg.assert_safe_database_path()
    cfg.database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(cfg.database_path),
        timeout=cfg.sqlite_busy_timeout_ms / 1000.0,
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {int(cfg.sqlite_busy_timeout_ms)}")
    return conn


def init_db(initial_balance_usdt: float | None = None, cfg: BotConfig | None = None):
    cfg = cfg or get_config()
    if initial_balance_usdt is None:
        initial_balance_usdt = cfg.initial_balance_usdt
    with get_conn(cfg) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wallet (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                balance_usdt REAL NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                status TEXT NOT NULL,
                entry_price REAL NOT NULL,
                entry_cost_usdt REAL NOT NULL,
                qty REAL NOT NULL,
                stop_loss REAL NOT NULL,
                take_profit REAL NOT NULL,
                exit_price REAL,
                pnl_usdt REAL,
                pnl_pct REAL,
                fees_paid_usdt REAL,
                entry_reason TEXT NOT NULL,
                market_snapshot_json TEXT,
                lesson_learned TEXT,
                opened_at TEXT NOT NULL,
                closed_at TEXT,
                embedding_json TEXT,
                close_reason TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS decision_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                action TEXT NOT NULL,
                symbol TEXT,
                confidence INTEGER NOT NULL,
                reason TEXT NOT NULL,
                model_used TEXT NOT NULL
            )
            """
        )
        if not conn.execute("SELECT id FROM wallet WHERE id = 1").fetchone():
            conn.execute(
                "INSERT INTO wallet (id, balance_usdt, updated_at) VALUES (1, ?, ?)",
                (initial_balance_usdt, datetime.now(timezone.utc).isoformat()),
            )
        conn.commit()


def get_wallet_balance(cfg: BotConfig | None = None) -> float:
    with get_conn(cfg) as conn:
        row = conn.execute("SELECT balance_usdt FROM wallet WHERE id = 1").fetchone()
        return float(row["balance_usdt"]) if row else 0.0


def get_open_trades(cfg: BotConfig | None = None) -> list[dict]:
    with get_conn(cfg) as conn:
        rows = conn.execute("SELECT * FROM trades WHERE status = 'OPEN' ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


def get_closed_trades_needing_reflection(cfg: BotConfig | None = None) -> list[dict]:
    with get_conn(cfg) as conn:
        rows = conn.execute(
            "SELECT * FROM trades WHERE status = 'CLOSED' AND (lesson_learned IS NULL OR lesson_learned = '')"
        ).fetchall()
        return [dict(r) for r in rows]


def get_total_equity(current_prices: dict[str, float], cfg: BotConfig | None = None) -> float:
    cfg = cfg or get_config()
    cash = get_wallet_balance(cfg=cfg)
    open_val = 0.0
    for tr in get_open_trades(cfg=cfg):
        price = current_prices.get(tr["symbol"], tr["entry_price"])
        open_val += tr["qty"] * price * (1 - cfg.sell_fee_rate)
    return round(cash + open_val, 2)


def open_paper_trade(
    symbol: str,
    entry_price: float,
    allocated_usdt: float,
    stop_loss: float,
    take_profit: float,
    entry_reason: str,
    market_snapshot: dict,
    embedding: list[float] | None,
    cfg: BotConfig | None = None,
) -> int:
    cfg = cfg or get_config()
    now = datetime.now(timezone.utc).isoformat()
    entry_fee = round(allocated_usdt * cfg.buy_fee_rate, 4)
    net_spent = allocated_usdt - entry_fee
    qty = net_spent / entry_price

    with get_conn(cfg) as conn:
        cash = float(conn.execute("SELECT balance_usdt FROM wallet WHERE id = 1").fetchone()["balance_usdt"])
        if allocated_usdt > cash:
            raise ValueError("Insufficient fake balance")

        conn.execute(
            "UPDATE wallet SET balance_usdt = ?, updated_at = ? WHERE id = 1",
            (round(cash - allocated_usdt, 4), now),
        )
        cur = conn.execute(
            """
            INSERT INTO trades (
                symbol, status, entry_price, entry_cost_usdt, qty, stop_loss, take_profit,
                fees_paid_usdt, entry_reason, market_snapshot_json, opened_at, embedding_json
            ) VALUES (?, 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                symbol,
                entry_price,
                allocated_usdt,
                qty,
                stop_loss,
                take_profit,
                entry_fee,
                entry_reason,
                json.dumps(market_snapshot, ensure_ascii=False),
                now,
                json.dumps(embedding) if embedding else None,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def close_paper_trade(
    trade_id: int,
    exit_price: float,
    close_reason: str,
    cfg: BotConfig | None = None,
) -> dict:
    cfg = cfg or get_config()
    now = datetime.now(timezone.utc).isoformat()
    with get_conn(cfg) as conn:
        tr = conn.execute("SELECT * FROM trades WHERE id = ? AND status = 'OPEN'", (trade_id,)).fetchone()
        if not tr:
            raise ValueError(f"Open trade #{trade_id} not found")

        gross_proceeds = tr["qty"] * exit_price
        exit_fee = round(gross_proceeds * cfg.sell_fee_rate, 4)
        net_proceeds = gross_proceeds - exit_fee
        total_fees = round((tr["fees_paid_usdt"] or 0.0) + exit_fee, 4)

        pnl_usdt = round(net_proceeds - tr["entry_cost_usdt"], 2)
        pnl_pct = round(((net_proceeds / tr["entry_cost_usdt"]) - 1) * 100, 2)

        cash = float(conn.execute("SELECT balance_usdt FROM wallet WHERE id = 1").fetchone()["balance_usdt"])
        conn.execute(
            "UPDATE wallet SET balance_usdt = ?, updated_at = ? WHERE id = 1",
            (round(cash + net_proceeds, 4), now),
        )
        conn.execute(
            """
            UPDATE trades
            SET status = 'CLOSED', exit_price = ?, pnl_usdt = ?, pnl_pct = ?,
                fees_paid_usdt = ?, closed_at = ?, close_reason = ?
            WHERE id = ?
            """,
            (exit_price, pnl_usdt, pnl_pct, total_fees, now, close_reason, trade_id),
        )
        conn.commit()
        return {
            "trade_id": trade_id,
            "symbol": tr["symbol"],
            "entry_price": tr["entry_price"],
            "exit_price": exit_price,
            "pnl_usdt": pnl_usdt,
            "pnl_pct": pnl_pct,
            "fees_paid_usdt": total_fees,
            "close_reason": close_reason,
        }


def update_trade_lesson(
    trade_id: int,
    lesson_text: str,
    embedding: list[float] | None,
    cfg: BotConfig | None = None,
):
    cfg = cfg or get_config()
    with get_conn(cfg) as conn:
        if embedding:
            conn.execute(
                "UPDATE trades SET lesson_learned = ?, embedding_json = ? WHERE id = ?",
                (lesson_text, json.dumps(embedding), trade_id),
            )
        else:
            conn.execute("UPDATE trades SET lesson_learned = ? WHERE id = ?", (lesson_text, trade_id))
        conn.commit()


def log_decision(
    action: str,
    symbol: str | None,
    confidence: int,
    reason: str,
    model_used: str,
    cfg: BotConfig | None = None,
):
    cfg = cfg or get_config()
    with get_conn(cfg) as conn:
        conn.execute(
            "INSERT INTO decision_logs (created_at, action, symbol, confidence, reason, model_used) VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), action, symbol, confidence, reason, model_used),
        )
        conn.commit()


def _cosine_similarity(v1: list[float], v2: list[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return -1.0
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    return dot / (n1 * n2) if n1 and n2 else -1.0


def search_similar_memories(
    query_embedding: list[float] | None,
    top_k: int = 3,
    cfg: BotConfig | None = None,
) -> list[dict]:
    cfg = cfg or get_config()
    with get_conn(cfg) as conn:
        rows = conn.execute(
            "SELECT * FROM trades WHERE status = 'CLOSED' AND lesson_learned IS NOT NULL ORDER BY id DESC"
        ).fetchall()
    if not rows:
        return []

    scored = []
    for r in rows:
        item = dict(r)
        sim = 0.0
        if query_embedding and item.get("embedding_json"):
            try:
                sim = _cosine_similarity(query_embedding, json.loads(item["embedding_json"]))
            except Exception:
                sim = 0.0
        scored.append((sim, item))

    if query_embedding:
        scored.sort(key=lambda x: x[0], reverse=True)

    return [
        {
            "trade_id": item["id"],
            "symbol": item["symbol"],
            "similarity": round(sim, 3),
            "pnl_pct": item["pnl_pct"],
            "close_reason": item["close_reason"],
            "lesson_learned": item["lesson_learned"],
        }
        for sim, item in scored[:top_k]
    ]
