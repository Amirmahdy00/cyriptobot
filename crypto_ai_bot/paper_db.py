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
                side TEXT NOT NULL,
                status TEXT NOT NULL,
                entry_price REAL NOT NULL,
                qty REAL NOT NULL,
                stop_loss REAL NOT NULL,
                take_profit REAL NOT NULL,
                exit_price REAL,
                pnl_usdt REAL,
                pnl_pct REAL,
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

        # ارتقای امن دیتابیس فاز ۱ در صورت نبود ستون‌های جدید
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(trades)").fetchall()]
        if "embedding_json" not in cols:
            conn.execute("ALTER TABLE trades ADD COLUMN embedding_json TEXT")
        if "close_reason" not in cols:
            conn.execute("ALTER TABLE trades ADD COLUMN close_reason TEXT")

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

        existing = conn.execute("SELECT id FROM wallet WHERE id = 1").fetchone()
        if not existing:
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
        open_val += tr["qty"] * price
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
    qty = allocated_usdt / entry_price

    with get_conn(cfg) as conn:
        cash = float(conn.execute("SELECT balance_usdt FROM wallet WHERE id = 1").fetchone()["balance_usdt"])
        if allocated_usdt > cash:
            raise ValueError("Insufficient fake balance")

        new_cash = round(cash - allocated_usdt, 4)
        conn.execute(
            "UPDATE wallet SET balance_usdt = ?, updated_at = ? WHERE id = 1",
            (new_cash, now),
        )
        cur = conn.execute(
            """
            INSERT INTO trades (
                symbol, side, status, entry_price, qty, stop_loss, take_profit,
                entry_reason, market_snapshot_json, opened_at, embedding_json
            ) VALUES (?, 'LONG', 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                symbol,
                entry_price,
                qty,
                stop_loss,
                take_profit,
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

        entry_cost = tr["qty"] * tr["entry_price"]
        proceeds = tr["qty"] * exit_price
        pnl_usdt = round(proceeds - entry_cost, 2)
        pnl_pct = round(((exit_price / tr["entry_price"]) - 1) * 100, 2)

        cash = float(conn.execute("SELECT balance_usdt FROM wallet WHERE id = 1").fetchone()["balance_usdt"])
        new_cash = round(cash + proceeds, 4)

        conn.execute(
            "UPDATE wallet SET balance_usdt = ?, updated_at = ? WHERE id = 1",
            (new_cash, now),
        )
        conn.execute(
            """
            UPDATE trades
            SET status = 'CLOSED', exit_price = ?, pnl_usdt = ?, pnl_pct = ?,
                closed_at = ?, close_reason = ?
            WHERE id = ?
            """,
            (exit_price, pnl_usdt, pnl_pct, now, close_reason, trade_id),
        )
        conn.commit()
        return {
            "trade_id": trade_id,
            "symbol": tr["symbol"],
            "entry_price": tr["entry_price"],
            "exit_price": exit_price,
            "pnl_usdt": pnl_usdt,
            "pnl_pct": pnl_pct,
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
            conn.execute(
                "UPDATE trades SET lesson_learned = ? WHERE id = ?",
                (lesson_text, trade_id),
            )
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
            """
            INSERT INTO decision_logs (created_at, action, symbol, confidence, reason, model_used)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (datetime.now(timezone.utc).isoformat(), action, symbol, confidence, reason, model_used),
        )
        conn.commit()


def _cosine_similarity(v1: list[float], v2: list[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return -1.0
    dot = sum(a * b for a, b in zip(v1, v2))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0 or norm2 == 0:
        return -1.0
    return dot / (norm1 * norm2)


def search_similar_memories(
    query_embedding: list[float] | None,
    top_k: int = 3,
    cfg: BotConfig | None = None,
) -> list[dict]:
    """جستجوی شبیه‌ترین معاملات بسته‌شده قبلی در دیتابیس محلی"""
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
                vec = json.loads(item["embedding_json"])
                sim = _cosine_similarity(query_embedding, vec)
            except Exception:
                sim = 0.0
        scored.append((sim, item))

    if query_embedding:
        scored.sort(key=lambda x: x[0], reverse=True)

    results = []
    for sim, item in scored[:top_k]:
        results.append(
            {
                "trade_id": item["id"],
                "symbol": item["symbol"],
                "similarity": round(sim, 3),
                "pnl_pct": item["pnl_pct"],
                "close_reason": item["close_reason"],
                "entry_reason": item["entry_reason"],
                "lesson_learned": item["lesson_learned"],
            }
        )
    return results
