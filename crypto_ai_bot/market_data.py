from datetime import datetime, timezone
import html
import re
import ccxt
import feedparser
import pandas as pd
import requests

from config import BotConfig, get_config

PUBLIC_EXCHANGES = ["kucoin", "okx", "gate", "bybit", "binance"]

RSS_FEEDS = [
    (
        "GoogleNews-Crypto",
        "https://news.google.com/rss/search?q=Bitcoin+OR+Ethereum+OR+Solana+OR+Crypto+when:2d&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "GoogleNews-Macro",
        "https://news.google.com/rss/search?q=Federal+Reserve+OR+inflation+CPI+OR+Bitcoin+ETF+when:3d&hl=en-US&gl=US&ceid=US:en",
    ),
    ("Decrypt", "https://decrypt.co/feed"),
    ("CryptoSlate", "https://cryptoslate.com/feed/"),
    ("CryptoPotato", "https://cryptopotato.com/feed/"),
]

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

# سشن مستقیم: حتی اگر System Proxy ویندوز روشن باشد، صرافی و اخبار مستقیم وصل می‌شوند
DIRECT_SESSION = requests.Session()
DIRECT_SESSION.trust_env = False


def _clean_html(raw_text: str) -> str:
    text = html.unescape(raw_text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:220]


def fetch_ohlcv_df(
    symbol: str = "BTC/USDT",
    timeframe: str = "1d",
    limit: int = 100,
    cfg: BotConfig | None = None,
) -> pd.DataFrame:
    cfg = cfg or get_config()
    last_err = None
    for ex_name in PUBLIC_EXCHANGES:
        try:
            exchange_cls = getattr(ccxt, ex_name)
            exchange = exchange_cls(
                {
                    "enableRateLimit": True,
                    "timeout": int(cfg.market_data_timeout_sec * 1000),
                    "requests_trust_env": False,
                }
            )
            if hasattr(exchange, "session") and exchange.session is not None:
                exchange.session.trust_env = False

            ohlcv = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
            if ohlcv and len(ohlcv) >= 50:
                df = pd.DataFrame(
                    ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"]
                )
                df["datetime"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
                df.attrs["exchange"] = ex_name
                return df
        except Exception as e:
            last_err = e
            print(f"   [Skip {ex_name}] {str(e).splitlines()[0][:100]}")
            continue
    raise RuntimeError(f"Failed to fetch OHLCV for {symbol}: {last_err}")


def calculate_indicators(df: pd.DataFrame) -> dict:
    close = df["close"]
    high = df["high"]
    low = df["low"]

    ema20 = close.ewm(span=20, adjust=False).mean().iloc[-1]
    ema50 = close.ewm(span=50, adjust=False).mean().iloc[-1]

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, 1e-9)
    rsi14 = (100 - (100 / (1 + rs))).iloc[-1]

    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    atr14 = tr.ewm(alpha=1 / 14, adjust=False).mean().iloc[-1]

    current_price = float(close.iloc[-1])
    change_7d = ((current_price / float(close.iloc[-8])) - 1) * 100
    change_14d = ((current_price / float(close.iloc[-15])) - 1) * 100

    return {
        "exchange_source": df.attrs.get("exchange", "unknown"),
        "price": round(current_price, 2),
        "ema20": round(float(ema20), 2),
        "ema50": round(float(ema50), 2),
        "rsi14": round(float(rsi14), 2),
        "atr14": round(float(atr14), 2),
        "atr_percent": round((float(atr14) / current_price) * 100, 2),
        "change_7d_pct": round(change_7d, 2),
        "change_14d_pct": round(change_14d, 2),
        "trend_ema": "bullish" if ema20 > ema50 else "bearish",
    }


def fetch_fear_and_greed(cfg: BotConfig | None = None) -> dict | None:
    cfg = cfg or get_config()
    try:
        resp = DIRECT_SESSION.get("https://api.alternative.me/fng/?limit=2", timeout=cfg.news_timeout_sec)
        resp.raise_for_status()
        data = resp.json().get("data", [])
        if data:
            return {
                "value": int(data[0]["value"]),
                "classification": data[0]["value_classification"],
            }
    except Exception:
        return None
    return None


def fetch_crypto_news(max_per_feed: int = 5, cfg: BotConfig | None = None) -> list[dict]:
    cfg = cfg or get_config()
    seen_titles = set()
    articles = []

    for source_name, url in RSS_FEEDS:
        try:
            resp = DIRECT_SESSION.get(url, timeout=cfg.news_timeout_sec, headers=BROWSER_HEADERS)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)

            for entry in feed.entries[:max_per_feed]:
                title = _clean_html(entry.get("title") or "")
                norm_title = title.lower()
                if not title or norm_title in seen_titles:
                    continue
                seen_titles.add(norm_title)

                summary = _clean_html(entry.get("summary") or "")
                published = entry.get("published", datetime.now(timezone.utc).isoformat())

                articles.append(
                    {
                        "source": source_name,
                        "title": title,
                        "summary": summary,
                        "published": published,
                    }
                )
        except Exception as e:
            print(f"[Warning] Feed failed ({source_name}): {e}")

    return articles