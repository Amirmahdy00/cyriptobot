from datetime import datetime, timezone
import html
import json
import os
import re
import ccxt
import feedparser
import pandas as pd
import requests

from config import BotConfig, get_config

PUBLIC_EXCHANGES = ["kucoin", "okx", "gate", "bybit", "binance"]
_CACHED_EXCHANGE = None
_EXCHANGE_INSTANCES = {}

RSS_FEEDS = [
    (
        "GoogleNews-Crypto",
        "https://news.google.com/rss/search?q=Bitcoin+OR+Ethereum+OR+Solana+OR+Crypto+when:1d&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "GoogleNews-Macro",
        "https://news.google.com/rss/search?q=Federal+Reserve+OR+CPI+inflation+OR+Bitcoin+ETF+when:2d&hl=en-US&gl=US&ceid=US:en",
    ),
    ("Decrypt", "https://decrypt.co/feed"),
    ("CryptoSlate", "https://cryptoslate.com/feed/"),
]

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

DIRECT_SESSION = requests.Session()
DIRECT_SESSION.trust_env = False


def _clean_html(raw_text: str) -> str:
    text = html.unescape(raw_text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:160]


def _get_exchange_order() -> list[str]:
    if _CACHED_EXCHANGE:
        return [_CACHED_EXCHANGE] + [x for x in PUBLIC_EXCHANGES if x != _CACHED_EXCHANGE]
    return PUBLIC_EXCHANGES


def _fetch_binance_vision(
    symbol: str,
    timeframe: str,
    limit: int,
    cfg: BotConfig | None = None,
):
    cfg = cfg or get_config()
    pair = symbol.replace('/', '')
    url = 'https://data-api.binance.vision/api/v3/klines'
    r = DIRECT_SESSION.get(
        url,
        params={'symbol': pair, 'interval': timeframe, 'limit': limit},
        timeout=cfg.market_data_timeout_sec,
    )
    r.raise_for_status()
    rows = r.json()
    if not rows or len(rows) < 40:
        return None
    data = [[int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])] for x in rows]
    df = pd.DataFrame(data, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df.attrs['exchange'] = 'binance_vision'
    return df


def _fetch_kucoin_direct(
    symbol: str,
    timeframe: str,
    limit: int,
    cfg: BotConfig | None = None,
):
    cfg = cfg or get_config()
    tf_map = {'15m': '15min', '1h': '1hour', '4h': '4hour', '1d': '1day'}
    k_tf = tf_map.get(timeframe)
    if not k_tf:
        return None
    pair = symbol.replace('/', '-')
    url = 'https://api.kucoin.com/api/v1/market/candles'
    r = DIRECT_SESSION.get(
        url,
        params={'symbol': pair, 'type': k_tf},
        timeout=cfg.market_data_timeout_sec,
    )
    r.raise_for_status()
    rows = (r.json() or {}).get('data') or []
    if len(rows) < 40:
        return None
    data = [[int(float(x[0])) * 1000, float(x[1]), float(x[3]), float(x[4]), float(x[2]), float(x[5])] for x in rows]
    data.sort(key=lambda x: x[0])
    df = pd.DataFrame(data[-limit:], columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df.attrs['exchange'] = 'kucoin_direct'
    return df


def fetch_ohlcv_df(
    symbol: str,
    timeframe: str,
    limit: int = 80,
    cfg: BotConfig | None = None,
) -> pd.DataFrame:
    cfg = cfg or get_config()
    last_err = None
    for name, fn in [('kucoin_direct', _fetch_kucoin_direct), ('binance_vision', _fetch_binance_vision)]:
        try:
            df = fn(symbol, timeframe, limit, cfg=cfg)
            if df is not None:
                return df
        except Exception as e:
            last_err = e
            print(f'   [Skip {name}] {str(e).splitlines()[0][:80]}', flush=True)
    raise RuntimeError(f'Failed OHLCV for {symbol} ({timeframe}): {last_err}')


def _calc_tf_stats(df: pd.DataFrame) -> dict:
    close = df["close"]
    high = df["high"]
    low = df["low"]
    vol = df["volume"]

    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, 1e-9)
    rsi14 = float((100 - (100 / (1 + rs))).iloc[-1])

    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr14 = float(tr.ewm(alpha=1 / 14, adjust=False).mean().iloc[-1])

    price = float(close.iloc[-1])
    vol_avg20 = float(vol.iloc[-22:-2].mean()) if len(vol) >= 23 else float(vol.mean())
    vol_ratio = round(float(vol.iloc[-2]) / max(vol_avg20, 1e-9), 2)
    change_4bars = ((price / float(close.iloc[-5])) - 1) * 100

    cross_up = bool(ema9.iloc[-2] <= ema21.iloc[-2] and ema9.iloc[-1] > ema21.iloc[-1])
    cross_down = bool(ema9.iloc[-2] >= ema21.iloc[-2] and ema9.iloc[-1] < ema21.iloc[-1])

    return {
        "price": round(price, 4),
        "ema9": round(float(ema9.iloc[-1]), 4),
        "ema21": round(float(ema21.iloc[-1]), 4),
        "ema50": round(float(ema50.iloc[-1]), 4),
        "rsi14": round(rsi14, 2),
        "atr14": round(atr14, 4),
        "atr_pct": round((atr14 / price) * 100, 2),
        "vol_ratio": vol_ratio,
        "change_4bars_pct": round(change_4bars, 2),
        "ema_cross_up": cross_up,
        "ema_cross_down": cross_down,
        "trend": "bullish" if ema21.iloc[-1] > ema50.iloc[-1] else "bearish",
    }


def fetch_intraday_snapshot(
    symbols: list[str] | tuple[str, ...],
    cfg: BotConfig | None = None,
) -> dict[str, dict]:
    cfg = cfg or get_config()
    snapshot = {}
    for sym in symbols:
        s15 = _calc_tf_stats(fetch_ohlcv_df(sym, "15m", limit=80, cfg=cfg))
        s1h = _calc_tf_stats(fetch_ohlcv_df(sym, "1h", limit=80, cfg=cfg))
        s4h = _calc_tf_stats(fetch_ohlcv_df(sym, "4h", limit=80, cfg=cfg))
        snapshot[sym] = {
            "price": s15["price"],
            "m15": s15,
            "h1": s1h,
            "h4": s4h,
        }
    return snapshot


def evaluate_gatekeeper(snapshot: dict[str, dict], open_trades: list[dict]) -> tuple[bool, list[str]]:
    """دروازه‌بان بدون مصرف توکن: فقط در صورت وجود سیگنال یا نوسان واقعی اجازه فراخوانی LLM می‌دهد"""
    reasons = []
    if open_trades:
        reasons.append(f"{len(open_trades)} open trade(s) active")

    for sym, data in snapshot.items():
        m15 = data["m15"]
        h1 = data["h1"]
        if m15["rsi14"] <= 34 or h1["rsi14"] <= 35:
            reasons.append(f"{sym} oversold (RSI 15m={m15['rsi14']}, 1h={h1['rsi14']})")
        if m15["rsi14"] >= 68:
            reasons.append(f"{sym} overbought/hot (RSI 15m={m15['rsi14']})")
        if m15["vol_ratio"] >= 1.8:
            reasons.append(f"{sym} volume spike ({m15['vol_ratio']}x)")
        if abs(m15["change_4bars_pct"]) >= 1.5 or abs(h1["change_4bars_pct"]) >= 2.5:
            reasons.append(f"{sym} sharp move (1h={m15['change_4bars_pct']}%, 4h={h1['change_4bars_pct']}%)")
        if m15["ema_cross_up"]:
            reasons.append(f"{sym} 15m EMA9/21 bullish cross")

    return (len(reasons) > 0), reasons


def fetch_cached_news_and_fng(max_per_feed: int = 4, cfg: BotConfig | None = None) -> tuple[dict | None, list[dict], bool]:
    """برگرداندن اخبار کش‌شده تا مدت NEWS_CACHE_TTL_SECONDS (و بروزرسانی خودکار بعد از آن)"""
    cfg = cfg or get_config()
    now_ts = datetime.now(timezone.utc).timestamp()
    cache_file = cfg.news_cache_path
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    if os.path.exists(cache_file):
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if now_ts - cached.get("fetched_ts", 0) < cfg.news_cache_ttl_sec:
                return cached.get("fng"), cached.get("news", []), True
        except Exception:
            pass

    fng = None
    try:
        r = DIRECT_SESSION.get("https://api.alternative.me/fng/?limit=2", timeout=cfg.news_timeout_sec)
        r.raise_for_status()
        d = r.json().get("data", [])
        if d:
            fng = {"value": int(d[0]["value"]), "classification": d[0]["value_classification"]}
    except Exception:
        pass

    seen = set()
    articles = []
    for source_name, url in RSS_FEEDS:
        try:
            resp = DIRECT_SESSION.get(url, timeout=cfg.news_timeout_sec, headers=BROWSER_HEADERS)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:max_per_feed]:
                title = _clean_html(entry.get("title") or "")
                if not title or title.lower() in seen:
                    continue
                seen.add(title.lower())
                articles.append(
                    {
                        "source": source_name,
                        "title": title,
                        "summary": _clean_html(entry.get("summary") or ""),
                    }
                )
        except Exception:
            continue

    with open(cache_file, "w", encoding="utf-8") as f:
        json.dump({"fetched_ts": now_ts, "fng": fng, "news": articles}, f, ensure_ascii=False, indent=2)

    return fng, articles, False
